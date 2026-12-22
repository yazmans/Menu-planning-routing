#!/usr/bin/env python3
"""Step 2/7 (PLAN_instancia.md): nearby stores of each chain, with their store ID.

    get_origin -> STORE_FINDERS[chain](origin) -> stores_within(max_km)
               -> osm_without_id (report only)

The stores come from each chain (not from OpenStreetMap) because the store ID is
what later gives the price and availability of *that* store:
    Chedraui: /api/checkout/pub/pickup-points  -> seller id "chedrauimx0023"
    Soriana:  Stores-FindStores (one fixed list per radius; they are joined) -> "0105"
OpenStreetMap stores of those chains with no chain store nearby are reported:
they stay out because there are no prices for them.
"""
from __future__ import annotations

import json
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ubicaciones"))

from next_supermarket import (Supermarket, find_supermarkets_cached,  # noqa: E402
                              get_origin, haversine_km)
from search_ingredient import HEADERS, PAUSE_S, TIMEOUT_S, load_apis  # noqa: E402
from supermarket_apis import SupermarketApi  # noqa: E402
from ubicacion_actual import Location  # noqa: E402

CHEDRAUI_PICKUP = ("https://www.chedraui.com.mx/api/checkout/pub/pickup-points"
                   "?geoCoordinates={lon};{lat}")
SORIANA_FINDER = ("https://www.soriana.com/on/demandware.store/Sites-Soriana-Site/default/"
                  "Stores-FindStores?showMap=false&radius={radius}")
SORIANA_RADII = (15, 30, 50, 100, 300)   # each radius returns a different fixed list
SAME_PLACE_KM = 0.15                     # an OSM store this close to a chain store is that store


@dataclass
class RealStore:
    chain: str          # as in supermarket_apis.json, e.g. "Soriana"
    store_id: str       # id inside the chain: "chedrauimx0023", "0105"
    name: str
    lat: float
    lon: float
    address: str
    km: float = 0.0     # straight-line distance from the origin

    @property
    def coords(self) -> tuple[float, float]:
        return (self.lat, self.lon)


def _get_json(url: str):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return json.load(r)


def chedraui_stores(origin: Location) -> list[RealStore]:
    data = _get_json(CHEDRAUI_PICKUP.format(lon=origin.lon, lat=origin.lat))
    stores = []
    for item in data.get("items", []):
        pp = item["pickupPoint"]
        a = pp.get("address", {})
        lon, lat = a["geoCoordinates"]
        street = " ".join(p for p in (a.get("street"), a.get("number")) if p)
        stores.append(RealStore(chain="Chedraui", store_id=pp["id"].split("_")[0],
                                name=pp.get("friendlyName", ""), lat=float(lat), lon=float(lon),
                                address=", ".join(p for p in (street, a.get("city")) if p)))
    return stores


def soriana_stores(origin: Location) -> list[RealStore]:
    """The finder ignores the location, so every radius list is joined and filtered later."""
    found: dict[str, RealStore] = {}
    for n, radius in enumerate(SORIANA_RADII):
        if n:
            time.sleep(PAUSE_S)
        try:
            data = _get_json(SORIANA_FINDER.format(radius=radius))
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            print(f"  [aviso] Soriana radio {radius}: {e}")
            continue
        for s in data.get("stores", []):
            if s.get("latitude") is None or s.get("longitude") is None:
                continue
            found[s["ID"]] = RealStore(
                chain="Soriana", store_id=s["ID"],
                name=f"Soriana {s.get('fullFormat', '')} {s.get('name', '')}".strip(),
                lat=float(s["latitude"]), lon=float(s["longitude"]),
                address=", ".join(p for p in (s.get("address1"), s.get("city"),
                                              s.get("postalCode")) if p))
    return list(found.values())


STORE_FINDERS: dict[str, Callable[[Location], list[RealStore]]] = {
    "Chedraui": chedraui_stores, "Soriana": soriana_stores}


def stores_within(origin: Location, stores: list[RealStore], max_km: float) -> list[RealStore]:
    """Stores at most max_km away (straight line), nearest first."""
    for st in stores:
        st.km = round(haversine_km(origin.coords, st.coords), 3)
    return sorted((st for st in stores if st.km <= max_km), key=lambda st: st.km)


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch)).lower()


def osm_without_id(origin: Location, stores: list[RealStore], chains: list[str],
                   max_km: float) -> list[Supermarket]:
    """OpenStreetMap stores of these chains that match no chain store (report only)."""
    osm = find_supermarkets_cached(origin, radius_m=round(max_km * 1000))
    missing = []
    for s in osm:
        chain = next((c for c in chains if _normalize(c) in _normalize(s.name)), None)
        if chain is None or haversine_km(origin.coords, s.coords) > max_km:
            continue
        if not any(st.chain == chain and haversine_km(st.coords, s.coords) <= SAME_PLACE_KM
                   for st in stores):
            missing.append(s)
    return missing


def real_stores(max_km: float = 2.0) -> tuple[Location, list[RealStore], list[SupermarketApi]]:
    """Origin, the chain stores within max_km, and the APIs of the chains that have them."""
    origin = get_origin()
    apis = [a for a in load_apis() if a.name in STORE_FINDERS]
    stores: list[RealStore] = []
    for api in apis:
        try:
            stores += STORE_FINDERS[api.name](origin)
        except (urllib.error.URLError, TimeoutError, OSError, KeyError, ValueError) as e:
            print(f"  [aviso] no se pudieron leer las sucursales de {api.name}: {e}")
    stores = stores_within(origin, stores, max_km)
    used = {st.chain for st in stores}
    return origin, stores, [a for a in apis if a.name in used]


if __name__ == "__main__":
    max_km = float(sys.argv[1]) if len(sys.argv) > 1 else 2.0
    origin, stores, apis = real_stores(max_km)
    print(f"Origen: {origin.to_text()} ({origin.lat}, {origin.lon})")
    print(f"{len(stores)} sucursales con ID a <= {max_km} km:")
    for st in stores:
        print(f"  {st.km:6.2f} km  {st.chain:8} {st.store_id:15} {st.name} - {st.address}")
    print("Cadenas a buscar:", ", ".join(a.name for a in apis) or "(ninguna)")
    missing = osm_without_id(origin, stores, list(STORE_FINDERS), max_km)
    if missing:
        print("En OpenStreetMap pero sin ID en la cadena (quedan fuera):")
        for s in missing:
            print(f"  {haversine_km(origin.coords, s.coords):6.2f} km  {s.name} - {s.address}")
