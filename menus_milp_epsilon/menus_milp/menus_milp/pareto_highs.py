"""Frente de Pareto del modelo extendido por suma ponderada normalizada (HiGHS).

Objetivos: Z1 = costo de compra + β·recetas activas  [MXN]
           Z2 = km recorridos + F·viajes             [km equivalentes]

Procedimiento (tabla de pagos lexicográfica):
  1. Extremo A: paso 1 min Z1; paso 2 min Z2 s.a. Z1 <= Z1(paso 1)  -> Z1_ideal = Z1(A), Z2_nadir = Z2(A)
  2. Extremo B: paso 1 min Z2; paso 2 min Z1 s.a. Z2 <= Z2(paso 1)  -> Z2_ideal = Z2(B), Z1_nadir = Z1(B)
     El paso 2 arranca con la solución del paso 1 (solución inicial para HiGHS), así que nunca empeora.
  3. Normalización:  f1 = (Z1 - Z1_ideal) / (Z1_nadir - Z1_ideal),  f2 = (Z2 - Z2_ideal) / (Z2_nadir - Z2_ideal)
  4. Para cada peso w:  min  w·f1 + (1-w)·f2
     (se resuelve como min (w/R1)·Z1 + ((1-w)/R2)·Z2; las constantes no cambian la solución)
  5. Se marcan los puntos no dominados (ningún otro punto es mejor o igual en ambos objetivos).
  6. f1 y f2 del CSV se recalculan al final con el mejor ideal conocido (mínimos entre todos los puntos)
     y el nadir de los puntos no dominados, porque con tiempo límite un punto del barrido puede
     superar a un extremo.

Limitaciones que conviene decir al presentar:
  * Con tiempo límite los puntos pueden no ser óptimos: el frente es el "mejor conocido". Por eso se
    guarda el gap de cada punto y se filtran los dominados.
  * La suma ponderada sólo encuentra puntos de la envolvente convexa del frente; puntos de
    compromiso en zonas no convexas sólo aparecerían con ε-restricción.
  * Si los extremos no son óptimos, el ideal y el nadir son aproximados (sólo afecta la escala de f1, f2).

Terminal:
    python -m menus_milp.pareto_highs --instancia nivel1 --semillas-instancia 0 --tiempo 600
    python -m menus_milp.pareto_highs --solo-grafica          # rehace la gráfica con el CSV

Salida: pareto_puntos.csv y pareto_<instancia>_inst<semilla>.png
"""
from __future__ import annotations

import argparse
import os

import pulp

from .experimento_highs import INSTANCIAS, _guardar, _num, instancia_generada, leer_corridas
from .highs import resolver_highs, version_highs
from .modelo_nuevo import construir_modelo_nuevo
from .verificar import verificar_nuevo

PESOS_DEFECTO = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]
DESEMPATE_Z2 = 1e-3   # MXN por km equivalente: sólo rompe empates al minimizar Z1
DESEMPATE_Z1 = 1e-5   # km equivalentes por MXN: sólo rompe empates al minimizar Z2


