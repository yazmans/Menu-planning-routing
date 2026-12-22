"""Frente de Pareto del modelo extendido por ε-restricción (HiGHS).

Objetivos: Z1 = costo de compra + β·recetas activas  [MXN]
           Z2 = km recorridos + F·viajes             [km equivalentes]

Z2 sólo toma unos pocos valores (depende de qué tiendas se visitan y en cuántos viajes), así que el
frente se recorre punto por punto, de derecha a izquierda:

  0. Extremo de Z2:  min Z2 (puro, para que la cota dual sea una cota inferior válida de Z2*). Da la
     ruta más corta conocida. Esa solución es factible para cualquier ε >= su Z2, así que se usa como solución inicial
     en los pasos siguientes (HiGHS nunca empieza sin solución).
  1. Primer punto:   min Z1 + ρ·Z2, sin cota de Z2 (el extremo de menor costo).
  2. Siguiente:      min Z1 + ρ·Z2  s.a.  Z2 <= Z2(anterior) − δ
  3. Se repite el paso 2 hasta que no haya solución con Z2 menor (infactible o por debajo de la cota
     inferior de Z2* del paso 0), o se llegue a --max-puntos.

ρ (desempate) hace que, entre soluciones con el mismo Z1, se elija la de menor Z2 (evita puntos
débilmente dominados). δ = 0.0005: las distancias del generador tienen 3 decimales y F es entero, así
que dos valores distintos de Z2 difieren al menos 0.001.

A diferencia de la suma ponderada, este método también encuentra puntos no soportados (los que quedan
por encima de la envolvente convexa del frente).

Con tiempo límite un punto puede no ser óptimo (se guarda su gap). Si un punto no es óptimo, puede
existir otro punto del frente entre él y el anterior que no se encontró: el resultado es el frente
mejor conocido. La columna `optimo` indica qué puntos están demostrados.

Terminal:
    python -m menus_milp.epsilon_highs --instancia nivel1 --semillas-instancia 0 --tiempo 3600
    python -m menus_milp.epsilon_highs --solo-grafica                   # rehace las gráficas
Salida: epsilon_puntos.csv, epsilon_nivel1_inst0.png y, si existe pareto_puntos.csv,
        comparacion_frentes_nivel1_inst0.png (suma ponderada vs. ε-restricción).
"""
from __future__ import annotations

import argparse
import math
import os

import pulp

from .experimento_highs import INSTANCIAS, _guardar, _num, leer_corridas
from .highs import version_highs
from .pareto_highs import DESEMPATE_Z2, marcar_no_dominados, resolver_punto

DELTA = 0.0005


