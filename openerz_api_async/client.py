"""Asynchronous client for the OpenERZ API."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from typing import Any

import aiohttp

from .exceptions import OpenERZConnectionError, OpenERZResponseError
from .models import Area, Pickup

BASE_URL = "https://openerz.metaodi.ch/api"
DEFAULT_TIMEOUT = 10.0
# Number of calendar entries requested per page
PAGE_SIZE = 500
# Entries requested by get_next_pickup, so that one entry dropped by the
# filter check cannot hide the next matching pickup
NEXT_PICKUP_CANDIDATES = 10


class OpenERZClient:
    """Client for the OpenERZ waste collection calendar API.

    The caller owns the aiohttp session and is responsible for closing it.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        base_url: str = BASE_URL,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialize the client.

        Args:
            session: The aiohttp session used for all requests.
            base_url: The base URL of the OpenERZ API.
            timeout: Seconds a request may take in total before it fails.
        """
        self._session = session
        self._base_url = base_url.rstrip("/")
        self._timeout = aiohttp.ClientTimeout(total=timeout)

    async def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        """Get a JSON endpoint and return the decoded response.

        Raises:
            OpenERZConnectionError: If the request fails or times out.
            OpenERZResponseError: If the API returns an error status or a
                response without a "result" field.
        """
        url = f"{self._base_url}{path}"
        query = [
            (key, str(value)) for key, value in params.items() if value is not None
        ]
        try:
            async with self._session.get(
                url,
                params=query,
                headers={"accept": "application/json"},
                timeout=self._timeout,
            ) as response:
                if response.status >= 400:
                    raise OpenERZResponseError(
                        f"OpenERZ returned status {response.status} for {path}"
                    )
                data = await response.json(content_type=None)
        except (TimeoutError, asyncio.TimeoutError) as err:
            raise OpenERZConnectionError(
                f"Request to OpenERZ timed out for {path}"
            ) from err
        except aiohttp.ClientError as err:
            raise OpenERZConnectionError(
                f"Request to OpenERZ failed for {path}: {err}"
            ) from err
        except ValueError as err:
            raise OpenERZResponseError(
                f"OpenERZ returned invalid JSON for {path}"
            ) from err
        if not isinstance(data, dict) or not isinstance(data.get("result"), list):
            raise OpenERZResponseError(f"OpenERZ returned no result for {path}")
        return data

    async def _get_strings(self, path: str, params: dict[str, Any]) -> list[str]:
        """Get a parameter endpoint whose result is a list of strings."""
        result = (await self._get(path, params))["result"]
        if not all(isinstance(entry, str) for entry in result):
            raise OpenERZResponseError(f"OpenERZ returned an invalid list for {path}")
        return list(result)

    async def get_pickups(
        self,
        waste_type: str,
        *,
        zip_code: int | None = None,
        region: str | None = None,
        area: str | None = None,
        start: date | None = None,
        end: date | None = None,
        limit: int | None = None,
    ) -> list[Pickup]:
        """Return the scheduled pickups of a waste type, sorted by date.

        Either zip_code or region must be given. Use area to select one
        collection area of a region that is divided into several areas; the
        pickups of the whole region are included. All pickups in the period
        are fetched, page by page, unless limit caps the number of entries
        requested from the API.

        Raises:
            ValueError: If neither zip_code nor region is given.
            OpenERZConnectionError: If the request fails or times out.
            OpenERZResponseError: If the API returns an error or an
                unexpected response.
        """
        if zip_code is None and region is None:
            raise ValueError("Either zip_code or region must be given")
        entries: list[Any] = []
        while limit is None or len(entries) < limit:
            page_size = (
                PAGE_SIZE if limit is None else min(PAGE_SIZE, limit - len(entries))
            )
            data = await self._get(
                "/calendar.json",
                {
                    "types": waste_type,
                    "zip": zip_code,
                    "region": region,
                    "area": area,
                    "start": start.isoformat() if start else None,
                    "end": end.isoformat() if end else None,
                    "sort": "date",
                    "offset": len(entries),
                    "limit": page_size,
                    "lang": "en",
                },
            )
            page = data["result"]
            entries.extend(page)
            total = (data.get("_metadata") or {}).get("total_count")
            if (
                len(page) < page_size
                or not isinstance(total, int)
                or len(entries) >= total
            ):
                break
        try:
            pickups = [Pickup.from_dict(entry) for entry in entries]
        except (KeyError, TypeError, ValueError) as err:
            raise OpenERZResponseError("OpenERZ returned an invalid pickup") from err
        # Guard against the API ignoring a filter. Entries without an area
        # belong to the whole region and are returned for every area.
        return [
            pickup
            for pickup in pickups
            if pickup.waste_type == waste_type
            and (zip_code is None or pickup.zip_code == zip_code)
            and (region is None or pickup.region == region)
            and (area is None or not pickup.area or pickup.area.lower() == area.lower())
        ]

    async def get_next_pickup(
        self,
        waste_type: str,
        *,
        zip_code: int | None = None,
        region: str | None = None,
        area: str | None = None,
        days: int = 365,
        today: date | None = None,
    ) -> Pickup | None:
        """Return the next pickup of a waste type within the given days.

        Returns None if there is no pickup in that period, for example
        because the calendar of the next year is not published yet.

        Raises:
            ValueError: If neither zip_code nor region is given.
            OpenERZConnectionError: If the request fails or times out.
            OpenERZResponseError: If the API returns an error or an
                unexpected response.
        """
        start = today or date.today()
        pickups = await self.get_pickups(
            waste_type,
            zip_code=zip_code,
            region=region,
            area=area,
            start=start,
            end=start + timedelta(days=days),
            limit=NEXT_PICKUP_CANDIDATES,
        )
        return pickups[0] if pickups else None

    async def list_regions(self) -> list[str]:
        """Return the regions covered by OpenERZ."""
        return await self._get_strings("/parameter/regions", {})

    async def list_types(self, region: str | None = None) -> list[str]:
        """Return the waste types, optionally only those of one region."""
        return await self._get_strings("/parameter/types", {"region": region})

    async def list_areas(self, region: str | None = None) -> list[Area]:
        """Return the collection areas, optionally only those of one region."""
        result = (await self._get("/parameter/areas", {"region": region}))["result"]
        try:
            return [
                Area(region=entry["region"], area=entry["area"]) for entry in result
            ]
        except (KeyError, TypeError) as err:
            raise OpenERZResponseError("OpenERZ returned an invalid area") from err
