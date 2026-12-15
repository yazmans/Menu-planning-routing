"""Experimento con HiGHS: varias corridas por instancia y promedio del desempeño.

Instancias (las de la tabla "Resultados preliminares"):

    caso_real  Modelo del notebook con los datos reales (sólo modelo base)
    nivel1     |K|=7,  |I|=30   (15 proteínas, 15 complementos), base y extendido
    nivel2     |K|=7,  |I|=50   (25 proteínas, 25 complementos), base y extendido
    nivel3     |K|=14, |I|=100  (50 proteínas, 50 complementos), base y extendido

    base       = modelo anterior con compras continuas (menus_milp.modelo_anterior)
    extendido  = modelo nuevo con ruteo (menus_milp.modelo_nuevo, objetivo ponderado λ=0.5)

Antes de resolver, se revisa que cada modelo tenga exactamente el número de variables, enteras,
binarias y restricciones de la tabla; si no coincide, se detiene.

Varias corridas: HiGHS es determinista (misma semilla => misma búsqueda), así que cada corrida
usa una semilla distinta del solver (random_seed = semilla_inicial, semilla_inicial+1, ...).
Las instancias NO cambian entre corridas: lo que se mide es la variabilidad del solver.

Terminal:
    python -m menus_milp.experimento_highs --instancias caso_real nivel1 nivel2 nivel3 \
        --modelos base extendido --corridas 5

Salida:
    highs_corridas.csv   una fila por corrida (se guarda después de cada una; se puede reanudar)
    highs_resumen.csv    promedio, desviación estándar, mínimo y máximo por instancia y modelo
    logs_highs/          log de HiGHS de cada corrida
"""
from __future__ import annotations

import argparse
import csv
import os
import statistics
import time

import pulp

from .highs import resolver_highs, version_highs
from .instancias import generar_instancia
from .modelo_anterior import construir_modelo_anterior
from .modelo_nuevo import construir_modelo_nuevo
from .notebook_original import construir_modelo as construir_modelo_notebook
from .notebook_original import datos_originales
from .notebook_original import verificar as verificar_notebook
from .verificar import verificar_anterior, verificar_nuevo

INSTANCIAS = {
    "caso_real": dict(nombre="Caso real", tipo="real", tiempo_limite=900, modelos=("base",)),
    "nivel1": dict(nombre="Sintética 1", tipo="sintetica", tiempo_limite=900, modelos=("base", "extendido"),
                   params=dict(semilla=0, n_proteinas=15, n_complementos=15, recetas_extra_anterior=54,
                               recetas_comp_nuevo=28, n_tiendas=4, dias=7)),
    "nivel2": dict(nombre="Sintética 2", tipo="sintetica", tiempo_limite=900, modelos=("base", "extendido"),
                   params=dict(semilla=0, n_proteinas=25, n_complementos=25, recetas_extra_anterior=74,
                               recetas_comp_nuevo=28, n_tiendas=4, dias=7)),
    "nivel3": dict(nombre="Sintética 3", tipo="sintetica", tiempo_limite=3600, modelos=("base", "extendido"),
                   params=dict(semilla=0, n_proteinas=50, n_complementos=50, recetas_extra_anterior=200,
                               recetas_comp_nuevo=200, n_tiendas=4, dias=14)),
}

# (variables, enteras, binarias, restricciones) de la tabla; None = no se revisa
TAMANOS_ESPERADOS = {
    ("caso_real", "base"): None,
    ("nivel1", "base"): (3358, 0, 854, 3738),
    ("nivel2", "base"): (5088, 0, 1169, 5544),
    ("nivel3", "base"): (21852, 0, 5726, 24703),
    ("nivel1", "extendido"): (5221, 1302, 1043, 5770),
    ("nivel2", "extendido"): (7724, 2079, 1232, 8361),
    ("nivel3", "extendido"): (36812, 8526, 7784, 40163),
}


def tamano_pulp(prob: pulp.LpProblem) -> dict:
    vs = prob.variables()
    binarias = sum(1 for v in vs if v.cat == pulp.LpInteger and v.lowBound == 0 and v.upBound == 1)
    enteras = sum(1 for v in vs if v.cat == pulp.LpInteger) - binarias
    return dict(variables=len(vs), enteras=enteras, binarias=binarias, restricciones=len(prob.constraints))


