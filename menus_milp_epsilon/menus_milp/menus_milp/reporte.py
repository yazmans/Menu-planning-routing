"""Tablas para la presentación a partir de los CSV de los experimentos con HiGHS.

    python -m menus_milp.reporte

Lee (los que existan en la carpeta actual):
    highs_instancias_resumen.csv   tabla principal (varias instancias por nivel)
    intermedias_resumen.csv        instancias intermedias
    sensibilidad_resumen.csv       sensibilidad del modelo extendido
    pareto_puntos.csv              frente de Pareto (además rehace las gráficas)

Escribe tablas_presentacion.tex (tablas booktabs) y tablas_presentacion.md.
"""
from __future__ import annotations

import os

from .experimento_highs import INSTANCIAS, _num, leer_corridas

ORDEN = ["caso_real", "nivel1", "nivel2", "nivel3", "inter_14d_50i", "inter_7d_100i"]


def _f(x, dec=2, pct=False, miles=True):
    x = _num(x)
    if x is None:
        return "–"
    if pct:
        x *= 100
    return f"{x:,.{dec}f}" if miles else f"{x:.{dec}f}"


def _pm(prom, desv, dec=2, pct=False):
    if _num(prom) is None:
        return "–"
    s = _f(prom, dec, pct)
    if _num(desv) is not None:
        s += " ± " + _f(desv, dec, pct)
    return s


def _esc(c):
    s = str(c).replace("\\$", "$")
    return s.replace("%", "\\%").replace("$", "\\$").replace("±", "$\\pm$").replace("_", "\\_")


def _tex(titulo, encabezados, filas, alineacion, nota=""):
    lineas = [f"% {titulo}", "\\begin{tabular}{" + alineacion + "}", "\\toprule",
              " & ".join(_esc(e) for e in encabezados) + " \\\\", "\\midrule"]
    for f in filas:
        lineas.append(" & ".join(_esc(c) for c in f) + " \\\\")
    lineas += ["\\bottomrule", "\\end{tabular}"]
    if nota:
        lineas.append("% " + nota)
    return "\n".join(lineas) + "\n"


def _md(titulo, encabezados, filas, nota=""):
    s = f"### {titulo}\n\n| " + " | ".join(encabezados) + " |\n|" + "---|" * len(encabezados) + "\n"
    for f in filas:
        s += "| " + " | ".join(str(c) for c in f) + " |\n"
    if nota:
        s += f"\n{nota}\n"
    return s + "\n"


def tabla_principal(ruta, titulo):
    filas_csv = leer_corridas(ruta)
    if not filas_csv:
        return None
    filas_csv.sort(key=lambda f: (ORDEN.index(f["instancia"]) if f["instancia"] in ORDEN else 99,
                                  f["modelo"] != "base"))
    enc = ["Instancia", "Días", "Ingred.", "Modelo", "Variables", "Enteras", "Binarias", "Restr.", "Límite (s)",
           "Con sol.", "Óptimas", "GAP (%)", "Tiempo (s)", "1.ª sol. (s)"]
    filas = []
    for f in filas_csv:
        n = int(float(f["corridas"]))
        filas.append([
            INSTANCIAS.get(f["instancia"], {}).get("nombre", f["instancia"]), f.get("dias", ""),
            f.get("n_ingredientes", ""), "Base" if f["modelo"] == "base" else "Extendido",
            _f(f.get("n_variables_prom"), 0), _f(f.get("n_enteras_prom"), 0), _f(f.get("n_binarias_prom"), 0),
            _f(f.get("n_restricciones_prom"), 0), _f(f["tiempo_limite"], 0),
            f"{f['con_solucion']}/{n}", f"{f['optimas']}/{n}",
            _pm(f.get("gap_prom"), f.get("gap_desv"), 2, pct=True),
            _pm(f.get("tiempo_s_prom"), f.get("tiempo_s_desv"), 1),
            _pm(f.get("t_primera_sol_prom"), f.get("t_primera_sol_desv"), 1),
        ])
    nota = ("Promedio ± desviación estándar entre instancias (semillas del generador). El GAP promedia sólo las "
            "corridas con solución; 'Con sol.' indica cuántas la encontraron. Variables, enteras, binarias y "
            "restricciones son promedios entre instancias.")
    return titulo, enc, filas, "lrrlrrrrrrrrrr", nota