def resolver_punto(instancia, semilla_instancia, tipo, peso, coef_z1, coef_z2, tiempo_limite, semilla_solver=0,
                   hilos=None, carpeta_logs="logs_pareto", max_z1=None, max_z2=None, inicio=None,
                   gap_relativo=0.0, nombre_log=None):
    """Resuelve un punto. Regresa (fila, solución {nombre de variable: valor} o None)."""
    inst = instancia_generada(instancia, semilla_instancia)
    mod = construir_modelo_nuevo(inst, objetivo="lineal", coef_z1=coef_z1, coef_z2=coef_z2,
                                 max_z1=max_z1, max_z2=max_z2)
    os.makedirs(carpeta_logs, exist_ok=True)
    nombre = nombre_log or (tipo if tipo != "peso" else f"w{peso:g}")
    log = os.path.join(carpeta_logs, f"pareto_{instancia}_inst{semilla_instancia}_{nombre}_t{tiempo_limite:g}.log")
    r = resolver_highs(mod.prob, tiempo_limite, semilla=semilla_solver, hilos=hilos, ruta_log=log, inicio=inicio,
                       gap_relativo=gap_relativo)
    fila = dict(instancia=instancia, semilla_instancia=semilla_instancia, tipo=tipo, peso=peso,
                coef_z1=coef_z1, coef_z2=coef_z2, max_z1=max_z1, max_z2=max_z2,
                tiempo_limite=float(tiempo_limite), semilla_solver=semilla_solver,
                estado=r.estado, objetivo=r.objetivo, cota=r.cota, gap=r.gap,
                gap_absoluto=(r.objetivo - r.cota) if (r.objetivo is not None and r.cota is not None) else None,
                tiempo_s=r.tiempo_s, nodos=r.nodos, tiempo_primera_solucion_s=r.tiempo_primera_solucion_s,
                version_highs=r.version_highs)
    if r.objetivo is not None:
        sol = mod.solucion()
        rep = verificar_nuevo(inst, sol)
        o = rep.objetivos
        visitas = [(s, k) for (s, k), x in sol["gamma"].items() if x > 0.5]
        fila.update(violaciones=len(rep.violaciones), primera_violacion=(rep.violaciones or [""])[0],
                    Z1=o["Z1"], Z2=o["Z2"], costo_compra=o["costo_compra"], recetas_activas=o["recetas_activas"],
                    distancia=o["distancia"], viajes=o["viajes"], tiendas_distintas=len({s for s, _ in visitas}),
                    visitas_totales=len(visitas),
                    objetivo_recalculado=coef_z1 * o["Z1"] + coef_z2 * o["Z2"],
                    rutas=" | ".join(f"d{k}:" + "-".join(map(str, rr)) for k, rr in sorted(rep.rutas.items()) if rr))
        return fila, {v.name: (v.varValue or 0.0) for v in mod.prob.variables()}
    return fila, None


def marcar_no_dominados(filas):
    """Agrega f1, f2 normalizados y las columnas no_dominado / duplicado a los puntos con solución."""
    # Las filas de extremos finales van antes que las del paso 1 para que, si son iguales, se conserve la final
    pts = sorted([f for f in filas if _num(f.get("Z1")) is not None], key=lambda g: g["tipo"].endswith("_paso1"))
    tol = 1e-6

    def es_dominado(z1, z2):
        return any((_num(g["Z1"]) <= z1 + tol and _num(g["Z2"]) <= z2 + tol) and
                   (_num(g["Z1"]) < z1 - tol or _num(g["Z2"]) < z2 - tol) for g in pts)
    nd = [g for g in pts if not es_dominado(_num(g["Z1"]), _num(g["Z2"]))]
    if nd:
        z1i, z2i = min(_num(g["Z1"]) for g in pts), min(_num(g["Z2"]) for g in pts)
        z1n, z2n = max(_num(g["Z1"]) for g in nd), max(_num(g["Z2"]) for g in nd)
    else:
        z1i = z2n = z2i = z1n = None
    for f in filas:
        z1, z2 = _num(f.get("Z1")), _num(f.get("Z2"))
        if z1 is None:
            f["no_dominado"], f["duplicado"], f["f1"], f["f2"] = "", "", "", ""
            continue
        if z1i is not None and z1n - z1i > tol and z2n - z2i > tol:
            f["f1"] = (z1 - z1i) / (z1n - z1i)
            f["f2"] = (z2 - z2i) / (z2n - z2i)
        else:
            f["f1"] = f["f2"] = ""
        f["no_dominado"] = int(not es_dominado(z1, z2))
        iguales = [g for g in pts if abs(_num(g["Z1"]) - z1) <= tol * max(1, abs(z1)) and abs(_num(g["Z2"]) - z2) <= 1e-6]
        f["duplicado"] = int(iguales[0] is not f)
    return filas


