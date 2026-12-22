#!/usr/bin/env python3
"""Build a model instance with real products, prices and nearby stores.

Steps done (PLAN_instancia.md):
    1. base_instance, search_terms: recipes from `generar_instancia` and the
       ingredients they use.
    3. search_products: those ingredients searched in the chains of step 2.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "menus_milp"))
sys.path.insert(0, str(ROOT / "caso_real" / "ubicaciones"))

from menus_milp import Instancia, generar_instancia  # noqa: E402
from search_ingredient import PAUSE_S, search_ingredient  # noqa: E402
from supermarket_apis import SupermarketApi  # noqa: E402

# Model names have no accents; the supermarkets search better with them.
SEARCH_NAMES = {"atun": "atún"}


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


if __name__ == "__main__":
    from tiendas_reales import real_stores

    max_km = float(sys.argv[1]) if len(sys.argv) > 1 else 2.0
    inst = base_instance()
    terms = search_terms(inst)
    print(f"{len(inst.nuevo.recetas)} recetas, {len(inst.ingredientes)} ingredientes, "
          f"{len(terms)} usados en recetas")
    for i, term in terms.items():
        kind = "proteína" if inst.es_proteina[i] else "complemento"
        print(f"  {i:2} {term:12} {inst.clase[i]:10} {kind}")

    origin, stores, apis = real_stores(max_km)
    print(f"\n{len(stores)} tiendas a <= {max_km} km; buscando en: "
          f"{', '.join(a.name for a in apis)}")
    products = search_products(terms, apis)
    missing = [terms[i] for i, by_chain in products.items() if not any(by_chain.values())]
    print("Sin productos:", ", ".join(missing) or "ninguno")
