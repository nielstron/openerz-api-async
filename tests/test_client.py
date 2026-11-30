"""Tests for the OpenERZ client, run against a local aiohttp server."""

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from openerz_api_async import (
    Area,
    OpenERZClient,
    OpenERZConnectionError,
    OpenERZResponseError,
    Pickup,
)

PAPER_8001 = {
    "date": "2026-12-09",
    "waste_type": "paper",
    "zip": 8001,
    "area": "8001",
    "station": "",
    "region": "zurich",
    "description": "",
}


@dataclass
class FakeAPI:
    """A local stand-in for the OpenERZ API."""

    responses: dict[str, Callable[[], web.StreamResponse]] = field(default_factory=dict)
    requests: list[web.Request] = field(default_factory=list)

    def reply(
        self,
        path: str,
        payload: Any = None,
        *,
        status: int = 200,
        body: str | None = None,
    ) -> None:
        """Answer requests to path with a JSON payload or a raw body."""
        if body is not None:
            self.responses[path] = lambda: web.Response(
                status=status, text=body, content_type="text/html"
            )
        else:
            self.responses[path] = lambda: web.json_response(payload, status=status)

    @property
    def params(self) -> dict[str, str]:
        """Return the query parameters of the only request made."""
        (request,) = self.requests
        return dict(request.query)


@pytest.fixture
async def api() -> AsyncIterator[tuple[FakeAPI, OpenERZClient]]:
    fake = FakeAPI()

    async def handler(request: web.Request) -> web.StreamResponse:
        fake.requests.append(request)
        response = fake.responses[request.path]()
        if asyncio.iscoroutine(response):
            response = await response
        return response

    app = web.Application()
    app.router.add_get("/api/{tail:.*}", handler)
    server = TestServer(app)
    await server.start_server()
    async with aiohttp.ClientSession() as session:
        yield fake, OpenERZClient(session, base_url=str(server.make_url("/api")))
    await server.close()


async def test_get_next_pickup(api: tuple[FakeAPI, OpenERZClient]) -> None:
    fake, client = api
    fake.reply("/api/calendar.json", {"result": [PAPER_8001]})

    pickup = await client.get_next_pickup(
        "paper", zip_code=8001, today=date(2026, 11, 30)
    )

    assert pickup == Pickup(
        date=date(2026, 12, 9),
        waste_type="paper",
        region="zurich",
        area="8001",
        zip_code=8001,
        station="",
        description="",
    )
    assert fake.params == {
        "types": "paper",
        "zip": "8001",
        "start": "2026-11-30",
        "end": "2027-11-30",
        "sort": "date",
        "offset": "0",
        "limit": "1",
        "lang": "en",
    }
    assert fake.requests[0].headers["accept"] == "application/json"


async def test_get_next_pickup_none(api: tuple[FakeAPI, OpenERZClient]) -> None:
    fake, client = api
    fake.reply("/api/calendar.json", {"_metadata": {"total_count": 0}, "result": []})

    assert await client.get_next_pickup("special", zip_code=8001) is None


async def test_get_next_pickup_region_and_area(
    api: tuple[FakeAPI, OpenERZClient],
) -> None:
    fake, client = api
    fake.reply(
        "/api/calendar.json",
        {"result": [{**PAPER_8001, "region": "horgen", "zip": 8810, "area": "a"}]},
    )

    pickup = await client.get_next_pickup("paper", region="horgen", area="A", days=7)

    assert pickup is not None
    assert pickup.area == "a"
    assert fake.params["region"] == "horgen"
    assert fake.params["area"] == "A"
    assert "zip" not in fake.params


async def test_get_pickups_without_location(api: tuple[FakeAPI, OpenERZClient]) -> None:
    _, client = api
    with pytest.raises(ValueError, match="Either zip_code or region"):
        await client.get_pickups("paper")


async def test_get_pickups_drops_mismatches(api: tuple[FakeAPI, OpenERZClient]) -> None:
    """Entries that do not match the filters are dropped."""
    fake, client = api
    fake.reply(
        "/api/calendar.json",
        {
            "result": [
                {**PAPER_8001, "zip": 8002},
                {**PAPER_8001, "waste_type": "cardboard"},
                PAPER_8001,
            ]
        },
    )

    pickups = await client.get_pickups("paper", zip_code=8001)

    assert [pickup.date for pickup in pickups] == [date(2026, 12, 9)]
    assert fake.params["limit"] == "500"