def frente_epsilon(instancia="nivel1", semilla_instancia=0, tiempo_limite=3600, tiempo_extremo=None,
                   max_puntos=15, delta=DELTA, rho=DESEMPATE_Z2, gap_relativo=0.0, semilla_solver=0, hilos=None,
                   salida="epsilon_puntos.csv", carpeta_logs="logs_epsilon", grafica=True):
    if "extendido" not in INSTANCIAS[instancia]["modelos"]:
        raise ValueError(f"{instancia} no tiene modelo extendido")
    tl = float(tiempo_limite)
    te = float(tiempo_extremo if tiempo_extremo is not None else tiempo_limite)
    todas = leer_corridas(salida)

    def mias():
        return [f for f in todas if f["instancia"] == instancia
                and int(float(f["semilla_instancia"])) == int(semilla_instancia)
                and float(f["tiempo_limite"]) in (tl, te)]

    def guardar():
        otras = [f for f in todas if f not in mias()]
        _guardar(otras + marcar_no_dominados(mias()), salida)

    def resolver(tipo, n, c1, c2, t, max_z2=None, inicio=None):
        fila, sol = resolver_punto(instancia, semilla_instancia, tipo, "", c1, c2, t, semilla_solver, hilos,
                                   carpeta_logs, max_z2=max_z2, inicio=inicio, gap_relativo=gap_relativo,
                                   nombre_log=f"eps_{n:02d}" if tipo == "epsilon" else "eps_extremo_Z2")
        fila.update(punto=n, etiqueta=("mín Z2" if tipo == "extremo_Z2" else f"ε{n}"),
                    epsilon=max_z2 if max_z2 is not None else "", optimo=int(fila["estado"] == "optimo"))
        todas.append(fila)
        guardar()
        print(f"{fila['estado']}  Z1={fila.get('Z1')}  Z2={fila.get('Z2')}  gap={fila['gap']}", flush=True)
        return fila, sol

    # 0. Extremo de Z2 (ruta más corta) -> cota inferior de Z2* y solución inicial para todos los puntos
    previas = {(f["tipo"], int(float(f["punto"]))): f for f in mias()}
    ext = previas.get(("extremo_Z2", 0))
    sol_z2 = None
    if ext is None:
        print(f"{instancia} inst {semilla_instancia}: extremo min Z2 (límite {te:g} s)...", end=" ", flush=True)
        ext, sol_z2 = resolver("extremo_Z2", 0, 0.0, 1.0, te)
    if _num(ext.get("Z2")) is None:
        print("El extremo de Z2 no encontró solución; aumente --tiempo-extremo.")
        return mias()
    z2_min_conocido = _num(ext["Z2"])
    # cota inferior de Z2*: la cota dual del extremo (se resolvió min Z2 puro)
    cota_z2 = _num(ext.get("cota"))
    cota_z2 = cota_z2 if cota_z2 is not None else -math.inf
    if sol_z2 is None:   # al reanudar no se guarda la solución del extremo; los puntos pendientes arrancan sin ella
        print("  (reanudando: los puntos pendientes arrancan sin solución inicial)", flush=True)

    # 1..n. Puntos del frente, de menor costo a menor recorrido
    n, epsilon = 1, None
    while n <= max_puntos:
        previa = previas.get(("epsilon", n))
        if previa is not None:
            fila = previa
            print(f"ya existe: ε{n}  Z1={fila.get('Z1')}  Z2={fila.get('Z2')}", flush=True)
        else:
            if epsilon is not None and epsilon < cota_z2 - 1e-9:
                print(f"ε = {epsilon:.4f} está por debajo de la cota inferior de Z2* ({cota_z2:.4f}): fin del frente.")
                break
            inicio = sol_z2 if (sol_z2 is not None and (epsilon is None or z2_min_conocido <= epsilon)) else None
            texto_eps = "sin cota" if epsilon is None else f"Z2 <= {epsilon:.4f}"
            print(f"{instancia} inst {semilla_instancia}: ε{n} ({texto_eps}, límite {tl:g} s)...", end=" ", flush=True)
            fila, sol = resolver("epsilon", n, 1.0, rho, tl, max_z2=epsilon, inicio=inicio)
            if sol is not None and _num(fila.get("Z2")) < z2_min_conocido - 1e-9:
                z2_min_conocido, sol_z2 = _num(fila["Z2"]), sol   # se encontró una ruta más corta
        if fila["estado"] == "infactible":
            print("Infactible: no hay soluciones con Z2 menor. Fin del frente.")
            break
        if _num(fila.get("Z2")) is None:
            print("Sin solución en el tiempo límite: podría haber más puntos con Z2 menor. Se detiene aquí.")
            break
        epsilon = _num(fila["Z2"]) - delta
        if _num(fila["Z2"]) <= z2_min_conocido + 1e-9 and (fila["estado"] == "optimo" or
                                                           _num(fila["Z2"]) <= cota_z2 + 1e-6):
            print("Se alcanzó el mínimo de Z2: fin del frente.")
            break
        n += 1
    guardar()
    if grafica:
        graficar_epsilon(salida, instancia, semilla_instancia)
        if os.path.exists("pareto_puntos.csv"):
            graficar_comparacion("pareto_puntos.csv", salida, instancia, semilla_instancia)
    return mias()


def _plt():
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        return plt
    except ImportError:
        print("matplotlib no está instalado: pip install matplotlib (la gráfica es opcional)")
        return None


def _puntos(ruta, instancia, semilla_instancia):
    return [f for f in leer_corridas(ruta) if f["instancia"] == instancia
            and int(float(f["semilla_instancia"])) == int(semilla_instancia) and _num(f.get("Z1")) is not None
            and not f["tipo"].endswith("_paso1")]


