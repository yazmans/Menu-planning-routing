#!/usr/bin/env python3
"""Step 5/7 (PLAN_instancia.md): model products as the matrices of `DatosNuevo`.

    model_products + stores -> productos, G_im[i][m], precio[m][s], disponible[m][s]

Nodes: 0 = home (no products), 1..|S| = `stores` in the given order.
precio[m][s] and disponible[m][s] are the ones of store s (no copying between
stores of a chain). If a store did not return product m, disponible[m][s] = 0.
Stops (ValueError) if an ingredient used by the recipes has no available product.
"""
from __future__ import annotations

from dataclasses import dataclass

from limpiar_productos import ModelProduct, missing_ingredients
from tiendas_reales import RealStore


@dataclass
class ProductMatrices:
    productos: list[str]            # names of the products m
    G_im: list[list[float]]         # G_im[i][m] grams of ingredient i in one unit of m
    precio: list[list[float]]       # precio[m][s], s in 0..|S| (0 = home, unused)
    disponible: list[list[int]]     # disponible[m][s] in {0, 1}
    tiendas: list[str]              # node names: ["casa", store 1, ...]


def product_name(p: ModelProduct, ingredientes: list[str]) -> str:
    """'arroz_900g_Soriana_11708713': ingredient, size, chain and id (unique)."""
    return f"{ingredientes[p.ingredient]}_{p.grams:g}g_{p.chain}_{p.product_id}"


def build_matrices(products: list[ModelProduct], stores: list[RealStore],
                   ingredientes: list[str], terms: dict[int, str]) -> ProductMatrices:
    missing = missing_ingredients(products, terms)
    if missing:
        raise ValueError("sin producto disponible en ninguna sucursal: " + ", ".join(missing))

    nodes = len(stores) + 1
    productos, precio, disponible = [], [], []
    G_im = [[] for _ in ingredientes]
    for p in products:
        productos.append(product_name(p, ingredientes))
        for i in range(len(ingredientes)):
            G_im[i].append(p.grams if i == p.ingredient else 0.0)
        row_p, row_d = [0.0] * nodes, [0] * nodes
        for s, st in enumerate(stores, start=1):
            if st.store_id in p.price:
                row_p[s] = p.price[st.store_id]
                row_d[s] = int(bool(p.available.get(st.store_id)))
        precio.append(row_p)
        disponible.append(row_d)
    tiendas = ["casa"] + [f"{st.chain} {st.name}" for st in stores]
    return ProductMatrices(productos, G_im, precio, disponible, tiendas)


def report(m: ProductMatrices, ingredientes: list[str]) -> None:
    """Products per store and ingredients available in each store."""
    print(f"{len(m.productos)} productos, {len(m.tiendas) - 1} sucursales")
    for s in range(1, len(m.tiendas)):
        n_av = sum(row[s] for row in m.disponible)
        ings = {i for i in range(len(ingredientes)) for k in range(len(m.productos))
                if m.G_im[i][k] > 0 and m.disponible[k][s]}
        print(f"  {s}. {m.tiendas[s]:45} {n_av:3} productos disp., "
              f"{len(ings):2}/{len(ingredientes)} ingredientes")
    empty = [m.tiendas[s] for s in range(1, len(m.tiendas))
             if not any(row[s] for row in m.disponible)]
    if empty:
        print("  [aviso] sucursales sin ningún producto disponible:", ", ".join(empty))


if __name__ == "__main__":
    import sys

    from construir_instancia import base_instance, search_terms
    from limpiar_productos import model_products
    from precios_sucursal import prices_by_store
    from tiendas_reales import real_stores

    max_km = float(sys.argv[1]) if len(sys.argv) > 1 else 3.0
    inst = base_instance()
    terms = search_terms(inst)
    origin, stores, apis = real_stores(max_km)
    found = prices_by_store(terms, stores, apis)
    products = model_products(found, terms, {st.store_id: st.chain for st in stores})
    try:
        mats = build_matrices(products, stores, inst.ingredientes, terms)
    except ValueError as e:
        sys.exit(f"No se puede armar la instancia: {e}")
    report(mats, inst.ingredientes)
    for k, name in enumerate(mats.productos):
        cells = " ".join(f"{mats.precio[k][s]:7.2f}{'' if mats.disponible[k][s] else '*'}"
                         for s in range(1, len(mats.tiendas)))
        print(f"  {name:45} {cells}")
    print("  (* = no disponible en esa sucursal)")
