"""Experimento de escalamiento: gap de CBC con tiempo límite al aumentar ingredientes y recetas.

Cada "nivel" es un conjunto de parámetros del generador de instancias. Para cada nivel, cada
semilla y cada modelo se resuelve con el mismo tiempo límite y se escribe una fila en un solo CSV.
El CSV se reescribe después de cada corrida, así que si se interrumpe no se pierde lo ya hecho, y
con reanudar=True se saltan las corridas que ya están en el archivo.

Desde Python:

    from menus_milp.escalamiento import correr_escalamiento
    niveles = [
        dict(n_proteinas=6,  n_complementos=10, recetas_extra_anterior=4,  recetas_comp_nuevo=8),
        dict(n_proteinas=8,  n_complementos=14, recetas_extra_anterior=8,  recetas_comp_nuevo=12),
        dict(n_proteinas=10, n_complementos=18, recetas_extra_anterior=12, recetas_comp_nuevo=16),
    ]
    correr_escalamiento(niveles, semillas=[0, 1, 2], modelos=["anterior_enteras", "nuevo"],
                        tiempo_limite=120, tiempos_curva=(30, 60, 120), salida="escalamiento.csv")

Desde la terminal (las listas se emparejan posición por posición: nivel 1 = primeros valores, etc.):

    python -m menus_milp.escalamiento --proteinas 6 8 10 --complementos 10 14 18 \\
        --recetas-extra 4 8 12 --recetas-comp 8 12 16 --semillas 0 1 2 \\
        --modelos anterior_enteras nuevo --tiempo 120 --curva 30 60 120 --salida escalamiento.csv
"""
from __future__ import annotations

import argparse
import csv
import os

from .experimentos import MODELOS, probar_gap
from .instancias import generar_instancia


def _escribir(filas, salida):
    columnas = []
    for f in filas:
        columnas += [c for c in f if c not in columnas]
    tmp = salida + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columnas)
        w.writeheader()
        w.writerows(filas)
    os.replace(tmp, salida)


def correr_escalamiento(niveles, semillas, modelos, tiempo_limite, tiempos_curva=(), salida="escalamiento.csv",
                        parametros_fijos=None, opciones_modelo=None, carpeta_logs="logs_escalamiento",
                        hilos=None, binario="pulp", reanudar=True):
    """niveles: lista de dicts con parámetros de generar_instancia (n_proteinas, n_complementos,
    recetas_extra_anterior, recetas_comp_nuevo, n_tiendas, dias, ...).
    parametros_fijos: parámetros iguales en todos los niveles (p. ej. n_tiendas=4)."""
    parametros_fijos = parametros_fijos or {}
    opciones_modelo = opciones_modelo or {}
    for mname in modelos:
        if mname not in MODELOS:
            raise ValueError(f"Modelo desconocido: {mname}. Opciones: {MODELOS}")

    filas, hechas = [], set()
    if reanudar and os.path.exists(salida):
        with open(salida, newline="", encoding="utf-8") as fh:
            filas = list(csv.DictReader(fh))
        hechas = {(f["nivel"], f["semilla"], f["modelo"], f["tiempo_limite"]) for f in filas}

    total = len(niveles) * len(semillas) * len(modelos)
    n = 0
    for idx, nivel in enumerate(niveles, start=1):
        params = {**parametros_fijos, **nivel}
        for s in semillas:
            inst = generar_instancia(semilla=s, **params)
            for mname in modelos:
                n += 1
                llave = (str(idx), str(s), mname, str(float(tiempo_limite)))
                if llave in hechas:
                    print(f"[{n}/{total}] ya existe: nivel {idx}, semilla {s}, {mname}", flush=True)
                    continue
                fila = probar_gap(inst, mname, tiempo_limite, tiempos_curva, opciones_modelo.get(mname),
                                  hilos=hilos, binario=binario, carpeta_logs=carpeta_logs)
                fila = {"nivel": idx, **{f"param_{k}": v for k, v in params.items()}, **fila}
                fila["tiempo_limite"] = float(tiempo_limite)
                filas.append(fila)
                _escribir(filas, salida)
                gap = fila["gap"]
                print(f"[{n}/{total}] nivel {idx} ({fila['n_ingredientes']} ingr., {fila['n_recetas']} recetas) "
                      f"semilla {s} {mname}: {fila['estado']}, gap="
                      f"{'—' if gap is None else f'{100 * gap:.2f}%'}, viol={fila.get('violaciones')}", flush=True)
    return filas


def main():
    ap = argparse.ArgumentParser(description="Gap de CBC al aumentar ingredientes y recetas")
    ap.add_argument("--proteinas", nargs="+", type=int, required=True)
    ap.add_argument("--complementos", nargs="+", type=int, required=True)
    ap.add_argument("--recetas-extra", nargs="+", type=int, required=True,
                    help="recetas de complemento extra del modelo anterior (además de 6 base)")
    ap.add_argument("--recetas-comp", nargs="+", type=int, required=True,
                    help="recetas de guarnición del modelo nuevo (además de 1-2 platos fuertes por proteína)")
    ap.add_argument("--semillas", nargs="+", type=int, default=[0, 1, 2])
    ap.add_argument("--modelos", nargs="+", default=["anterior_enteras", "nuevo"], choices=MODELOS)
    ap.add_argument("--tiempo", type=float, default=120)
    ap.add_argument("--curva", nargs="*", type=float, default=[])
    ap.add_argument("--tiendas", type=int, default=4)
    ap.add_argument("--dias", type=int, default=7)
    ap.add_argument("--salida", default="escalamiento.csv")
    ap.add_argument("--logs", default="logs_escalamiento")
    ap.add_argument("--hilos", type=int, default=None)
    ap.add_argument("--binario", default="pulp")
    ap.add_argument("--no-reanudar", action="store_true")
    a = ap.parse_args()
    largos = {len(a.proteinas), len(a.complementos), len(a.recetas_extra), len(a.recetas_comp)}
    if len(largos) != 1:
        ap.error("--proteinas, --complementos, --recetas-extra y --recetas-comp deben tener el mismo número de valores")
    niveles = [dict(n_proteinas=p, n_complementos=c, recetas_extra_anterior=re_, recetas_comp_nuevo=rc)
               for p, c, re_, rc in zip(a.proteinas, a.complementos, a.recetas_extra, a.recetas_comp)]
    correr_escalamiento(niveles, a.semillas, a.modelos, a.tiempo, a.curva, a.salida,
                        parametros_fijos=dict(n_tiendas=a.tiendas, dias=a.dias), carpeta_logs=a.logs,
                        hilos=a.hilos, binario=a.binario, reanudar=not a.no_reanudar)


if __name__ == "__main__":
    main()