def graficar_epsilon(salida="epsilon_puntos.csv", instancia="nivel1", semilla_instancia=0, archivo=None):
    plt = _plt()
    filas = _puntos(salida, instancia, semilla_instancia) if plt else []
    if not filas:
        return None
    archivo = archivo or f"epsilon_{instancia}_inst{semilla_instancia}.png"
    nd = sorted([f for f in filas if str(f.get("no_dominado")) == "1" and str(f.get("duplicado")) != "1"],
                key=lambda f: _num(f["Z2"]))
    fig, ax = plt.subplots(figsize=(7, 4.5))
    ax.step([_num(f["Z2"]) for f in nd], [_num(f["Z1"]) for f in nd], where="post", color="#1F3A68", alpha=0.25)
    opt = [f for f in nd if str(f.get("optimo")) == "1"]
    no_opt = [f for f in nd if str(f.get("optimo")) != "1"]
    if opt:
        ax.scatter([_num(f["Z2"]) for f in opt], [_num(f["Z1"]) for f in opt], color="#1F3A68", s=40, zorder=3,
                   label="óptimo demostrado")
    if no_opt:
        ax.scatter([_num(f["Z2"]) for f in no_opt], [_num(f["Z1"]) for f in no_opt], facecolors="white",
                   edgecolors="#1F3A68", s=40, zorder=3, label="mejor conocido (con gap)")
    for f in nd:
        ax.annotate(f.get("etiqueta", ""), (_num(f["Z2"]), _num(f["Z1"])), textcoords="offset points",
                    xytext=(5, 4), fontsize=8, color="#444444")
    ax.set_xlabel("Z2: km recorridos + F·viajes [km equivalentes]")
    ax.set_ylabel("Z1: costo de compra + β·recetas [MXN]")
    ax.set_title(f"Frente de Pareto (ε-restricción) — {INSTANCIAS[instancia]['nombre']}, instancia {semilla_instancia}")
    ax.grid(alpha=0.3)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(archivo, dpi=200)
    plt.close(fig)
    print(f"Gráfica: {archivo}")
    return archivo


def graficar_comparacion(pareto_csv="pareto_puntos.csv", epsilon_csv="epsilon_puntos.csv", instancia="nivel1",
                         semilla_instancia=0, archivo=None):
    plt = _plt()
    if plt is None:
        return None
    pw = [f for f in _puntos(pareto_csv, instancia, semilla_instancia)
          if str(f.get("no_dominado")) == "1" and str(f.get("duplicado")) != "1"]
    pe = [f for f in _puntos(epsilon_csv, instancia, semilla_instancia)
          if str(f.get("no_dominado")) == "1" and str(f.get("duplicado")) != "1"]
    if not pw or not pe:
        return None
    archivo = archivo or f"comparacion_frentes_{instancia}_inst{semilla_instancia}.png"
    pw.sort(key=lambda f: _num(f["Z2"]))
    pe.sort(key=lambda f: _num(f["Z2"]))
    fig, ax = plt.subplots(figsize=(7, 4.5))
    ax.plot([_num(f["Z2"]) for f in pe], [_num(f["Z1"]) for f in pe], "o", color="#1F3A68", ms=7,
            label="ε-restricción")
    ax.plot([_num(f["Z2"]) for f in pw], [_num(f["Z1"]) for f in pw], "x--", color="#C0504D", ms=8, lw=1,
            label="suma ponderada")
    ax.set_xlabel("Z2: km recorridos + F·viajes [km equivalentes]")
    ax.set_ylabel("Z1: costo de compra + β·recetas [MXN]")
    ax.set_title(f"Comparación de frentes — {INSTANCIAS[instancia]['nombre']}, instancia {semilla_instancia}")
    ax.grid(alpha=0.3)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(archivo, dpi=200)
    plt.close(fig)
    print(f"Gráfica: {archivo}")
    return archivo


def main():
    ap = argparse.ArgumentParser(description="Frente de Pareto por ε-restricción (HiGHS)")
    ap.add_argument("--instancia", default="nivel1",
                    choices=[k for k, v in INSTANCIAS.items() if "extendido" in v["modelos"]])
    ap.add_argument("--semillas-instancia", nargs="+", type=int, default=[0])
    ap.add_argument("--tiempo", type=float, default=3600, help="tiempo límite de cada punto (s)")
    ap.add_argument("--tiempo-extremo", type=float, default=None, help="tiempo del extremo min Z2; por defecto --tiempo")
    ap.add_argument("--max-puntos", type=int, default=15)
    ap.add_argument("--gap-relativo", type=float, default=0.0,
                    help="detener cada punto al llegar a este gap (0 = demostrar óptimo)")
    ap.add_argument("--semilla-solver", type=int, default=0)
    ap.add_argument("--hilos", type=int, default=None)
    ap.add_argument("--salida", default="epsilon_puntos.csv")
    ap.add_argument("--logs", default="logs_epsilon")
    ap.add_argument("--solo-grafica", action="store_true")
    a = ap.parse_args()
    for s in a.semillas_instancia:
        if a.solo_grafica:
            graficar_epsilon(a.salida, a.instancia, s)
            if os.path.exists("pareto_puntos.csv"):
                graficar_comparacion("pareto_puntos.csv", a.salida, a.instancia, s)
            continue
        print(f"HiGHS {version_highs()}, PuLP {pulp.__version__}")
        frente_epsilon(a.instancia, s, a.tiempo, a.tiempo_extremo, a.max_puntos, gap_relativo=a.gap_relativo,
                       semilla_solver=a.semilla_solver, hilos=a.hilos, salida=a.salida, carpeta_logs=a.logs)


if __name__ == "__main__":
    main()
