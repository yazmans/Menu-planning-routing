#!/usr/bin/env python3
"""Step 4/7 (PLAN_instancia.md): from "what each store sells" to "model product".

    prices_by_store rows -> is_ingredient -> grams_and_price -> merge by id -> select

A model product is one purchase unit of one ingredient, identified by its id in the
chain (the same id in several stores of that chain), with known grams and a price
and availability *per store*:
  * is_ingredient: the ingredient is one of the first words of the name and no
    banned word appears ("Consomé de Pollo", "Arroz con Tomate Knorr" are out).
  * grams_and_price: sold by kg -> one unit = unit_multiplier kg (Chedraui) or
    1 kg ("... Kg" without a number, Soriana); otherwise grams from the name;
    eggs from the number of pieces. Rows without grams are dropped.
  * select: per ingredient and chain keep the cheapest per kg (best store) and the
    smallest whose price per kg is at most MAX_PRICE_RATIO times the cheapest.
"""
from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass, field

FIRST_WORDS = 3   # the ingredient must appear within the first 3 words
BANNED = {
    "consome", "sopa", "sabor", "polvo", "sazonador", "condimento", "condimentado",
    "condimentados", "sal", "snack", "botana", "semilla", "pan", "alimento", "perros",
    "albondiga", "nuggets", "taquitos", "rostizado", "rostizada", "frito", "ensalada",
    "hamburguesa", "papel", "precocido", "knorr", "verduras", "mexicana", "primavera",
    "fideos", "fideo", "clara", "claras", "espanola", "vinagre", "aros", "torta", "bollo",
    "refritos", "carnitas", "deshebrada", "molidos", "caldillo", "crujientes", "hojuelas",
    "concentrado", "margarina", "tortillinas", "figura", "pasta", "chipotle",
    "higado", "patas", "codorniz", "pelado", "molino",
}
PIECE_GRAMS = {"huevo": 60.0}   # average weight of one piece
MAX_PRICE_RATIO = 2.0           # the small one may cost at most 2x the cheapest per kg

SIZE_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|kilos?|gramos?|grs?|g|ml|lts?|litros?|l)\b")
TO_GRAMS = {"kg": 1000, "kilo": 1000, "kilos": 1000, "g": 1, "gr": 1, "grs": 1,
            "gramo": 1, "gramos": 1, "ml": 1, "l": 1000, "lt": 1000, "lts": 1000,
            "litro": 1000, "litros": 1000}   # ml and l with density 1 for now
PIECES_RE = re.compile(r"(\d+)\s*(piezas|pzas?|pz)\b")
PER_KG_RE = re.compile(r"\b(kg|kilo)\b")


@dataclass
class ModelProduct:
    ingredient: int     # index i in inst.ingredientes
    chain: str          # "Chedraui", "Soriana"
    product_id: str     # id inside the chain (same in all its stores)
    name: str
    grams: float        # grams of the ingredient in one purchase unit (G_im)
    price: dict[str, float] = field(default_factory=dict)      # {store_id: MXN per unit}
    available: dict[str, bool] = field(default_factory=dict)   # {store_id: in stock}

    def best_price_per_kg(self) -> float:
        """Cheapest MXN/kg among the stores where it is available (inf if none)."""
        prices = [p for s, p in self.price.items() if self.available.get(s)]
        return min(prices) / self.grams * 1000 if prices else float("inf")


def normalize(text: str) -> str:
    """'Pechuga de Pollo &aacute;' -> 'pechuga de pollo a' (no accents, no entities)."""
    text = unicodedata.normalize("NFKD", html.unescape(html.unescape(text)))
    return "".join(ch for ch in text if not unicodedata.combining(ch)).lower()


def is_ingredient(name: str, ingredient: str) -> bool:
    """The first word of `ingredient` within the first words of the name, the rest of
    its words anywhere ('calabaza italiana'), and no banned word."""
    words = re.findall(r"[a-z]+", normalize(name))
    parts = normalize(ingredient).split()
    forms = [{w, w + "s", w + "es"} for w in parts]
    if not forms[0] & set(words[:FIRST_WORDS]):
        return False
    if any(not f & set(words) for f in forms[1:]):
        return False
    return not (BANNED - set().union(*forms)) & set(words)