def frente_pareto(instancia="nivel1", semilla_instancia=0, pesos=PESOS_DEFECTO, tiempo_limite=600,
                  tiempo_extremos=None, semilla_solver=0, hilos=None, salida="pareto_puntos.csv",
                  carpeta_logs="logs_pareto", grafica=True):
    if "extendido" not in INSTANCIAS[instancia]["modelos"]:
        raise ValueError(f"{instancia} no tiene modelo extendido")
    te = float(tiempo_extremos if tiempo_extremos is not None else tiempo_limite)
    tl = float(tiempo_limite)
    todas = leer_corridas(salida)
    propias = lambda: [f for f in todas if f["instancia"] == instancia
                       and int(float(f["semilla_instancia"])) == int(semilla_instancia)]

    def ya(tipo, peso, t):
        for f in propias():
            if f["tipo"] == tipo and float(f["tiempo_limite"]) == t and \
                    (tipo != "peso" or abs(float(f["peso"]) - peso) < 1e-12):
                return f
        return None

    def guardar():
        otras = [f for f in todas if not (f["instancia"] == instancia
                                          and int(float(f["semilla_instancia"])) == int(semilla_instancia))]
        _guardar(otras + marcar_no_dominados(propias()), salida)

    # 1-2. Extremos lexicográficos (paso 1: un objetivo; paso 2: el otro sin empeorar el primero)
    for obj in ("Z1", "Z2"):
        tipo = f"extremo_{obj}"
        if ya(tipo, None, te):
            print(f"ya existe: {tipo}", flush=True)
            continue
        c1, c2 = (1.0, DESEMPATE_Z2) if obj == "Z1" else (DESEMPATE_Z1, 1.0)
        print(f"{instancia} inst {semilla_instancia}: {tipo} paso 1 (límite {te:g} s)...", end=" ", flush=True)
        f1, sol1 = resolver_punto(instancia, semilla_instancia, tipo + "_paso1", "", c1, c2, te, semilla_solver,
                                  hilos, carpeta_logs)
        todas.append(f1)
        guardar()
        print(f"{f1['estado']}  Z1={f1.get('Z1')}  Z2={f1.get('Z2')}", flush=True)
        if sol1 is None:
            print(f"  {tipo}: el paso 1 no encontró solución; aumente --tiempo-extremos", flush=True)
            continue
        v = _num(f1[obj])
        cota = v + 1e-7 * max(1.0, abs(v))
        print(f"{instancia} inst {semilla_instancia}: {tipo} paso 2 (límite {te:g} s)...", end=" ", flush=True)
        if obj == "Z1":
            f2, _ = resolver_punto(instancia, semilla_instancia, tipo, "", DESEMPATE_Z1, 1.0, te, semilla_solver,
                                   hilos, carpeta_logs, max_z1=cota, inicio=sol1)
        else:
            f2, _ = resolver_punto(instancia, semilla_instancia, tipo, "", 1.0, DESEMPATE_Z2, te, semilla_solver,
                                   hilos, carpeta_logs, max_z2=cota, inicio=sol1)
        if f2.get("Z1") in (None, ""):   # el paso 2 no pudo ni conservar la solución inicial: se usa la del paso 1
            f2 = {**f1, "tipo": tipo, "nota": "paso 2 sin solución; se usa el paso 1"}
        todas.append(f2)
        guardar()
        print(f"{f2['estado']}  Z1={f2.get('Z1')}  Z2={f2.get('Z2')}", flush=True)

    a, b = ya("extremo_Z1", None, te), ya("extremo_Z2", None, te)
    if a is None or b is None or _num(a.get("Z1")) is None or _num(b.get("Z1")) is None:
        print("Algún extremo no tiene solución; no se puede normalizar. Aumente el tiempo de los extremos.")
        return propias()
    z1i, z2n = _num(a["Z1"]), _num(a["Z2"])
    z2i, z1n = _num(b["Z2"]), _num(b["Z1"])
    r1, r2 = z1n - z1i, z2n - z2i
    print(f"Ideal (Z1, Z2) = ({z1i:.2f}, {z2i:.3f});  nadir = ({z1n:.2f}, {z2n:.3f})", flush=True)
    if r1 <= 1e-6 or r2 <= 1e-6:
        print("Los extremos coinciden en algún objetivo: no hay conflicto entre Z1 y Z2 en esta instancia "
              "(el frente es un solo punto).")
        guardar()
        return propias()

    # 4. Barrido de pesos
    for w in pesos:
        if ya("peso", w, tl):
            print(f"ya existe: w={w:g}", flush=True)
            continue
        print(f"{instancia} inst {semilla_instancia}: w={w:g} (límite {tl:g} s)...", end=" ", flush=True)
        fila, _ = resolver_punto(instancia, semilla_instancia, "peso", w, w / r1, (1 - w) / r2, tl, semilla_solver,
                                 hilos, carpeta_logs)
        fila.update(Z1_ideal=z1i, Z1_nadir=z1n, Z2_ideal=z2i, Z2_nadir=z2n)
        todas.append(fila)
        guardar()
        print(f"{fila['estado']}  Z1={fila.get('Z1')}  Z2={fila.get('Z2')}  gap_abs={fila['gap_absoluto']}",
              flush=True)
    guardar()
    if grafica:
        graficar(salida, instancia, semilla_instancia)
    return propias()


