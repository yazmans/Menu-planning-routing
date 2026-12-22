#!/usr/bin/env python3
"""Search one ingredient in a list of supermarkets and return the prices as JSON.

Nothing is stored: every run asks the supermarkets again.

Pipeline:
    load_apis -> search_ingredient -> fetch -> parse (by typeResponse)

Each supermarket is processed according to its `typeResponse`:
    JSON_VTEX -> parse_vtex   (Chedraui)
    HTML      -> HTML_PARSERS[name] (Soriana); without a parser -> NOT_JSON
Walmart and Bodega Aurrera answer with an anti-bot page ("/blocked"): they are
reported as HTTP_ERROR, never as an exception.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path
from typing import Callable

from supermarket_apis import (ApiResponse, MeasurementUnit, ResponseStatus,
                              SupermarketApi, TypeResponse, VtexItem,
                              VtexOffer, VtexProduct, VtexSeller)

APIS_PATH = Path(__file__).parent.parent / "supermarket_apis.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                         "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0"}
TIMEOUT_S = 20
PAUSE_S = 1.0   # at most 1 request per second

SIZE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|kilos?|gr?s?|gramos|ml|lts?|litros?|l)\b",
                     re.IGNORECASE)
SIZE_UNITS = {"kg": "kg", "kilo": "kg", "kilos": "kg", "g": "g", "gr": "g", "grs": "g",
              "gs": "g", "gramos": "g", "ml": "ml", "l": "l", "lt": "l", "lts": "l",
              "litro": "l", "litros": "l"}


# ---------- 1. load the list of APIs ----------
def load_apis(path: Path = APIS_PATH) -> list[SupermarketApi]:
    entries = json.loads(path.read_text(encoding="utf-8"))
    return [SupermarketApi(name=e["supermercado"], api=e["api"],
                           typeResponse=TypeResponse(e.get("typeResponse", "unknown")))
            for e in entries]


# ---------- 2. request (never raises) ----------
def fetch(api: SupermarketApi, ingredient: str) -> tuple[ApiResponse, str]:
    """Return the response metadata and the raw body text."""
    url = api.api.replace("{ingrediente}", urllib.parse.quote(ingredient))
    resp = ApiResponse(supermarket=api, ingredient=ingredient,
                       status=ResponseStatus.OK)
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            resp.http_status = r.status
            resp.content_type = r.headers.get("Content-Type", "")
            body = r.read().decode("utf-8", errors="replace")
            if "/blocked" in r.geturl():
                resp.status = ResponseStatus.HTTP_ERROR
                resp.message = "blocked by anti-bot page"
            return resp, body
    except urllib.error.HTTPError as e:
        resp.status, resp.http_status = ResponseStatus.HTTP_ERROR, e.code
        resp.message = str(e)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        resp.status, resp.message = ResponseStatus.NETWORK_ERROR, str(e)
    return resp, ""


# ---------- 3. parsers ----------
def parse_size(name: str) -> dict | None:
    """'Leche Lala 1 Litro' -> {'cantidad': 1.0, 'unidad': 'l'}."""
    m = SIZE_RE.search(name)
    if not m:
        return None
    unit = SIZE_UNITS.get(m.group(2).lower())
    return {"cantidad": float(m.group(1).replace(",", ".")), "unidad": unit} if unit else None


def parse_vtex(body: str) -> list[VtexProduct]:
    """Chedraui JSON -> list[VtexProduct]. Raises ValueError if the shape is unknown."""
    data = json.loads(body)
    if not isinstance(data, list):
        raise ValueError("VTEX response is not a list")
    products = []
    for p in data:
        items = []
        for it in p.get("items", []):
            sellers = []
            for s in it.get("sellers", []):
                o = s.get("commertialOffer", {})
                sellers.append(VtexSeller(
                    seller_id=str(s.get("sellerId", "")),
                    seller_name=s.get("sellerName", ""),
                    seller_default=bool(s.get("sellerDefault", False)),
                    offer=VtexOffer(
                        price=float(o.get("Price", 0)),
                        list_price=float(o.get("ListPrice", 0)),
                        price_without_discount=float(o.get("PriceWithoutDiscount", 0)),
                        available_quantity=int(o.get("AvailableQuantity", 0)),
                        is_available=bool(o.get("IsAvailable", False)),
                        price_valid_until=o.get("PriceValidUntil"))))
            try:
                unit = MeasurementUnit(it.get("measurementUnit", "un"))
            except ValueError:
                unit = MeasurementUnit.UNIT
            items.append(VtexItem(item_id=str(it.get("itemId", "")), name=it.get("name", ""),
                                  ean=it.get("ean", ""), measurement_unit=unit,
                                  unit_multiplier=float(it.get("unitMultiplier", 1)),
                                  sellers=sellers))
        products.append(VtexProduct(product_id=str(p["productId"]),
                                    product_name=p.get("productName", ""),
                                    brand=p.get("brand", ""), link=p.get("link", ""),
                                    categories=p.get("categories", []), items=items))
    return products


def vtex_to_rows(products: list[VtexProduct]) -> list[dict]:
    """One row per item (presentation) using its default seller."""
    rows = []
    for p in products:
        for it in p.items:
            seller = next((s for s in it.sellers if s.seller_default),
                          it.sellers[0] if it.sellers else None)
            if seller is None:
                continue
            o = seller.offer
            rows.append({
                "id": it.item_id,
                "producto": it.name or p.product_name, "marca": p.brand,
                "precio": o.price, "precio_lista": o.list_price,
                "unidad_venta": it.measurement_unit.value,
                "multiplicador": it.unit_multiplier,
                "contenido": parse_size(it.name or p.product_name),
                "disponible": o.is_available and o.available_quantity > 0,
                "link": p.link})
    return rows


SORIANA_TILE = '<div class="product" data-pid="'
SORIANA_NAME = re.compile(r'product-tile--link[^>]*>\s*([^<]+?)\s*<')
SORIANA_LINK = re.compile(r'<a href="(/[^"]+\.html)"')
SORIANA_PRICE = re.compile(r'cart-price-option-b">\s*<span[^>]*>\s*\$\s*([\d,]+\.\d\d)')
SORIANA_LIST = re.compile(r'class="value\s*" content="([\d.]+)"')
SORIANA_UNIT = re.compile(r'class="txt-unit[^"]*">\s*([^<]+?)\s*<')


def parse_soriana(body: str) -> list[dict]:
    """Soriana search page (HTML) -> rows. Raises ValueError if no tiles found."""
    tiles = body.split(SORIANA_TILE)[1:]
    rows = []
    for t in tiles:
        name, price = SORIANA_NAME.search(t), SORIANA_PRICE.search(t)
        if not name or not price:
            continue
        p = float(price.group(1).replace(",", ""))
        lst, unit, link = SORIANA_LIST.search(t), SORIANA_UNIT.search(t), SORIANA_LINK.search(t)
        rows.append({
            "id": t.split('"', 1)[0],
            "producto": name.group(1), "marca": "",
            "precio": p, "precio_lista": float(lst.group(1)) if lst else p,
            "unidad_venta": "kg" if unit and "KG" in unit.group(1).upper() else "un",
            "multiplicador": 1.0,
            "contenido": parse_size(name.group(1)),
            "disponible": True,
            "link": "https://www.soriana.com" + link.group(1) if link else ""})
    if tiles and not rows:
        raise ValueError("Soriana tiles found but none could be parsed")
    return rows


HTML_PARSERS: dict[str, Callable[[str], list[dict]]] = {"Soriana": parse_soriana}


# ---------- 4. search one ingredient in every supermarket ----------
def search_one(api: SupermarketApi, ingredient: str) -> dict:
    resp, body = fetch(api, ingredient)
    rows: list[dict] = []
    if resp.status == ResponseStatus.OK:
        try:
            if api.typeResponse == TypeResponse.JSON_VTEX:
                if "json" not in resp.content_type:
                    resp.status, resp.message = ResponseStatus.NOT_JSON, "expected JSON"
                else:
                    resp.products = parse_vtex(body)
                    rows = vtex_to_rows(resp.products)
            elif api.typeResponse == TypeResponse.HTML and api.name in HTML_PARSERS:
                rows = HTML_PARSERS[api.name](body)
            else:
                resp.status = ResponseStatus.NOT_JSON
                resp.message = f"no parser for {api.name} ({api.typeResponse.value})"
        except (ValueError, KeyError, TypeError) as e:
            resp.status, resp.message = ResponseStatus.UNKNOWN_FORMAT, str(e)
    return {"supermercado": api.name, "typeResponse": api.typeResponse.value,
            "status": resp.status.value, "http_status": resp.http_status,
            "message": resp.message, "productos": rows}


def search_ingredient(ingredient: str, supermarkets: list[SupermarketApi]) -> dict:
    """Search `ingredient` in each supermarket and return a JSON-ready dict."""
    results = []
    for i, api in enumerate(supermarkets):
        if i:
            time.sleep(PAUSE_S)
        results.append(search_one(api, ingredient))
    return {"ingrediente": ingredient, "fecha": date.today().isoformat(),
            "resultados": results}


if __name__ == "__main__":
    import sys
    ingredient = sys.argv[1] if len(sys.argv) > 1 else "leche"
    print(json.dumps(search_ingredient(ingredient, load_apis()), ensure_ascii=False, indent=2))