def tabla_sensibilidad(ruta):
    filas_csv = leer_corridas(ruta)
    if not filas_csv:
        return None
    def orden(f):
        e = f["escenario"]
        return (0, 0) if e == "original" else (1 if e.startswith("F") else 2 if e.startswith("kappa") else 3,
                                                 _num(e.split("=")[-1]) or 0)
    filas_csv.sort(key=orden)
    enc = ["Escenario", "Con sol.", "GAP (%)", "Compra (\\$)", "Logístico (\\$)", "km", "Viajes", "Tiendas",
           "Recetas"]
    filas = []
    for f in filas_csv:
        filas.append([f["escenario"], f"{f['con_solucion']}/{f['corridas']}",
                      _pm(f.get("gap_prom"), f.get("gap_desv"), 2, pct=True),
                      _pm(f.get("costo_compra_prom"), f.get("costo_compra_desv"), 0),
                      _pm(f.get("costo_logistico_prom"), f.get("costo_logistico_desv"), 0),
                      _pm(f.get("distancia_prom"), f.get("distancia_desv"), 1),
                      _pm(f.get("viajes_prom"), f.get("viajes_desv"), 1),
                      _pm(f.get("tiendas_distintas_prom"), f.get("tiendas_distintas_desv"), 1),
                      _pm(f.get("recetas_activas_prom"), f.get("recetas_activas_desv"), 1)])
    nota = "Promedio ± desviación estándar entre instancias. Un parámetro a la vez; los demás en su valor original."
    return "Sensibilidad del modelo extendido", enc, filas, "lrrrrrrrr", nota


def tabla_pareto(ruta):
    filas_csv = [f for f in leer_corridas(ruta) if f.get("Z1") not in (None, "")]
    if not filas_csv:
        return None
    out = []
    for (inst, sem) in sorted({(f["instancia"], f["semilla_instancia"]) for f in filas_csv}):
        fs = [f for f in filas_csv if f["instancia"] == inst and f["semilla_instancia"] == sem
              and str(f.get("no_dominado")) == "1" and str(f.get("duplicado")) != "1"]
        fs.sort(key=lambda f: _num(f["Z2"]))
        enc = ["Punto", "Z1 (\\$)", "Z2 (km eq.)", "Compra (\\$)", "km", "Viajes", "Tiendas", "f1", "f2", "GAP (%)"]
        filas = []
        for f in fs:
            punto = {"extremo_Z1": "mín Z1", "extremo_Z2": "mín Z2"}.get(f["tipo"], "")
            if f["tipo"] == "peso":
                punto = f"w = {_num(f['peso']):g}"
            elif not punto:
                punto = f["tipo"]
            filas.append([punto, _f(f["Z1"], 2), _f(f["Z2"], 2), _f(f["costo_compra"], 2), _f(f["distancia"], 1),
                          _f(f["viajes"], 0), _f(f["tiendas_distintas"], 0), _f(f.get("f1"), 3, miles=False),
                          _f(f.get("f2"), 3, miles=False), _f(f.get("gap"), 2, pct=True)])
        nota = ("Sólo puntos no dominados. Con tiempo límite es el frente mejor conocido; f1 y f2 normalizados con "
                "el mejor ideal y el nadir de los puntos no dominados.")
        out.append((f"Frente de Pareto — {INSTANCIAS.get(inst, {}).get('nombre', inst)}, instancia {sem}", enc,
                    filas, "lrrrrrrrrr", nota))
        try:
            from .pareto_highs import graficar
            graficar(ruta, inst, int(float(sem)))
        except Exception as e:  # la gráfica es opcional
            print(f"No se pudo graficar: {e}")
    return out


def main():
    tablas = []
    for ruta, titulo in (("highs_instancias_resumen.csv", "Resultados con HiGHS (varias instancias por nivel)"),
                         ("intermedias_resumen.csv", "Instancias intermedias")):
        t = tabla_principal(ruta, titulo) if os.path.exists(ruta) else None
        if t:
            tablas.append(t)
    if os.path.exists("sensibilidad_resumen.csv"):
        t = tabla_sensibilidad("sensibilidad_resumen.csv")
        if t:
            tablas.append(t)
    if os.path.exists("pareto_puntos.csv"):
        tablas += tabla_pareto("pareto_puntos.csv") or []
    if not tablas:
        print("No encontré CSV de resultados en esta carpeta.")
        return
    with open("tablas_presentacion.tex", "w", encoding="utf-8") as fh:
        fh.write("% Requiere \\usepackage{booktabs}\n\n")
        for (titulo, enc, filas, al, nota) in tablas:
            fh.write(_tex(titulo, enc, filas, al, nota) + "\n")
    with open("tablas_presentacion.md", "w", encoding="utf-8") as fh:
        for (titulo, enc, filas, al, nota) in tablas:
            fh.write(_md(titulo, [e.replace("\\$", "$") for e in enc], filas, nota))
    print(f"Escribí {len(tablas)} tablas en tablas_presentacion.tex y tablas_presentacion.md")


if __name__ == "__main__":
    main()
