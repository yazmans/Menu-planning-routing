#!/usr/bin/env python3
"""Build a model instance with real products, prices and nearby stores.

Steps done (PLAN_instancia.md):
    1. base_instance, search_terms: recipes from `generar_instancia` and the
       ingredients they use.
    3. search_products: those ingredients searched in the chains of step 2.
    6. real_instance: the synthetic instance with the real stores (coords, d) and
       the matrices of step 5; `anterior` with the cheapest real product per kg.
"""
from __future__ import annotations

import math
import sys
import time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "menus_milp"))
sys.path.insert(0, str(ROOT / "caso_real" / "ubicaciones"))

from menus_milp import Instancia, generar_instancia  # noqa: E402
from next_supermarket import haversine_km  # noqa: E402
from search_ingredient import PAUSE_S, search_ingredient  # noqa: E402
from supermarket_apis import SupermarketApi  # noqa: E402

# Model name -> text the supermarkets know: accents, and the name the stores use
# ("calabacita" is sold as "Calabaza Italiana"; searching "calabacita" finds none).
SEARCH_NAMES = {"atun": "atún", "calabacita": "calabaza italiana"}
EARTH_KM = 6371.0088
DETOUR = 1.25   # road / straight line, the same factor as generar_instancia


def base_instance(**kwargs) -> Instancia:
    """Synthetic instance whose recipes, H, V, demand, etc. are kept as is."""
    return generar_instancia(**kwargs)


def used_ingredients(inst: Instancia) -> list[int]:
    """Indices i of the ingredients that appear in at least one recipe of the new model."""
    E = inst.nuevo.E
    return [i for i in inst.I if any(e > 0 for e in E[i])]


def search_terms(inst: Instancia) -> dict[int, str]:
    """{ingredient index: text to search in the supermarkets}."""
    return {i: SEARCH_NAMES.get(inst.ingredientes[i], inst.ingredientes[i])
            for i in used_ingredients(inst)}


def search_products(terms: dict[int, str],
                    apis: list[SupermarketApi]) -> dict[int, dict[str, list[dict]]]:
    """{ingredient index: {chain: raw product rows}} for the chains that answered OK.

    Asks the supermarkets every time (nothing is stored). A chain that fails
    for one ingredient is left out for that ingredient and reported.
    """
    found: dict[int, dict[str, list[dict]]] = {}
    for n, (i, term) in enumerate(terms.items(), 1):
        if n > 1:
            time.sleep(PAUSE_S)
        result = search_ingredient(term, apis)
        found[i] = {}
        for r in result["resultados"]:
            if r["status"] == "ok":
                found[i][r["supermercado"]] = r["productos"]
            else:
                print(f"  [aviso] {term}: {r['supermercado']} {r['status']} {r['message']}")
        counts = ", ".join(f"{c} {len(rows)}" for c, rows in found[i].items()) or "nada"
        print(f"  [{n}/{len(terms)}] {term}: {counts}")
    return found


def project_km(origin: tuple[float, float], point: tuple[float, float]) -> tuple[float, float]:
    """(lat, lon) -> (x, y) in km from the origin (equirectangular; x east, y north)."""
    lat0, lon0 = map(math.radians, origin)
    lat, lon = map(math.radians, point)
    return (round(EARTH_KM * (lon - lon0) * math.cos(lat0), 3),
            round(EARTH_KM * (lat - lat0), 3))


def road_km(points: list[tuple[float, float]]) -> list[list[float]]:
    """d[s][s'] = haversine_km x DETOUR between (lat, lon) points."""
    return [[round(DETOUR * haversine_km(a, b), 3) if a != b else 0.0 for b in points]
            for a in points]


def cheapest_per_ingredient(products) -> dict[int, tuple[float, float]]:
    """{i: (MXN per unit, grams per unit)} of the cheapest available product per kg."""
    best = {}
    for p in products:
        kg = p.best_price_per_kg()
        if kg < float("inf") and (p.ingredient not in best or kg < best[p.ingredient][0]):
            price = min(v for s, v in p.price.items() if p.available.get(s))
            best[p.ingredient] = (kg, (price, p.grams))
    return {i: unit for i, (_, unit) in best.items()}


def real_instance(inst: Instancia, origin, stores, mats, products) -> Instancia:
    """Step 6: `inst` with the real stores and products; the recipes do not change.

    origin: Location of home; stores: RealStore in the order of `mats`
    (ProductMatrices of step 5); products: the ModelProduct behind `mats`.
    Ingredients with no real product (not used by the new recipes) keep their
    synthetic `costo` and `gramos_unidad` in `anterior`.
    """
    points = [(origin.lat, origin.lon)] + [st.coords for st in stores]
    nuevo = replace(inst.nuevo, productos=mats.productos, G_im=mats.G_im,
                    tiendas=mats.tiendas, coords=[project_km(points[0], q) for q in points],
                    d=road_km(points), precio=mats.precio, disponible=mats.disponible)
    costo, gramos = list(inst.anterior.costo), list(inst.anterior.gramos_unidad)
    for i, (price, grams) in cheapest_per_ingredient(products).items():
        costo[i], gramos[i] = price, grams
    anterior = replace(inst.anterior, costo=costo, gramos_unidad=gramos)
    return replace(inst, nuevo=nuevo, anterior=anterior)


if __name__ == "__main__":
    from limpiar_productos import model_products
    from matrices_modelo import build_matrices, report
    from precios_sucursal import prices_by_store
    from tiendas_reales import real_stores

    max_km = float(sys.argv[1]) if len(sys.argv) > 1 else 3.0
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).with_name("instancia_real.json")
    inst = base_instance()
    terms = search_terms(inst)
    print(f"{len(inst.nuevo.recetas)} recetas, {len(terms)} ingredientes usados en recetas")
    origin, stores, apis = real_stores(max_km)
    found = prices_by_store(terms, stores, apis)
    products = model_products(found, terms, {st.store_id: st.chain for st in stores})
    try:
        mats = build_matrices(products, stores, inst.ingredientes, terms)
    except ValueError as e:
        sys.exit(f"No se puede armar la instancia: {e}")
    report(mats, inst.ingredientes)

    real = real_instance(inst, origin, stores, mats, products)
    n = real.nuevo
    print(f"\nNodos (x, y km desde la casa) y d[casa][s] (km por calle):")
    for s, (name, xy) in enumerate(zip(n.tiendas, n.coords)):
        print(f"  {s}. {name:45} ({xy[0]:6.2f}, {xy[1]:6.2f})  d = {n.d[0][s]:5.2f}")
    print("\nanterior (producto real más barato por kg):")
    for i in terms:
        a = real.anterior
        print(f"  {inst.ingredientes[i]:12} ${a.costo[i]:7.2f} / {a.gramos_unidad[i]:6.0f} g")

    real.a_json(str(out))
    print(f"\nInstancia guardada en {out}")
