"""Pruebas de desempeño de CBC: gap después de un tiempo límite.

    from menus_milp.experimentos import probar_gap
    fila = probar_gap(inst, "nuevo", tiempo_limite=60, tiempos_curva=(10, 30, 60))

Cada corrida:
  1. construye el modelo,
  2. resuelve con CBC con tiempo límite,
  3. lee del log el estado, el incumbente, la cota y el gap (no se confía en el estado de PuLP),
  4. reconstruye la curva incumbente/cota vs. tiempo (formato CBC 2.10) para reportar el gap a
     tiempos intermedios sin volver a resolver,
  5. verifica la solución con el verificador independiente.

Línea de comandos (genera un CSV):
    python -m menus_milp.experimentos --modelos anterior_continuas anterior_enteras nuevo \
        --semillas 0 1 2 --tiempo 60 --curva 10 30 60 --salida resultados.csv
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import time

from .cbc import calcular_gap, resolver
from .instancias import Instancia, generar_instancia
from .modelo_anterior import construir_modelo_anterior
from .modelo_nuevo import construir_modelo_nuevo
from .verificar import verificar_anterior, verificar_nuevo

MODELOS = ("anterior_continuas", "anterior_enteras", "nuevo")
_N = r"([-+]?\d+\.?\d*(?:[eE][-+]?\d+)?)"


def trayectoria_cbc(texto: str):
    """Lista de (tiempo_s, incumbente o None, cota o None) a partir de un log de CBC (2.10 o devel).

    Usa las líneas Cbc0010I (progreso cada ~100 nodos) y Cbc0004I/Cbc0012I (nuevas soluciones
    enteras). La cota sólo se conoce en los puntos donde CBC la imprime; entre puntos se usa la
    última impresa, por lo que el gap intermedio es una aproximación conservadora.
    """
    eventos = []
    for m in re.finditer(r"Cbc0010I After \d+ nodes, \d+ on tree, " + _N + r" best solution, best possible "
                         + _N + r" \(" + _N + r" seconds\)", texto):
        inc, cota, t = float(m.group(1)), float(m.group(2)), float(m.group(3))
        eventos.append((t, None if abs(inc) >= 1e49 else inc, cota))
    for m in re.finditer(r"Cbc00(?:04|12)I Integer solution of " + _N + r" found.*?\(" + _N + r" seconds\)", texto):
        eventos.append((float(m.group(2)), float(m.group(1)), None))
    for m in re.finditer(r"Continuous objective value is " + _N + r" - " + _N + r" seconds", texto):
        eventos.append((float(m.group(2)), None, float(m.group(1))))
    # Formato CBC "devel"/cbcbox: tabla "Nodes OnTree Depth BestSol Method BestBound Gap% Time(s)"
    for m in re.finditer(r"^\s*(?:★\s*)?\d+\s+\d+\s+\d+\s+(—|" + _N + r")\s+(?:\S+\s+)?" + _N +
                         r"\s+(?:—|" + _N + r"%)\s+" + _N + r"\s*$", texto, flags=re.M):
        inc = None if m.group(1) == "—" else float(m.group(1))
        eventos.append((float(m.group(5)), inc, float(m.group(3))))
    eventos.sort(key=lambda e: e[0])
    tray, inc, cota = [], None, None
    for t, i, c in eventos:
        if i is not None:
            inc = i if inc is None else min(inc, i)
        if c is not None:
            cota = c
        tray.append((t, inc, cota))
    return tray


def version_cbc(texto: str) -> str:
    m = re.search(r"Version:\s*(\S+)", texto) or re.search(r"CBC (devel \(git:[0-9a-f]+\))", texto)
    return m.group(1) if m else "desconocida"


def gap_en(tray, t):
    """Gap con la información disponible hasta el tiempo t (None si aún no hay incumbente)."""
    inc = cota = None
    for (tt, i, c) in tray:
        if tt > t:
            break
        inc, cota = i, c
    return calcular_gap(inc, cota), inc, cota


def construir(nombre: str, inst: Instancia, **kw):
    if nombre == "anterior_continuas":
        return construir_modelo_anterior(inst, "continuas", **kw)
    if nombre == "anterior_enteras":
        return construir_modelo_anterior(inst, "enteras", **kw)
    if nombre == "nuevo":
        return construir_modelo_nuevo(inst, **kw)
    raise ValueError(f"Modelo desconocido: {nombre}. Opciones: {MODELOS}")


def probar_gap(inst: Instancia, modelo: str, tiempo_limite: float, tiempos_curva=(), opciones_modelo=None,
               hilos=None, binario="pulp", carpeta_logs=None, verificar=True) -> dict:
    """Resuelve `modelo` sobre `inst` con CBC y regresa una fila con el gap y metadatos."""
    opciones_modelo = dict(opciones_modelo or {})
    t0 = time.perf_counter()
    mod = construir(modelo, inst, **opciones_modelo)
    t_constr = time.perf_counter() - t0
    ruta_log = None
    if carpeta_logs:
        os.makedirs(carpeta_logs, exist_ok=True)
        ruta_log = os.path.join(carpeta_logs, f"{modelo}_i{len(inst.ingredientes)}_ra{len(inst.anterior.recetas)}"
                                              f"_rn{len(inst.nuevo.recetas)}_tie{len(inst.nuevo.tiendas) - 1}"
                                              f"_d{inst.dias}_s{inst.semilla}_t{tiempo_limite:g}.log")
    r = resolver(mod.prob, tiempo_limite=tiempo_limite, hilos=hilos, ruta_log=ruta_log, binario=binario)

    fila = dict(modelo=modelo, semilla=inst.semilla, n_ingredientes=len(inst.ingredientes),
                n_proteinas=len(inst.P), n_complementos=len(inst.NP),
                n_recetas=len(inst.nuevo.recetas if modelo == "nuevo" else inst.anterior.recetas),
                n_productos=len(inst.nuevo.productos),
                n_tiendas=len(inst.nuevo.tiendas) - 1, dias=inst.dias, tiempo_limite=tiempo_limite,
                opciones=";".join(f"{k}={v}" for k, v in sorted(opciones_modelo.items())),
                **{f"n_{k}": v for k, v in mod.tamano().items()},
                tiempo_construccion_s=round(t_constr, 3), **r.como_dict())

    with open(r.ruta_log, encoding="utf-8", errors="replace") as f:
        texto_log = f.read()
    fila["version_cbc"] = version_cbc(texto_log)
    if tiempos_curva:
        tray = trayectoria_cbc(texto_log)
        # Punto final: al terminar CBC el resultado es el del log final (p. ej. optimalidad demostrada)
        # Mismo reloj interno de CBC que las líneas de progreso
        m = re.findall(r"Cbc000[15]I (?:Search completed|Partial search).*?\(" + _N + r" seconds\)", texto_log)
        if not m:
            m = re.findall(r"Time \(Wallclock seconds\):\s*" + _N, texto_log)
        t_fin = float(m[-1]) if m else r.tiempo_s
        if r.objetivo is not None:
            tray.append((t_fin, r.objetivo, r.cota))
        for t in tiempos_curva:
            g, inc, _ = gap_en(tray, t)
            fila[f"gap_t{t:g}"] = g
            fila[f"inc_t{t:g}"] = inc

    if verificar and r.objetivo is not None:
        sol = mod.solucion()
        if modelo == "nuevo":
            rep = verificar_nuevo(inst, sol, corregir_fugas=opciones_modelo.get("corregir_fugas", True))
            fila.update({f"obj_{k}": v for k, v in rep.objetivos.items()})
        else:
            rep = verificar_anterior(inst, sol, compras=modelo.split("_")[1],
                                     reserva_complemento=opciones_modelo.get("reserva_complemento", "poster"),
                                     corregir_fugas=opciones_modelo.get("corregir_fugas", False))
            fila["obj_costo"] = rep.objetivos["costo"]
        fila["violaciones"] = len(rep.violaciones)
        fila["advertencias"] = len(rep.advertencias)
        fila["primera_violacion"] = rep.violaciones[0] if rep.violaciones else ""
    return fila


def correr_experimento(modelos, semillas, tiempo_limite, tiempos_curva=(), salida="resultados_gap.csv",
                       parametros_instancia=None, opciones_modelo=None, carpeta_logs="logs", hilos=None,
                       binario="pulp"):
    """Corre todas las combinaciones modelo x semilla y escribe un CSV (agregando filas al terminar cada una)."""
    parametros_instancia = parametros_instancia or {}
    opciones_modelo = opciones_modelo or {}
    filas = []
    for s in semillas:
        inst = generar_instancia(semilla=s, **parametros_instancia)
        for mname in modelos:
            fila = probar_gap(inst, mname, tiempo_limite, tiempos_curva, opciones_modelo.get(mname),
                              hilos=hilos, binario=binario, carpeta_logs=carpeta_logs)
            filas.append(fila)
            print(f"{mname:>20} semilla={s:<3} estado={fila['estado']:<26} obj={fila['objetivo']} "
                  f"gap={fila['gap']} viol={fila.get('violaciones')}", flush=True)
            columnas = []
            for f in filas:
                columnas += [c for c in f if c not in columnas]
            with open(salida, "w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=columnas)
                w.writeheader()
                w.writerows(filas)
    return filas


def main():
    ap = argparse.ArgumentParser(description="Gap de CBC con tiempo límite")
    ap.add_argument("--modelos", nargs="+", default=list(MODELOS), choices=MODELOS)
    ap.add_argument("--semillas", nargs="+", type=int, default=[0, 1, 2])
    ap.add_argument("--tiempo", type=float, default=60)
    ap.add_argument("--curva", nargs="*", type=float, default=[])
    ap.add_argument("--salida", default="resultados_gap.csv")
    ap.add_argument("--logs", default="logs")
    ap.add_argument("--hilos", type=int, default=None)
    ap.add_argument("--binario", default="pulp", help="pulp | sistema | ruta al ejecutable de cbc")
    ap.add_argument("--n-proteinas", type=int, default=6)
    ap.add_argument("--n-complementos", type=int, default=10)
    ap.add_argument("--n-tiendas", type=int, default=4)
    ap.add_argument("--dias", type=int, default=7)
    a = ap.parse_args()
    correr_experimento(a.modelos, a.semillas, a.tiempo, a.curva, a.salida,
                       dict(n_proteinas=a.n_proteinas, n_complementos=a.n_complementos,
                            n_tiendas=a.n_tiendas, dias=a.dias),
                       carpeta_logs=a.logs, hilos=a.hilos, binario=a.binario)


if __name__ == "__main__":
    main()
