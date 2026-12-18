#!/usr/bin/env python3
"""Step 1: get the current location (approximate, via IP) and save it."""
from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass, asdict
from typing import Optional


@dataclass
class Location:
    lat: float
    lon: float
    city: Optional[str] = None
    region: Optional[str] = None       # state
    country: Optional[str] = None      # ISO code, e.g. "MX"
    postal_code: Optional[str] = None
    street: Optional[str] = None       # filled in later, if you geocode
    number: Optional[str] = None
    neighborhood: Optional[str] = None
    source: str = "ip"                 # "ip", "gps", "manual", "geocoding"

    @property
    def coords(self) -> tuple[float, float]:
        return (self.lat, self.lon)

    def to_text(self) -> str:
        parts = [
            f"{self.street} {self.number}".strip() if self.street else None,
            self.neighborhood, self.city, self.region, self.postal_code, self.country,
        ]
        return ", ".join(p for p in parts if p)

    @classmethod
    def from_ipinfo(cls, data: dict) -> "Location":
        lat, lon = map(float, data["loc"].split(","))
        return cls(
            lat=lat, lon=lon,
            city=data.get("city"),
            region=data.get("region"),
            country=data.get("country"),
            postal_code=data.get("postal"),
            source="ip",
        )


def get_ip_location() -> Location:
    with urllib.request.urlopen("https://ipinfo.io/json", timeout=10) as r:
        return Location.from_ipinfo(json.load(r))


def save(location: Location, path: str = "location.json") -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(asdict(location), f, ensure_ascii=False, indent=2)


def load(path: str = "location.json") -> Location:
    with open(path, encoding="utf-8") as f:
        return Location(**json.load(f))


def main():
    location = get_ip_location()
    print(f"Address: {location.to_text()}")
    print(f"lat, lon: {location.lat}, {location.lon}")
    save(location)


if __name__ == "__main__":
    main()