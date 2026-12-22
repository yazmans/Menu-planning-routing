"""Análisis de sensibilidad del modelo extendido con HiGHS: un parámetro a la vez.

Se parte de una instancia (por defecto nivel1) y se cambia UN parámetro del modelo extendido
dejando los demás en su valor original. Cada escenario se resuelve varias veces con semillas
distintas del solver, igual que en experimento_highs.

Parámetros (valor original entre paréntesis):
    c_km   costo por km en pesos para ponderar Z2                        (8)
    F      penalización fija por viaje, en km equivalentes               (10)
    kappa  capacidad del vehículo en litros                              (250)
    beta   penalización por receta activada, en pesos                    (30)
    lam    peso λ de Z1 en el objetivo ponderado                         (0.5)

Nota: el objetivo es λ·Z1 + (1-λ)·c_km·Z2, que da las mismas soluciones que Z1 + ((1-λ)/λ)·c_km·Z2.
Por eso variar λ equivale a variar c_km; basta con uno de los dos.

Cada escenario se resuelve en varias instancias del mismo nivel (--semillas-instancia 0 1 2), una
corrida por instancia (semilla del solver 0).

Terminal:
    python -m menus_milp.sensibilidad_highs --semillas-instancia 0 1 2 --tiempo 300     # F y kappa
    python -m menus_milp.sensibilidad_highs --parametros c_km --c_km 0 1 2 4 16 32 --tiempo 300

Salida: sensibilidad_corridas.csv (una fila por corrida) y sensibilidad_resumen.csv (promedios por
escenario de objetivo, gap, costo de compra, costo logístico, km, viajes, tiendas distintas, etc.).
"""
from __future__ import annotations

import argparse
import csv
import os

import pulp

from .experimento_highs import INSTANCIAS, _guardar, correr_corrida, resumir
from .highs import version_highs
from .instancias import generar_instancia

VALORES_DEFECTO = {
    "c_km": [0, 16, 32, 64],
    "F": [0, 50, 100],
    "kappa": [150, 500],
    "beta": [0, 60],
    "lam": [0.25, 0.75],
}


def valores_originales(instancia: str) -> dict:
    inst = generar_instancia(**INSTANCIAS[instancia]["params"])
    n = inst.nuevo
    return dict(c_km=n.c_km, F=n.F, kappa=n.kappa, beta=n.beta, lam=0.5)


def armar_escenarios(instancia: str, parametros, valores=None):
    """Lista de (nombre, cambios_instancia, opciones_modelo). Siempre incluye el escenario 'original'."""
    valores = valores or {}
    orig = valores_originales(instancia)
    esc = [("original", {}, {})]
    for p in parametros:
        for v in valores.get(p, VALORES_DEFECTO[p]):
            if float(v) == float(orig[p]):
                continue   # es el original
            if p == "lam":
                esc.append((f"lam={v:g}", {}, {"lam": float(v)}))
            else:
                esc.append((f"{p}={v:g}", {p: float(v)}, {}))
    return esc