def grams_and_price(row: dict, ingredient: str) -> tuple[float, float] | None:
    """(grams, price) of one purchase unit, or None if the grams are unknown."""
    name, price = normalize(row["producto"]), float(row["precio"])
    if price <= 0:
        return None
    size = SIZE_RE.search(name)
    if row.get("unidad_venta") == "kg":                       # sold by weight
        step = float(row.get("multiplicador") or 1.0)
        return 1000 * step, price * step
    if size is None and PER_KG_RE.search(name):               # "Cebolla blanca Kg"
        return 1000.0, price
    if size is not None:
        grams = float(size.group(1).replace(",", ".")) * TO_GRAMS[size.group(2)]
        return (grams, price) if grams > 0 else None
    pieces = PIECES_RE.search(name)
    piece_g = PIECE_GRAMS.get(normalize(ingredient))
    if pieces and piece_g:                                    # "Huevo Blanco 30 Piezas"
        return int(pieces.group(1)) * piece_g, price
    return None


def merge_rows(i: int, ingredient: str, chain: str,
               rows_by_store: dict[str, list[dict]]) -> list[ModelProduct]:
    """Rows of the stores of one chain -> one ModelProduct per product id."""
    products: dict[str, ModelProduct] = {}
    for store_id, rows in rows_by_store.items():
        for row in rows:
            if not is_ingredient(row["producto"], ingredient):
                continue
            gp = grams_and_price(row, ingredient)
            if gp is None:
                continue
            grams, price = round(gp[0], 1), round(gp[1], 2)
            pid = str(row.get("id") or row["producto"])
            mp = products.setdefault(pid, ModelProduct(
                ingredient=i, chain=chain, product_id=pid, grams=grams,
                name=html.unescape(html.unescape(row["producto"]))))
            if grams != mp.grams:         # same id, other size: keep the first one
                continue
            mp.price[store_id] = price
            mp.available[store_id] = bool(row.get("disponible", True))
    return [mp for mp in products.values() if any(mp.available.values())]


def select(products: list[ModelProduct]) -> list[ModelProduct]:
    """Cheapest per kg and smallest not too expensive (one product if they are the same)."""
    if not products:
        return []
    cheapest = min(products, key=ModelProduct.best_price_per_kg)
    limit = cheapest.best_price_per_kg() * MAX_PRICE_RATIO
    smallest = min((p for p in products if p.best_price_per_kg() <= limit),
                   key=lambda p: (p.grams, p.best_price_per_kg()))
    return [cheapest] if smallest is cheapest else [cheapest, smallest]


def model_products(found: dict[int, dict[str, list[dict]]], terms: dict[int, str],
                   chain_of_store: dict[str, str]) -> list[ModelProduct]:
    """Output of prices_by_store -> at most 2 products per ingredient and chain."""
    result = []
    for i, by_store in found.items():
        by_chain: dict[str, dict[str, list[dict]]] = {}
        for store_id, rows in by_store.items():
            by_chain.setdefault(chain_of_store[store_id], {})[store_id] = rows
        for chain, rows_by_store in by_chain.items():
            result.extend(select(merge_rows(i, terms[i], chain, rows_by_store)))
    return result


def missing_ingredients(products: list[ModelProduct], terms: dict[int, str]) -> list[str]:
    """Ingredients with no product available in any store (the model would be infeasible)."""
    have = {p.ingredient for p in products if any(p.available.values())}
    return [t for i, t in terms.items() if i not in have]


if __name__ == "__main__":
    import sys

    from precios_sucursal import prices_by_store
    from tiendas_reales import real_stores

    max_km = float(sys.argv[1]) if len(sys.argv) > 1 else 3.0
    terms = dict(enumerate(sys.argv[2:] or ["cebolla", "arroz"]))
    origin, stores, apis = real_stores(max_km)
    found = prices_by_store(terms, stores, apis)
    products = model_products(found, terms, {st.store_id: st.chain for st in stores})
    for p in products:
        print(f"\n{terms[p.ingredient]} / {p.chain}: {p.name} ({p.grams:.0f} g, id {p.product_id})")
        for st in stores:
            if st.store_id in p.price:
                mark = "disp." if p.available[st.store_id] else "agot."
                print(f"    {st.store_id:15} ${p.price[st.store_id]:8.2f}  {mark}")
            elif st.chain == p.chain:
                print(f"    {st.store_id:15}  no aparece")
    print("\nSin producto disponible:", ", ".join(missing_ingredients(products, terms)) or "ninguno")
