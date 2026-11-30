"""Data returned by the OpenERZ client."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any


@dataclass(frozen=True)
class Pickup:
    """A scheduled waste collection."""

    date: date
    waste_type: str
    region: str
    area: str
    zip_code: int | None
    station: str
    description: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Pickup:
        """Create a pickup from an entry of the calendar endpoint."""
        return cls(
            date=date.fromisoformat(data["date"]),
            waste_type=data["waste_type"],
            region=data["region"],
            area=str(data.get("area") or ""),
            zip_code=int(data["zip"]) if data.get("zip") else None,
            station=data.get("station") or "",
            description=data.get("description") or "",
        )


@dataclass(frozen=True)
class Area:
    """A collection area within a region."""

    region: str
    area: str