def correr_sensibilidad(instancia="nivel1", parametros=("F", "kappa"), valores=None, semillas_instancia=(0, 1, 2),
                        corridas=1, semilla_inicial=0, tiempo_limite=None, gap_relativo=0.0, hilos=None,
                        salida_corridas="sensibilidad_corridas.csv", salida_resumen="sensibilidad_resumen.csv",
                        carpeta_logs="logs_sensibilidad", reanudar=True):
    if "extendido" not in INSTANCIAS[instancia]["modelos"]:
        raise ValueError(f"{instancia} no tiene modelo extendido")
    escenarios = armar_escenarios(instancia, parametros, valores)
    tl = float(tiempo_limite if tiempo_limite is not None else INSTANCIAS[instancia]["tiempo_limite"])
    filas, hechas = [], set()
    if reanudar and os.path.exists(salida_corridas):
        with open(salida_corridas, newline="", encoding="utf-8") as fh:
            filas = list(csv.DictReader(fh))
        hechas = {(f["instancia"], f["escenario"], int(float(f.get("semilla_instancia") or 0)),
                   int(f["semilla_solver"]), float(f["tiempo_limite"]), float(f["gap_relativo"])) for f in filas}
    tareas = [(e, si, semilla_inicial + r) for e in escenarios for si in semillas_instancia for r in range(corridas)]
    pendientes = sum(1 for (e, si, s) in tareas if (instancia, e[0], si, s, tl, float(gap_relativo)) not in hechas)
    print(f"{len(escenarios)} escenarios x {len(semillas_instancia)} instancias x {corridas} corridas; "
          f"pendientes {pendientes} (~{pendientes * tl / 3600:.1f} h con límite de {tl:g} s)", flush=True)
    for n, ((nombre, cambios, opciones), si, s) in enumerate(tareas, start=1):
        if (instancia, nombre, si, s, tl, float(gap_relativo)) in hechas:
            print(f"[{n}/{len(tareas)}] ya existe: {nombre} instancia {si} semilla {s}", flush=True)
            continue
        print(f"[{n}/{len(tareas)}] {nombre} instancia {si} semilla {s}...", end=" ", flush=True)
        fila = correr_corrida(instancia, "extendido", s, tl, gap_relativo, hilos, carpeta_logs,
                              revisar_tamano=not cambios and not opciones, escenario=nombre,
                              cambios_instancia=cambios, opciones_modelo=opciones, semilla_instancia=si)
        filas.append(fila)
        _guardar(filas, salida_corridas)
        _guardar(resumir(filas), salida_resumen)
        g = fila["gap"]
        print(f"{fila['estado']}  gap={'—' if g is None else f'{100 * g:.2f}%'}  "
              f"compra=${fila.get('costo_compra', '—')}  km={fila.get('distancia', '—')}  "
              f"viajes={fila.get('viajes', '—')}  tiendas={fila.get('tiendas_distintas', '—')}", flush=True)
    return filas


def main():
    ap = argparse.ArgumentParser(description="Sensibilidad del modelo extendido con HiGHS")
    ap.add_argument("--instancia", default="nivel1",
                    choices=[k for k, v in INSTANCIAS.items() if "extendido" in v["modelos"]])
    ap.add_argument("--parametros", nargs="+", default=["F", "kappa"], choices=list(VALORES_DEFECTO))
    for p in VALORES_DEFECTO:
        ap.add_argument(f"--{p}", nargs="+", type=float, default=None,
                        help=f"valores de {p} (por defecto {VALORES_DEFECTO[p]})")
    ap.add_argument("--semillas-instancia", nargs="+", type=int, default=[0, 1, 2])
    ap.add_argument("--corridas", type=int, default=1, help="corridas por instancia (semillas del solver)")
    ap.add_argument("--semilla-inicial", type=int, default=0)
    ap.add_argument("--tiempo", type=float, default=None, help="por defecto el de la instancia (900 s en nivel1)")
    ap.add_argument("--gap-relativo", type=float, default=0.0)
    ap.add_argument("--hilos", type=int, default=None)
    ap.add_argument("--salida", default="sensibilidad_corridas.csv")
    ap.add_argument("--resumen", default="sensibilidad_resumen.csv")
    ap.add_argument("--logs", default="logs_sensibilidad")
    ap.add_argument("--no-reanudar", action="store_true")
    a = ap.parse_args()
    valores = {p: getattr(a, p) for p in VALORES_DEFECTO if getattr(a, p) is not None}
    print(f"HiGHS {version_highs()}, PuLP {pulp.__version__}")
    correr_sensibilidad(a.instancia, a.parametros, valores, a.semillas_instancia, a.corridas, a.semilla_inicial, a.tiempo,
                        a.gap_relativo, a.hilos, a.salida, a.resumen, a.logs, reanudar=not a.no_reanudar)


if __name__ == "__main__":
    main()