def graficar(salida="pareto_puntos.csv", instancia="nivel1", semilla_instancia=0, archivo=None):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib no está instalado: pip install matplotlib (la gráfica es opcional)")
        return None
    filas = [f for f in leer_corridas(salida) if f["instancia"] == instancia
             and int(float(f["semilla_instancia"])) == int(semilla_instancia) and _num(f.get("Z1")) is not None
             and not f["tipo"].endswith("_paso1")]   # los pasos intermedios de los extremos no se grafican
    if not filas:
        print("No hay puntos con solución para graficar")
        return None
    archivo = archivo or f"pareto_{instancia}_inst{semilla_instancia}.png"
    nd = sorted([f for f in filas if str(f.get("no_dominado")) == "1" and str(f.get("duplicado")) != "1"],
                key=lambda f: _num(f["Z2"]))
    dom = [f for f in filas if str(f.get("no_dominado")) != "1"]
    fig, ax = plt.subplots(figsize=(7, 4.5))
    if dom:
        ax.scatter([_num(f["Z2"]) for f in dom], [_num(f["Z1"]) for f in dom], color="#B0B0B0", s=30,
                   label="dominado", zorder=2)
    ax.plot([_num(f["Z2"]) for f in nd], [_num(f["Z1"]) for f in nd], "-o", color="#1F3A68", ms=6,
            label="no dominado", zorder=3)
    for f in nd:   # sólo se etiquetan los no dominados (los dominados quedan en gris, sin etiqueta)
        if f["tipo"] == "peso":
            etiqueta = f"w={_num(f['peso']):g}"
        else:
            etiqueta = {"extremo_Z1": "min Z1", "extremo_Z2": "min Z2"}.get(f["tipo"], "")
        if not etiqueta:
            continue
        ax.annotate(etiqueta, (_num(f["Z2"]), _num(f["Z1"])), textcoords="offset points", xytext=(5, 4), fontsize=8,
                    color="#444444")
    ax.set_xlabel("Z2: km recorridos + F·viajes [km equivalentes]")
    ax.set_ylabel("Z1: costo de compra + β·recetas [MXN]")
    ax.set_title(f"Frente de Pareto — {INSTANCIAS[instancia]['nombre']}, instancia {semilla_instancia}")
    ax.grid(alpha=0.3)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(archivo, dpi=200)
    plt.close(fig)
    print(f"Gráfica: {archivo}")
    return archivo


def main():
    ap = argparse.ArgumentParser(description="Frente de Pareto por suma ponderada normalizada (HiGHS)")
    ap.add_argument("--instancia", default="nivel1",
                    choices=[k for k, v in INSTANCIAS.items() if "extendido" in v["modelos"]])
    ap.add_argument("--semillas-instancia", nargs="+", type=int, default=[0])
    ap.add_argument("--pesos", nargs="+", type=float, default=PESOS_DEFECTO)
    ap.add_argument("--tiempo", type=float, default=600, help="tiempo límite de cada punto del barrido")
    ap.add_argument("--tiempo-extremos", type=float, default=None, help="por defecto igual a --tiempo")
    ap.add_argument("--semilla-solver", type=int, default=0)
    ap.add_argument("--hilos", type=int, default=None)
    ap.add_argument("--salida", default="pareto_puntos.csv")
    ap.add_argument("--logs", default="logs_pareto")
    ap.add_argument("--solo-grafica", action="store_true")
    a = ap.parse_args()
    for s in a.semillas_instancia:
        if a.solo_grafica:
            graficar(a.salida, a.instancia, s)
            continue
        print(f"HiGHS {version_highs()}, PuLP {pulp.__version__}")
        frente_pareto(a.instancia, s, a.pesos, a.tiempo, a.tiempo_extremos, a.semilla_solver, a.hilos, a.salida,
                      a.logs)


if __name__ == "__main__":
    main()
