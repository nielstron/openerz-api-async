# openerz-api-async

[![Build & Tests](https://github.com/nielstron/openerz-api-async/actions/workflows/build.yml/badge.svg)](https://github.com/nielstron/openerz-api-async/actions/workflows/build.yml)
[![PyPI](https://img.shields.io/pypi/v/openerz-api-async)](https://pypi.org/project/openerz-api-async/)

An asynchronous Python client for the [OpenERZ](https://openerz.metaodi.ch) API, which publishes the waste collection calendars of Entsorgung + Recycling Zürich and several other Swiss municipalities.

It is based on [openerz-api](https://github.com/misialq/openerz-api) by Michał Ziemski, rewritten for asyncio with explicit errors and request timeouts.

## Installation

```bash
pip install openerz-api-async
```

## Usage

```python
import asyncio

import aiohttp

from openerz_api_async import OpenERZClient, OpenERZError


async def main() -> None:
    async with aiohttp.ClientSession() as session:
        client = OpenERZClient(session)

        # Next paper collection at a postcode of the city of Zurich
        pickup = await client.get_next_pickup("paper", zip_code=8001)
        print(pickup.date if pickup else "no pickup in the next year")

        # Regions divided into collection areas need region and area
        pickup = await client.get_next_pickup("cardboard", region="horgen", area="A")

        # All pickups in a period, and the available parameters
        pickups = await client.get_pickups("waste", zip_code=8001, limit=10)
        regions = await client.list_regions()
        areas = await client.list_areas(region="horgen")
        types = await client.list_types(region="zurich")


asyncio.run(main())
```

## Errors and timeouts

The client never returns `None` for a failed request. It raises an `OpenERZError`:

- `OpenERZConnectionError` if the API cannot be reached or does not answer within the timeout (10 seconds by default, set with `OpenERZClient(session, timeout=...)`).
- `OpenERZResponseError` if the API returns an error status or an unexpected response.

`get_next_pickup` returns `None` only when there is no pickup in the requested period.

## Releasing

Bump `version` in `pyproject.toml`, commit, and push a matching tag, for example `0.1.1`.
The release workflow creates the GitHub release and publishes the package to PyPI.

## License

MIT, see [LICENSE.txt](LICENSE.txt).
