"""Experimento con HiGHS: varias instancias por nivel (semilla del generador) y promedio del desempeño.

Instancias (las de la tabla "Resultados preliminares"):

    caso_real  Modelo del notebook con los datos reales (sólo modelo base; hay una sola instancia)
    nivel1     |K|=7,  |I|=30   (15 proteínas, 15 complementos), base y extendido
    nivel2     |K|=7,  |I|=50   (25 proteínas, 25 complementos), base y extendido
    nivel3     |K|=14, |I|=100  (50 proteínas, 50 complementos), base y extendido

    Instancias intermedias (cambian una sola dimensión respecto a nivel2/nivel3):
    inter_14d_50i  |K|=14, |I|=50   = nivel 2 con 14 días
    inter_7d_100i  |K|=7,  |I|=100  = nivel 3 con 7 días

    base       = modelo anterior con compras continuas (menus_milp.modelo_anterior)
    extendido  = modelo nuevo con ruteo (menus_milp.modelo_nuevo, objetivo ponderado λ=0.5)

Varias instancias por nivel: --semillas-instancia 0 1 2 genera tres instancias distintas de cada
nivel (mismos tamaños de conjuntos, datos aleatorios distintos). Esto mide cómo varía el desempeño
entre instancias del mismo tamaño. La semilla 0 es la instancia de la tabla original: para ella se
revisa que el modelo tenga exactamente las variables, enteras, binarias y restricciones de la tabla.
Con otras semillas el número exacto puede variar un poco (el generador sortea, por ejemplo, cuántas
recetas tiene cada proteína), y se reporta en el CSV.

Opcionalmente --corridas N repite cada instancia con N semillas del solver (random_seed). Por
defecto es 1: cada instancia se resuelve una vez con random_seed = 0.

Terminal:
    python -m menus_milp.experimento_highs --semillas-instancia 0 1 2
    python -m menus_milp.experimento_highs --instancias nivel1 nivel2 --semillas-instancia 0 1 2 3 4

Reusar corridas previas: --importar highs_corridas.csv copia del experimento anterior (varias
semillas del solver sobre la instancia 0) sólo las corridas con semilla del solver 0. Son
exactamente la instancia 0 resuelta con el mismo protocolo, así que no hace falta repetirlas.

Salida (nombres distintos al experimento anterior para no mezclar corridas):
    highs_instancias_corridas.csv   una fila por corrida (se guarda después de cada una; se puede reanudar)
    highs_instancias_resumen.csv    promedio, desviación, mínimo y máximo por nivel y modelo
    logs_highs_instancias/          log de HiGHS de cada corrida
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
    # Intermedias entre nivel 2 y nivel 3: cambian UNA dimensión a la vez para aislar su efecto.
    "inter_14d_50i": dict(nombre="Nivel 2 con 14 días", tipo="sintetica", tiempo_limite=3600,
                          modelos=("base", "extendido"),
                          params=dict(semilla=0, n_proteinas=25, n_complementos=25, recetas_extra_anterior=74,
                                      recetas_comp_nuevo=28, n_tiendas=4, dias=14)),
    "inter_7d_100i": dict(nombre="Nivel 3 con 7 días", tipo="sintetica", tiempo_limite=3600,
                          modelos=("base", "extendido"),
                          params=dict(semilla=0, n_proteinas=50, n_complementos=50, recetas_extra_anterior=200,
                                      recetas_comp_nuevo=200, n_tiendas=4, dias=7)),
}

INSTANCIAS_TABLA = ("caso_real", "nivel1", "nivel2", "nivel3")

# (variables, enteras, binarias, restricciones) de la tabla original (semilla de instancia 0)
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


def instancia_generada(instancia: str, semilla_instancia: int = 0):
    """Genera la instancia sintética `instancia` con la semilla del generador indicada."""
    cfg = INSTANCIAS[instancia]
    if cfg["tipo"] != "sintetica":
        raise ValueError(f"{instancia} no es sintética")
    return generar_instancia(**{**cfg["params"], "semilla": int(semilla_instancia)})


def verificador_extendido(inst, mod, lam=0.5):
    """Función que verifica la solución del modelo extendido y devuelve objetivos y datos de ruteo."""
    def verif():
        sol = mod.solucion()
        rep = verificar_nuevo(inst, sol)
        o = rep.objetivos
        visitas = [(s, k) for (s, k), x in sol["gamma"].items() if x > 0.5]
        return dict(violaciones=len(rep.violaciones), primera_violacion=(rep.violaciones or [""])[0],
                    costo_recalculado=lam * o["Z1"] + (1 - lam) * inst.nuevo.c_km * o["Z2"],
                    Z1=o["Z1"], Z2=o["Z2"], costo_compra=o["costo_compra"], distancia=o["distancia"],
                    viajes=o["viajes"], recetas_activas=o["recetas_activas"],
                    costo_logistico=inst.nuevo.c_km * o["Z2"],
                    tiendas_distintas=len({s for s, _ in visitas}), visitas_totales=len(visitas),
                    dias_con_viaje=" ".join(str(k) for k in sorted(rep.rutas) if rep.rutas[k]),
                    rutas=" | ".join(f"d{k}:" + "-".join(map(str, r)) for k, r in sorted(rep.rutas.items()) if r))
    return verif


def construir(instancia: str, modelo: str, cambios_instancia: dict | None = None,
              opciones_modelo: dict | None = None, semilla_instancia: int = 0):
    """Regresa (prob, tamaño, función que verifica la solución y devuelve un dict).

    cambios_instancia: valores que reemplazan datos del modelo extendido después de generar la
    instancia, p. ej. {"c_km": 32, "F": 50, "kappa": 400, "beta": 30} (atributos de inst.nuevo).
    opciones_modelo: argumentos extra de construir_modelo_nuevo, p. ej. {"lam": 0.3}.
    semilla_instancia: semilla del generador (sólo instancias sintéticas).
    """
    cambios_instancia = cambios_instancia or {}
    opciones_modelo = opciones_modelo or {}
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

    inst = instancia_generada(instancia, semilla_instancia)
    if cambios_instancia and modelo == "base":
        raise ValueError("cambios_instancia sólo aplica al modelo extendido")
    for k, val in cambios_instancia.items():
        if not hasattr(inst.nuevo, k):
            raise ValueError(f"La instancia no tiene el parámetro {k}")
        setattr(inst.nuevo, k, val)
    if modelo == "base":
        mod = construir_modelo_anterior(inst, "continuas")

        def verif():
            rep = verificar_anterior(inst, mod.solucion(), "continuas")
            return dict(violaciones=len(rep.violaciones), primera_violacion=(rep.violaciones or [""])[0],
                        costo_recalculado=rep.objetivos["costo"])
        return mod.prob, tamano_pulp(mod.prob), verif
    mod = construir_modelo_nuevo(inst, **opciones_modelo)
    return mod.prob, tamano_pulp(mod.prob), verificador_extendido(inst, mod, opciones_modelo.get("lam", 0.5))


def correr_corrida(instancia, modelo, semilla_solver=0, tiempo_limite=None, gap_relativo=0.0, hilos=None,
                   carpeta_logs="logs_highs", revisar_tamano=True, mostrar=False, escenario="",
                   cambios_instancia=None, opciones_modelo=None, semilla_instancia=0, **opciones_highs) -> dict:
    cfg = INSTANCIAS[instancia]
    if cfg["tipo"] == "real":
        semilla_instancia = 0
    tl = float(tiempo_limite if tiempo_limite is not None else cfg["tiempo_limite"])
    t0 = time.perf_counter()
    prob, tam, verif = construir(instancia, modelo, cambios_instancia, opciones_modelo, semilla_instancia)
    t_constr = time.perf_counter() - t0
    esperado = TAMANOS_ESPERADOS.get((instancia, modelo))
    obtenido = (tam["variables"], tam["enteras"], tam["binarias"], tam["restricciones"])
    if revisar_tamano and semilla_instancia == 0 and esperado is not None and obtenido != esperado:
        raise RuntimeError(f"{instancia}/{modelo}: el modelo tiene {obtenido} (var, ent, bin, restr) "
                           f"y la tabla dice {esperado}. ¿Cambió el código o los parámetros?")
    os.makedirs(carpeta_logs, exist_ok=True)
    ruta_log = os.path.join(carpeta_logs, f"{instancia}_{modelo}{'_' + escenario if escenario else ''}"
                                          f"_inst{semilla_instancia}_seed{semilla_solver}_t{tl:g}.log")
    r = resolver_highs(prob, tl, semilla=semilla_solver, gap_relativo=gap_relativo, hilos=hilos,
                       ruta_log=ruta_log, mostrar=mostrar, **opciones_highs)
    fila = dict(instancia=instancia, nombre=cfg["nombre"], modelo=modelo, escenario=escenario,
                **{f"cambio_{k}": v for k, v in (cambios_instancia or {}).items()},
                **{f"opcion_{k}": v for k, v in (opciones_modelo or {}).items()},
                semilla_instancia=semilla_instancia, semilla_solver=semilla_solver,
                dias=cfg.get("params", {}).get("dias", 7),
                n_ingredientes=(cfg["params"]["n_proteinas"] + cfg["params"]["n_complementos"]
                                if cfg["tipo"] == "sintetica" else 16),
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


def _sem_inst(f):
    v = f.get("semilla_instancia")
    return 0 if v in (None, "") else int(float(v))


def resumir(filas) -> list[dict]:
    """Agrega por (instancia, modelo, escenario, tiempo_limite, gap_relativo), juntando todas las
    semillas de instancia y del solver.

    gap_mejor_conocido_prom: para cada instancia (semilla del generador) se combina su mejor
    solución con su mejor cota entre todas sus corridas, y luego se promedia entre instancias.
    """
    grupos = {}
    for f in filas:
        llave = (f["instancia"], f["modelo"], f.get("escenario", "") or "", float(f["tiempo_limite"]),
                 float(f["gap_relativo"]))
        grupos.setdefault(llave, []).append(f)

    def est(vals, pref):
        vals = [v for v in vals if v is not None]
        return {f"{pref}_prom": statistics.mean(vals) if vals else None,
                f"{pref}_desv": statistics.stdev(vals) if len(vals) >= 2 else None,
                f"{pref}_min": min(vals) if vals else None,
                f"{pref}_max": max(vals) if vals else None}

    out = []
    for (inst, mod, esc, tl, gr), fs in grupos.items():
        objs = [_num(f["objetivo"]) for f in fs]
        sems = sorted({_sem_inst(f) for f in fs})
        gaps_mejor = []
        for s in sems:
            fs_s = [f for f in fs if _sem_inst(f) == s]
            o = [_num(f["objetivo"]) for f in fs_s if _num(f["objetivo"]) is not None]
            c = [_num(f["cota"]) for f in fs_s if _num(f["cota"]) is not None]
            if o and c:
                gaps_mejor.append(abs(min(o) - max(c)) / max(abs(min(o)), 1e-9))
        fila = dict(instancia=inst, nombre=fs[0]["nombre"], modelo=mod, escenario=esc,
                    **{k: v for k, v in fs[0].items() if k.startswith(("cambio_", "opcion_"))},
                    dias=fs[0].get("dias", ""), n_ingredientes=fs[0].get("n_ingredientes", ""),
                    tiempo_limite=tl, gap_relativo=gr,
                    instancias=len(sems), semillas_instancia=" ".join(map(str, sems)), corridas=len(fs),
                    con_solucion=sum(1 for o in objs if o is not None),
                    optimas=sum(1 for f in fs if f["estado"] == "optimo"),
                    sin_solucion=sum(1 for f in fs if f["estado"] == "limite_tiempo_sin_solucion"))
        for col in ("n_variables", "n_enteras", "n_binarias", "n_restricciones"):
            fila.update(est([_num(f[col]) for f in fs], col))
        fila.update(est(objs, "objetivo"))
        fila.update(est([_num(f["cota"]) for f in fs], "cota"))
        fila.update(est([_num(f["gap"]) for f in fs], "gap"))
        fila["gap_mejor_conocido_prom"] = statistics.mean(gaps_mejor) if gaps_mejor else None
        fila.update(est([_num(f["tiempo_s"]) for f in fs], "tiempo_s"))
        fila.update(est([_num(f["nodos"]) for f in fs], "nodos"))
        fila.update(est([_num(f.get("tiempo_primera_solucion_s")) for f in fs], "t_primera_sol"))
        for col in ("Z1", "Z2", "costo_compra", "costo_logistico", "distancia", "viajes", "tiendas_distintas",
                    "visitas_totales", "recetas_activas"):
            if any(f.get(col) not in (None, "") for f in fs):
                fila.update(est([_num(f.get(col)) for f in fs], col))
        fila["violaciones_total"] = sum(int(float(f.get("violaciones") or 0)) for f in fs)
        fila["version_highs"] = fs[0]["version_highs"]
        out.append(fila)
    return out


def _llave(f):
    return (f["instancia"], f["modelo"], f.get("escenario", "") or "", _sem_inst(f), int(float(f["semilla_solver"])),
            float(f["tiempo_limite"]), float(f["gap_relativo"]))


def leer_corridas(ruta):
    if not os.path.exists(ruta):
        return []
    with open(ruta, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def importar_corridas_previas(ruta, filas, instancias, modelos, gap_relativo=0.0, tiempo_limite=None):
    """Agrega a `filas` las corridas del archivo `ruta` con semilla del solver 0 (instancia 0)
    que coincidan en instancia, modelo, tiempo límite y gap relativo. No duplica corridas."""
    hechas = {_llave(f) for f in filas}
    nuevas = 0
    for f in leer_corridas(ruta):
        if int(float(f["semilla_solver"])) != 0 or (f.get("escenario") or ""):
            continue
        i, m = f["instancia"], f["modelo"]
        if i not in instancias or m not in modelos or i not in INSTANCIAS:
            continue
        tl = float(tiempo_limite if tiempo_limite is not None else INSTANCIAS[i]["tiempo_limite"])
        if float(f["tiempo_limite"]) != tl or float(f["gap_relativo"]) != float(gap_relativo):
            continue
        f = dict(f)
        f["semilla_instancia"] = 0
        cfg = INSTANCIAS[i]
        f.setdefault("dias", cfg.get("params", {}).get("dias", 7))
        f.setdefault("n_ingredientes", cfg["params"]["n_proteinas"] + cfg["params"]["n_complementos"]
                     if cfg["tipo"] == "sintetica" else 16)
        f["importada_de"] = os.path.basename(ruta)
        if _llave(f) in hechas:
            continue
        filas.append(f)
        hechas.add(_llave(f))
        nuevas += 1
    print(f"Importadas {nuevas} corridas de {ruta}", flush=True)
    return filas


def correr_experimento(instancias=INSTANCIAS_TABLA, modelos=("base", "extendido"), semillas_instancia=(0, 1, 2),
                       corridas=1, semilla_inicial=0, tiempo_limite=None, gap_relativo=0.0, hilos=None,
                       salida_corridas="highs_instancias_corridas.csv",
                       salida_resumen="highs_instancias_resumen.csv",
                       carpeta_logs="logs_highs_instancias", reanudar=True, importar=None, **opciones_highs):
    filas = leer_corridas(salida_corridas) if reanudar else []
    if importar:
        filas = importar_corridas_previas(importar, filas, instancias, modelos, gap_relativo, tiempo_limite)
        _guardar(filas, salida_corridas)
        _guardar(resumir(filas), salida_resumen)
    hechas = {_llave(f) for f in filas}
    tareas = []
    for i in instancias:
        sems = [0] if INSTANCIAS[i]["tipo"] == "real" else list(semillas_instancia)
        for m in modelos:
            if m not in INSTANCIAS[i]["modelos"]:
                continue
            for si in sems:
                for r in range(corridas):
                    tareas.append((i, m, si, semilla_inicial + r))
    tl_de = lambda i: float(tiempo_limite if tiempo_limite is not None else INSTANCIAS[i]["tiempo_limite"])
    pend = [t for t in tareas if (t[0], t[1], "", t[2], t[3], tl_de(t[0]), float(gap_relativo)) not in hechas]
    horas = sum(tl_de(t[0]) for t in pend) / 3600
    print(f"{len(tareas)} corridas en total, {len(pend)} pendientes (~{horas:.1f} h si todas llegan al límite)",
          flush=True)
    for n, (i, m, si, s) in enumerate(tareas, start=1):
        tl = tl_de(i)
        if (i, m, "", si, s, tl, float(gap_relativo)) in hechas:
            print(f"[{n}/{len(tareas)}] ya existe: {i} {m} instancia {si} semilla {s}", flush=True)
            continue
        print(f"[{n}/{len(tareas)}] {i} {m} instancia {si} semilla solver {s} (límite {tl:g} s)...",
              end=" ", flush=True)
        fila = correr_corrida(i, m, s, tl, gap_relativo, hilos, carpeta_logs, semilla_instancia=si, **opciones_highs)
        filas.append(fila)
        _guardar(filas, salida_corridas)
        _guardar(resumir(filas), salida_resumen)
        g = fila["gap"]
        print(f"{fila['estado']}  obj={fila['objetivo']}  cota={fila['cota']}  "
              f"gap={'—' if g is None else f'{100 * g:.2f}%'}  t={fila['tiempo_s']}s  "
              f"viol={fila.get('violaciones', '—')}", flush=True)
    return filas


def main():
    ap = argparse.ArgumentParser(description="Experimento con HiGHS (varias instancias por nivel)")
    ap.add_argument("--instancias", nargs="+", default=list(INSTANCIAS_TABLA), choices=list(INSTANCIAS))
    ap.add_argument("--modelos", nargs="+", default=["base", "extendido"], choices=["base", "extendido"])
    ap.add_argument("--semillas-instancia", nargs="+", type=int, default=[0, 1, 2],
                    help="semillas del generador de instancias (0 = instancia de la tabla original)")
    ap.add_argument("--corridas", type=int, default=1, help="corridas por instancia (semillas del solver)")
    ap.add_argument("--semilla-inicial", type=int, default=0, help="primera semilla del solver")
    ap.add_argument("--tiempo", type=float, default=None,
                    help="tiempo límite en s para todas; por defecto el de la tabla (900 o 3600)")
    ap.add_argument("--gap-relativo", type=float, default=0.0,
                    help="mip_rel_gap de HiGHS (0 = demostrar óptimo exacto; el valor por defecto de HiGHS es 1e-4)")
    ap.add_argument("--hilos", type=int, default=None)
    ap.add_argument("--salida", default="highs_instancias_corridas.csv")
    ap.add_argument("--resumen", default="highs_instancias_resumen.csv")
    ap.add_argument("--logs", default="logs_highs_instancias")
    ap.add_argument("--importar", default=None,
                    help="CSV de corridas anteriores; se reutilizan las de semilla del solver 0 (instancia 0)")
    ap.add_argument("--no-reanudar", action="store_true")
    a = ap.parse_args()
    print(f"HiGHS {version_highs()}, PuLP {pulp.__version__}")
    correr_experimento(a.instancias, a.modelos, a.semillas_instancia, a.corridas, a.semilla_inicial, a.tiempo,
                       a.gap_relativo, a.hilos, a.salida, a.resumen, a.logs, reanudar=not a.no_reanudar,
                       importar=a.importar)


if __name__ == "__main__":
    main()
