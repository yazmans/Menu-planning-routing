#!/usr/bin/env python3
"""Step 2: find the supermarkets nearest to the current location.

Pipeline (each stage feeds the next):
    get_origin -> find_supermarkets_cached -> nearest -> show

Only the supermarkets are saved (supermarkets_cache.json): if the location is
the same, they are read from there instead of searched again.

Part 2/3: find_supermarkets (OpenStreetMap, via Nominatim).
"""
from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

from ubicacion_actual import Location, get_ip_location

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
HEADERS = {"User-Agent": "menu-planning-routing/0.1"}
CACHE_PATH = Path(__file__).with_name("supermarkets_cache.json")


@dataclass
class Supermarket:
    name: str
    lat: float
    lon: float
    address: str = ""

    @property
    def coords(self) -> tuple[float, float]:
        return (self.lat, self.lon)


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Straight-line distance in km between two (lat, lon) points."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def get_origin() -> Location:
    """Current location, in memory only."""
    return get_ip_location()


def find_supermarkets(origin: Location, radius_m: int = 2000) -> list[Supermarket]:
    """Supermarkets in a box of +-radius_m around the origin (max 50 results)."""
    dlat = radius_m / 111_320                               
    dlon = dlat / max(math.cos(math.radians(origin.lat)), 1e-6)
    params = urllib.parse.urlencode({
        "amenity": "supermarket", "format": "jsonv2", "limit": 50,
        "addressdetails": 1, "bounded": 1,
        "viewbox": f"{origin.lon - dlon},{origin.lat + dlat},{origin.lon + dlon},{origin.lat - dlat}",
    })
    req = urllib.request.Request(f"{NOMINATIM_URL}?{params}", headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        results = json.load(r)

    supermarkets = []
    for x in results:
        if x.get("type") != "supermarket":
            continue
        a = x.get("address", {})
        street = " ".join(p for p in (a.get("road"), a.get("house_number")) if p)
        address = ", ".join(p for p in (street, a.get("suburb") or a.get("neighbourhood"),
                                         a.get("city"), a.get("postcode")) if p)
        supermarkets.append(Supermarket(
            name=x.get("name") or "(sin nombre)",
            lat=float(x["lat"]), lon=float(x["lon"]), address=address,
        ))
    return supermarkets


def cache_key(origin: Location, radius_m: int) -> str:
    return f"{origin.lat:.3f},{origin.lon:.3f},{radius_m}"


def find_supermarkets_cached(origin: Location, radius_m: int = 2000,
                             path: Path = CACHE_PATH) -> list[Supermarket]:
    """find_supermarkets, but reuses the saved result for the same location."""
    cache = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    key = cache_key(origin, radius_m)
    if key in cache:
        print(f"[cache] usando {path.name} ({key})")
        return [Supermarket(**s) for s in cache[key]]

    supermarkets = find_supermarkets(origin, radius_m)
    cache[key] = [asdict(s) for s in supermarkets]
    path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[cache] guardado en {path.name} ({key})")
    return supermarkets


def pipeline() -> tuple[Location, list[Supermarket]]:
    origin = get_origin()
    supermarkets = find_supermarkets_cached(origin)
    # Part 3/3 will add: show(nearest(origin, supermarkets, n))
    return origin, supermarkets


if __name__ == "__main__":
    origin, supermarkets = pipeline()
    print(f"Origen: {origin.to_text()} ({origin.lat}, {origin.lon}) [{origin.source}]")
    print(f"{len(supermarkets)} supermercados encontrados:")
    for s in supermarkets[:5]:
        print(f"  {s.name} ({s.lat:.6f}, {s.lon:.6f}) {s.address}")
