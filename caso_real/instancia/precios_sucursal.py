#!/usr/bin/env python3
"""Step 3/7 (PLAN_instancia.md): price and availability of each product in each store.

    prices_by_store(terms, stores) -> {ingredient i: {store_id: [row, ...]}}

Rows have the same format as search_ingredient (plus "id"), so step 4 cleans them
unchanged. Nothing is assumed equal across stores of a chain:
  * Chedraui: the search gives the catalogue (item ids); orderForms/simulation with
    seller = each store gives that store's price and availability.
  * Soriana: one session per store (Stores-SelectStore?id=...), then the search;
    a product that does not appear for that store is not available there.
Asks the supermarkets every time; nothing is stored.
"""
from __future__ import annotations

import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ubicaciones"))

from search_ingredient import (HEADERS, PAUSE_S, TIMEOUT_S, fetch, load_apis,  # noqa: E402
                               parse_soriana, parse_vtex, vtex_to_rows)
from supermarket_apis import ResponseStatus, SupermarketApi  # noqa: E402
from tiendas_reales import RealStore  # noqa: E402

CHEDRAUI_SIMULATION = "https://www.chedraui.com.mx/api/checkout/pub/orderForms/simulation?sc=1"
SORIANA_SELECT = ("https://www.soriana.com/on/demandware.store/Sites-Soriana-Site/default/"
                  "Stores-SelectStore?isStoreModal=true&id={id}&methodid=pickup")
RETRY_WAIT_S = 20     # Soriana sometimes answers 403 when asked too fast
NetErrors = (urllib.error.URLError, TimeoutError, OSError)

Found = dict[int, dict[str, list[dict]]]   # {ingredient i: {store_id: rows}}


# ---------- Chedraui ----------
def _simulate(item_ids: list[str], sellers: list[str]) -> dict[tuple[str, str], dict]:
    """{(item_id, seller): simulation item} for every item in every store, in one request."""
    body = {"items": [{"id": i, "quantity": 1, "seller": s} for i in item_ids for s in sellers]}
    req = urllib.request.Request(CHEDRAUI_SIMULATION, data=json.dumps(body).encode(),
                                 headers={**HEADERS, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        data = json.load(r)
    return {(it["id"], it["seller"]): it for it in data.get("items", [])}


def chedraui_rows(api: SupermarketApi, term: str, stores: list[RealStore]) -> dict[str, list[dict]]:
    resp, body = fetch(api, term)
    if resp.status != ResponseStatus.OK:
        print(f"  [aviso] {term}: Chedraui {resp.status.value} {resp.message}")
        return {}
    catalogue = vtex_to_rows(parse_vtex(body))       # one row per item, online price
    if not catalogue:
        return {st.store_id: [] for st in stores}
    sim = _simulate([r["id"] for r in catalogue], [st.store_id for st in stores])
    out = {}
    for st in stores:
        rows = []
        for r in catalogue:
            it = sim.get((r["id"], st.store_id))
            cents = it and (it.get("sellingPrice") or it.get("price"))
            if not cents:
                continue
            price = cents / 100                       # price of one step (unit_multiplier)
            if r["unidad_venta"] == "kg":
                price /= r["multiplicador"] or 1.0    # back to MXN/kg, as in the search rows
            rows.append({**r, "precio": round(price, 2),
                         "disponible": it.get("availability") == "available"})
        out[st.store_id] = rows
    return out


# ---------- Soriana ----------
def _soriana_session(store_id: str) -> urllib.request.OpenerDirector:
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    opener.addheaders = list(HEADERS.items())
    with opener.open(SORIANA_SELECT.format(id=store_id), timeout=TIMEOUT_S) as r:
        if json.load(r).get("storeId") != store_id:
            raise ValueError(f"Soriana no seleccionó la tienda {store_id}")
    return opener


def _soriana_search(opener, api: SupermarketApi, term: str) -> list[dict]:
    url = api.api.replace("{ingrediente}", urllib.parse.quote(term))
    for attempt in range(2):
        try:
            with opener.open(url, timeout=TIMEOUT_S) as r:
                return parse_soriana(r.read().decode("utf-8", errors="replace"))
        except NetErrors as e:
            if attempt:
                raise
            print(f"  [aviso] {term}: Soriana {e}; reintento en {RETRY_WAIT_S} s")
            time.sleep(RETRY_WAIT_S)
    return []


def soriana_rows(api: SupermarketApi, terms: dict[int, str],
                 stores: list[RealStore]) -> Found:
    """Store outer loop: one session per store, all ingredients inside it."""
    found: Found = {i: {} for i in terms}
    for st in stores:
        try:
            opener = _soriana_session(st.store_id)
        except (*NetErrors, ValueError) as e:
            print(f"  [aviso] Soriana {st.store_id}: {e}; sucursal sin datos")
            continue
        for i, term in terms.items():
            time.sleep(PAUSE_S)
            try:
                found[i][st.store_id] = [{**r, "disponible": True}
                                         for r in _soriana_search(opener, api, term)]
            except (*NetErrors, ValueError) as e:
                print(f"  [aviso] {term}: Soriana {st.store_id} {e}")
        print(f"  Soriana {st.store_id} {st.name}: listo")
    return found


# ---------- both ----------
def prices_by_store(terms: dict[int, str], stores: list[RealStore],
                    apis: list[SupermarketApi]) -> Found:
    """{ingredient i: {store_id: rows}} for every store; missing key = no data for it."""
    by_chain = {a.name: a for a in apis}
    found: Found = {i: {} for i in terms}
    ched = [st for st in stores if st.chain == "Chedraui"]
    if ched and "Chedraui" in by_chain:
        for n, (i, term) in enumerate(terms.items()):
            if n:
                time.sleep(PAUSE_S)
            try:
                found[i].update(chedraui_rows(by_chain["Chedraui"], term, ched))
            except (*NetErrors, ValueError, KeyError) as e:
                print(f"  [aviso] {term}: Chedraui simulación {e}")
        print(f"  Chedraui: {len(ched)} sucursales listas")
    sor = [st for st in stores if st.chain == "Soriana"]
    if sor and "Soriana" in by_chain:
        for i, rows_by_store in soriana_rows(by_chain["Soriana"], terms, sor).items():
            found[i].update(rows_by_store)
    return found


if __name__ == "__main__":
    from tiendas_reales import real_stores

    max_km = float(sys.argv[1]) if len(sys.argv) > 1 else 3.0
    terms = dict(enumerate(sys.argv[2:] or ["cebolla", "arroz"]))
    origin, stores, apis = real_stores(max_km)
    print(f"{len(stores)} sucursales a <= {max_km} km")
    found = prices_by_store(terms, stores, apis)
    for i, term in terms.items():
        print(f"\n{term}:")
        for st in stores:
            rows = found[i].get(st.store_id)
            if rows is None:
                print(f"  {st.store_id:15} sin datos")
                continue
            avail = [r for r in rows if r["disponible"]]
            first = ", ".join(f"{r['producto'][:28]} ${r['precio']}" for r in avail[:2])
            print(f"  {st.store_id:15} {len(rows):2} productos, {len(avail):2} disponibles  {first}")