async def test_get_pickups_without_zip(api: tuple[FakeAPI, OpenERZClient]) -> None:
    fake, client = api
    fake.reply(
        "/api/calendar.json",
        {"result": [{**PAPER_8001, "zip": "", "region": "basel", "area": "A"}]},
    )

    (pickup,) = await client.get_pickups("paper", region="basel")

    assert pickup.zip_code is None


@pytest.mark.parametrize(
    "entry",
    [
        {**PAPER_8001, "date": "not a date"},
        {key: value for key, value in PAPER_8001.items() if key != "date"},
        "not an object",
    ],
)
async def test_get_pickups_invalid_entry(
    api: tuple[FakeAPI, OpenERZClient], entry: object
) -> None:
    fake, client = api
    fake.reply("/api/calendar.json", {"result": [entry]})

    with pytest.raises(OpenERZResponseError, match="invalid pickup"):
        await client.get_pickups("paper", zip_code=8001)


@pytest.mark.parametrize("status", [400, 404, 500, 503])
async def test_error_status(api: tuple[FakeAPI, OpenERZClient], status: int) -> None:
    fake, client = api
    fake.reply("/api/calendar.json", status=status, body="Service Unavailable")

    with pytest.raises(OpenERZResponseError, match=f"status {status}"):
        await client.get_next_pickup("paper", zip_code=8001)


async def test_invalid_json(api: tuple[FakeAPI, OpenERZClient]) -> None:
    fake, client = api
    fake.reply("/api/calendar.json", body="<html>maintenance</html>")

    with pytest.raises(OpenERZResponseError, match="invalid JSON"):
        await client.get_next_pickup("paper", zip_code=8001)


@pytest.mark.parametrize("payload", [{"error": "unknown"}, ["not", "an", "object"]])
async def test_missing_result(
    api: tuple[FakeAPI, OpenERZClient], payload: object
) -> None:
    fake, client = api
    fake.reply("/api/calendar.json", payload)

    with pytest.raises(OpenERZResponseError, match="no result"):
        await client.get_next_pickup("paper", zip_code=8001)


async def test_connection_refused() -> None:
    """A server that cannot be reached raises OpenERZConnectionError."""
    async with aiohttp.ClientSession() as session:
        # Port 9 (discard) on localhost is closed on test machines
        client = OpenERZClient(session, base_url="http://127.0.0.1:9/api")
        with pytest.raises(OpenERZConnectionError, match="failed"):
            await client.get_next_pickup("paper", zip_code=8001)


async def test_timeout(api: tuple[FakeAPI, OpenERZClient]) -> None:
    """A server that does not answer in time raises OpenERZConnectionError."""
    fake, client = api

    async def slow() -> web.StreamResponse:
        await asyncio.sleep(1)
        return web.json_response({"result": []})

    fake.responses["/api/calendar.json"] = slow  # type: ignore[assignment]
    client._timeout = aiohttp.ClientTimeout(total=0.05)

    with pytest.raises(OpenERZConnectionError, match="timed out"):
        await client.get_next_pickup("paper", zip_code=8001)


async def test_list_regions(api: tuple[FakeAPI, OpenERZClient]) -> None:
    fake, client = api
    fake.reply("/api/parameter/regions", {"result": ["adliswil", "zurich"]})

    assert await client.list_regions() == ["adliswil", "zurich"]
    assert fake.params == {}


async def test_list_types(api: tuple[FakeAPI, OpenERZClient]) -> None:
    fake, client = api
    fake.reply("/api/parameter/types", {"result": ["paper", "waste"]})

    assert await client.list_types(region="zurich") == ["paper", "waste"]
    assert fake.params == {"region": "zurich"}


async def test_list_areas(api: tuple[FakeAPI, OpenERZClient]) -> None:
    fake, client = api
    fake.reply("/api/parameter/areas", {"result": [{"region": "horgen", "area": "A"}]})

    assert await client.list_areas(region="horgen") == [Area(region="horgen", area="A")]


async def test_list_areas_invalid(api: tuple[FakeAPI, OpenERZClient]) -> None:
    fake, client = api
    fake.reply("/api/parameter/areas", {"result": [{"region": "horgen"}]})

    with pytest.raises(OpenERZResponseError, match="invalid area"):
        await client.list_areas()