def construir(instancia: str, modelo: str):
    """Regresa (prob, tamaño, función que verifica la solución y devuelve un dict)."""
    cfg = INSTANCIAS[instancia]
    if modelo not in cfg["modelos"]:
        raise ValueError(f"La instancia {instancia} no tiene modelo {modelo}")
    if cfg["tipo"] == "real":
        datos = datos_originales()
        prob, v = construir_modelo_notebook(datos)

        def verif():
            viol, costo = verificar_notebook(datos, v)
            return dict(violaciones=len(viol), primera_violacion=viol[0] if viol else "", costo_recalculado=costo)
        return prob, tamano_pulp(prob), verif

    inst = generar_instancia(**cfg["params"])
    if modelo == "base":
        mod = construir_modelo_anterior(inst, "continuas")

        def verif():
            rep = verificar_anterior(inst, mod.solucion(), "continuas")
            return dict(violaciones=len(rep.violaciones), primera_violacion=(rep.violaciones or [""])[0],
                        costo_recalculado=rep.objetivos["costo"])
    else:
        mod = construir_modelo_nuevo(inst)

        def verif():
            rep = verificar_nuevo(inst, mod.solucion())
            o = rep.objetivos
            return dict(violaciones=len(rep.violaciones), primera_violacion=(rep.violaciones or [""])[0],
                        costo_recalculado=0.5 * o["Z1"] + 0.5 * inst.nuevo.c_km * o["Z2"],
                        Z1=o["Z1"], Z2=o["Z2"], costo_compra=o["costo_compra"], distancia=o["distancia"],
                        viajes=o["viajes"], recetas_activas=o["recetas_activas"])
    return mod.prob, tamano_pulp(mod.prob), verif


def correr_corrida(instancia, modelo, semilla_solver, tiempo_limite=None, gap_relativo=0.0, hilos=None,
                   carpeta_logs="logs_highs", revisar_tamano=True, mostrar=False, **opciones_highs) -> dict:
    cfg = INSTANCIAS[instancia]
    tl = float(tiempo_limite if tiempo_limite is not None else cfg["tiempo_limite"])
    t0 = time.perf_counter()
    prob, tam, verif = construir(instancia, modelo)
    t_constr = time.perf_counter() - t0
    esperado = TAMANOS_ESPERADOS.get((instancia, modelo))
    obtenido = (tam["variables"], tam["enteras"], tam["binarias"], tam["restricciones"])
    if revisar_tamano and esperado is not None and obtenido != esperado:
        raise RuntimeError(f"{instancia}/{modelo}: el modelo tiene {obtenido} (var, ent, bin, restr) "
                           f"y la tabla dice {esperado}. ¿Cambió el código o los parámetros?")
    os.makedirs(carpeta_logs, exist_ok=True)
    ruta_log = os.path.join(carpeta_logs, f"{instancia}_{modelo}_seed{semilla_solver}_t{tl:g}.log")
    r = resolver_highs(prob, tl, semilla=semilla_solver, gap_relativo=gap_relativo, hilos=hilos,
                       ruta_log=ruta_log, mostrar=mostrar, **opciones_highs)
    fila = dict(instancia=instancia, nombre=cfg["nombre"], modelo=modelo, semilla_solver=semilla_solver,
                tiempo_limite=tl, gap_relativo=gap_relativo, hilos=hilos if hilos is not None else "auto",
                **{f"n_{k}": v for k, v in tam.items()}, tiempo_construccion_s=round(t_constr, 3))
    fila.update({k: v for k, v in r.como_dict().items() if k != "semilla_solver"})
    if r.objetivo is not None:
        fila.update(verif())
    return fila


def _guardar(filas, ruta):
    columnas = []
    for f in filas:
        columnas += [c for c in f if c not in columnas]
    tmp = ruta + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columnas)
        w.writeheader()
        w.writerows(filas)
    os.replace(tmp, ruta)


def _num(x):
    if x is None or x == "":
        return None
    return float(x)


def resumir(filas) -> list[dict]:
    """Agrega las corridas por (instancia, modelo, tiempo_limite, gap_relativo)."""
    grupos = {}
    for f in filas:
        llave = (f["instancia"], f["modelo"], float(f["tiempo_limite"]), float(f["gap_relativo"]))
        grupos.setdefault(llave, []).append(f)

    def est(vals, pref):
        vals = [v for v in vals if v is not None]
        return {f"{pref}_prom": statistics.mean(vals) if vals else None,
                f"{pref}_desv": statistics.stdev(vals) if len(vals) >= 2 else None,
                f"{pref}_min": min(vals) if vals else None,
                f"{pref}_max": max(vals) if vals else None}

    out = []
    for (inst, mod, tl, gr), fs in grupos.items():
        objs = [_num(f["objetivo"]) for f in fs]
        cotas = [_num(f["cota"]) for f in fs]
        con_sol = [o for o in objs if o is not None]
        cotas_v = [c for c in cotas if c is not None]
        mejor_obj = min(con_sol) if con_sol else None
        mejor_cota = max(cotas_v) if cotas_v else None
        fila = dict(instancia=inst, nombre=fs[0]["nombre"], modelo=mod, tiempo_limite=tl, gap_relativo=gr,
                    n_variables=fs[0]["n_variables"], n_enteras=fs[0]["n_enteras"], n_binarias=fs[0]["n_binarias"],
                    n_restricciones=fs[0]["n_restricciones"], corridas=len(fs), con_solucion=len(con_sol),
                    optimas=sum(1 for f in fs if f["estado"] == "optimo"),
                    sin_solucion=sum(1 for f in fs if f["estado"] == "limite_tiempo_sin_solucion"))
        fila.update(est(objs, "objetivo"))
        fila.update(est(cotas, "cota"))
        fila.update(est([_num(f["gap"]) for f in fs], "gap"))
        # Gap combinando la mejor solución y la mejor cota de todas las corridas (ambas son válidas)
        fila["gap_mejor_conocido"] = (abs(mejor_obj - mejor_cota) / max(abs(mejor_obj), 1e-9)
                                      if mejor_obj is not None and mejor_cota is not None else None)
        fila.update(est([_num(f["tiempo_s"]) for f in fs], "tiempo_s"))
        fila.update(est([_num(f["nodos"]) for f in fs], "nodos"))
        fila["violaciones_total"] = sum(int(float(f.get("violaciones") or 0)) for f in fs)
        fila["version_highs"] = fs[0]["version_highs"]
        out.append(fila)
    return out


def correr_experimento(instancias=("caso_real", "nivel1", "nivel2", "nivel3"), modelos=("base", "extendido"),
                       corridas=5, semilla_inicial=0, tiempo_limite=None, gap_relativo=0.0, hilos=None,
                       salida_corridas="highs_corridas.csv", salida_resumen="highs_resumen.csv",
                       carpeta_logs="logs_highs", reanudar=True, **opciones_highs):
    filas, hechas = [], set()
    if reanudar and os.path.exists(salida_corridas):
        with open(salida_corridas, newline="", encoding="utf-8") as fh:
            filas = list(csv.DictReader(fh))
        hechas = {(f["instancia"], f["modelo"], int(f["semilla_solver"]), float(f["tiempo_limite"]),
                   float(f["gap_relativo"])) for f in filas}
    tareas = [(i, m, semilla_inicial + r) for i in instancias for m in modelos if m in INSTANCIAS[i]["modelos"]
              for r in range(corridas)]
    for n, (i, m, s) in enumerate(tareas, start=1):
        tl = float(tiempo_limite if tiempo_limite is not None else INSTANCIAS[i]["tiempo_limite"])
        if (i, m, s, tl, float(gap_relativo)) in hechas:
            print(f"[{n}/{len(tareas)}] ya existe: {i} {m} semilla {s}", flush=True)
            continue
        print(f"[{n}/{len(tareas)}] {i} {m} semilla {s} (límite {tl:g} s)...", end=" ", flush=True)
        fila = correr_corrida(i, m, s, tl, gap_relativo, hilos, carpeta_logs, **opciones_highs)
        filas.append(fila)
        _guardar(filas, salida_corridas)
        _guardar(resumir(filas), salida_resumen)
        g = fila["gap"]
        print(f"{fila['estado']}  obj={fila['objetivo']}  cota={fila['cota']}  "
              f"gap={'—' if g is None else f'{100 * g:.2f}%'}  t={fila['tiempo_s']}s  "
              f"viol={fila.get('violaciones', '—')}", flush=True)
    return filas


def main():
    ap = argparse.ArgumentParser(description="Experimento con HiGHS (varias corridas por instancia)")
    ap.add_argument("--instancias", nargs="+", default=list(INSTANCIAS), choices=list(INSTANCIAS))
    ap.add_argument("--modelos", nargs="+", default=["base", "extendido"], choices=["base", "extendido"])
    ap.add_argument("--corridas", type=int, default=5)
    ap.add_argument("--semilla-inicial", type=int, default=0)
    ap.add_argument("--tiempo", type=float, default=None,
                    help="tiempo límite en s para todas; por defecto el de la tabla (900 o 3600)")
    ap.add_argument("--gap-relativo", type=float, default=0.0,
                    help="mip_rel_gap de HiGHS (0 = demostrar óptimo exacto; el valor por defecto de HiGHS es 1e-4)")
    ap.add_argument("--hilos", type=int, default=None)
    ap.add_argument("--salida", default="highs_corridas.csv")
    ap.add_argument("--resumen", default="highs_resumen.csv")
    ap.add_argument("--logs", default="logs_highs")
    ap.add_argument("--no-reanudar", action="store_true")
    a = ap.parse_args()
    print(f"HiGHS {version_highs()}, PuLP {pulp.__version__}")
    correr_experimento(a.instancias, a.modelos, a.corridas, a.semilla_inicial, a.tiempo, a.gap_relativo,
                       a.hilos, a.salida, a.resumen, a.logs, reanudar=not a.no_reanudar)


if __name__ == "__main__":
    main()
