"""Pruebas del módulo HiGHS. Correr con:  python -m pytest -q tests/test_highs.py"""
import csv

import pulp
import pytest

from menus_milp.experimento_highs import (INSTANCIAS, TAMANOS_ESPERADOS, construir, correr_experimento,
                                          tamano_pulp)
from menus_milp.highs import resolver_highs
from menus_milp.instancias import generar_instancia
from menus_milp.modelo_nuevo import construir_modelo_nuevo
from menus_milp.notebook_original import construir_modelo, datos_originales, verificar
from menus_milp.verificar import verificar_nuevo


def test_infactible():
    p = pulp.LpProblem("x", pulp.LpMinimize)
    x = pulp.LpVariable("x", 0, 1, cat="Integer")
    p += x
    p += x >= 2
    assert resolver_highs(p, 5).estado == "infactible"


def test_caso_real_reproduce_notebook():
    d = datos_originales()
    m, v = construir_modelo(d)
    r = resolver_highs(m, 60)
    assert r.estado == "optimo"
    assert r.objetivo == pytest.approx(19360.14, abs=0.01)
    viol, costo = verificar(d, v)
    assert viol == [] and costo == pytest.approx(r.objetivo, rel=1e-9)


def test_solucion_por_tiempo_verificada():
    inst = generar_instancia(0)
    m = construir_modelo_nuevo(inst)
    r = resolver_highs(m.prob, 15, semilla=1)
    assert r.estado in ("optimo", "limite_tiempo_factible")
    rep = verificar_nuevo(inst, m.solucion())
    assert rep.ok, rep.resumen()
    o = rep.objetivos
    assert 0.5 * o["Z1"] + 0.5 * inst.nuevo.c_km * o["Z2"] == pytest.approx(r.objetivo, rel=1e-6)
    assert r.cota <= r.objetivo + 1e-6
    assert r.tiempo_primera_solucion_s is not None and r.tiempo_primera_solucion_s <= r.tiempo_s + 1e-6
    assert r.n_soluciones_mejoradas >= 1


def test_sin_solucion_no_se_reporta_como_optimo():
    # PuLP diría "Optimal"; el estado debe venir de HiGHS
    prob, _, _ = construir("nivel3", "extendido")
    r = resolver_highs(prob, 5)
    assert r.estado == "limite_tiempo_sin_solucion"
    assert r.objetivo is None and r.gap is None


def test_tamanos_coinciden_con_la_tabla():
    for (inst, mod), esperado in TAMANOS_ESPERADOS.items():
        if esperado is None:
            continue
        prob, tam, _ = construir(inst, mod)
        assert (tam["variables"], tam["enteras"], tam["binarias"], tam["restricciones"]) == esperado, (inst, mod)


def test_experimento_varias_corridas_y_reanudar(tmp_path):
    sal, res = str(tmp_path / "c.csv"), str(tmp_path / "r.csv")
    filas = correr_experimento(["caso_real"], ["base"], corridas=3, salida_corridas=sal, salida_resumen=res,
                               carpeta_logs=str(tmp_path / "logs"))
    assert [int(f["semilla_solver"]) for f in filas] == [0, 1, 2]
    resumen = list(csv.DictReader(open(res, encoding="utf-8")))
    assert len(resumen) == 1
    assert int(resumen[0]["corridas"]) == 3 and int(resumen[0]["optimas"]) == 3
    assert float(resumen[0]["objetivo_prom"]) == pytest.approx(19360.14, abs=0.01)
    filas2 = correr_experimento(["caso_real"], ["base"], corridas=3, salida_corridas=sal, salida_resumen=res,
                                carpeta_logs=str(tmp_path / "logs"))
    assert len(filas2) == 3   # no repitió corridas


def test_escenarios_de_sensibilidad():
    from menus_milp.sensibilidad_highs import armar_escenarios
    esc = armar_escenarios("nivel1", ["c_km", "kappa", "lam"], {"c_km": [8, 32], "kappa": [150], "lam": [0.25]})
    nombres = [e[0] for e in esc]
    assert nombres == ["original", "c_km=32", "kappa=150", "lam=0.25"]   # c_km=8 es el original
    # El cambio sí llega al modelo: con kappa menor, menos unidades caben en el vehículo
    p_orig, _, _ = construir("nivel1", "extendido")
    p_chico, _, _ = construir("nivel1", "extendido", {"kappa": 150.0})
    ub = lambda p: sum(v.upBound for v in p.variables() if v.name.startswith("X_"))
    assert ub(p_chico) < ub(p_orig)
    with pytest.raises(ValueError):
        construir("nivel1", "base", {"kappa": 150.0})


def test_instancias_intermedias_entre_nivel2_y_nivel3():
    _, t2, _ = construir("nivel2", "extendido")
    _, t3, _ = construir("nivel3", "extendido")
    for nombre in ("inter_14d_50i", "inter_7d_100i"):
        _, t, _ = construir(nombre, "extendido")
        assert t2["variables"] < t["variables"] < t3["variables"]


# ------------------------------------------------------------------ semillas de instancia y Pareto
def test_importar_y_semillas_de_instancia(tmp_path):
    vieja = str(tmp_path / "vieja.csv")
    correr_experimento(["caso_real"], ["base"], semillas_instancia=[0], corridas=2, salida_corridas=vieja,
                       salida_resumen=str(tmp_path / "vr.csv"), carpeta_logs=str(tmp_path / "l"))
    nueva, res = str(tmp_path / "n.csv"), str(tmp_path / "nr.csv")
    filas = correr_experimento(["caso_real"], ["base"], semillas_instancia=[0, 1, 2], salida_corridas=nueva,
                               salida_resumen=res, carpeta_logs=str(tmp_path / "l"), importar=vieja)
    assert len(filas) == 1                       # sólo la semilla del solver 0; el caso real es una instancia
    assert filas[0]["importada_de"] == "vieja.csv"
    # instancia sintética distinta de la 0: no revisa el tamaño de la tabla y la solución se verifica
    filas = correr_experimento(["nivel1"], ["base"], semillas_instancia=[1], tiempo_limite=10, salida_corridas=nueva,
                               salida_resumen=res, carpeta_logs=str(tmp_path / "l"))
    f = [x for x in filas if x["instancia"] == "nivel1"][0]
    assert int(f["semilla_instancia"]) == 1 and int(float(f["violaciones"])) == 0
    resumen = list(csv.DictReader(open(res, encoding="utf-8")))
    assert {r["instancia"] for r in resumen} == {"caso_real", "nivel1"}


def test_objetivo_lineal_y_cotas():
    from menus_milp.experimento_highs import instancia_generada
    inst = instancia_generada("nivel1", 0)
    m = construir_modelo_nuevo(inst, objetivo="lineal", coef_z1=1.0, coef_z2=0.5)
    assert "epsilon_Z2" not in m.prob.constraints and "cota_Z1" not in m.prob.constraints
    m = construir_modelo_nuevo(inst, objetivo="lineal", max_z1=20000.0, max_z2=60.0)
    assert "cota_Z1" in m.prob.constraints and "cota_Z2" in m.prob.constraints


def test_solucion_inicial():
    """Con la solución de una corrida como inicio, HiGHS tiene incumbente desde el principio."""
    from menus_milp.experimento_highs import instancia_generada
    inst = instancia_generada("nivel1", 0)
    m1 = construir_modelo_nuevo(inst)
    r1 = resolver_highs(m1.prob, 25)
    assert r1.objetivo is not None
    inicio = {v.name: v.varValue for v in m1.prob.variables()}
    m2 = construir_modelo_nuevo(inst)
    r2 = resolver_highs(m2.prob, 3, inicio=inicio)
    assert r2.objetivo is not None and r2.objetivo <= r1.objetivo + 1e-6


def test_no_dominados_y_normalizacion():
    from menus_milp.pareto_highs import marcar_no_dominados
    filas = [dict(tipo="extremo_Z1", Z1=100, Z2=10), dict(tipo="extremo_Z2", Z1=200, Z2=2),
             dict(tipo="peso", Z1=150, Z2=5), dict(tipo="peso", Z1=160, Z2=6),     # dominado por (150, 5)
             dict(tipo="peso", Z1=150, Z2=5), dict(tipo="peso", Z1=None, Z2=None)]
    marcar_no_dominados(filas)
    assert [f["no_dominado"] for f in filas] == [1, 1, 1, 0, 1, ""]
    assert filas[4]["duplicado"] == 1 and filas[2]["duplicado"] == 0
    assert filas[0]["f1"] == 0 and filas[0]["f2"] == 1 and filas[1]["f1"] == 1 and filas[1]["f2"] == 0
    assert filas[2]["f1"] == pytest.approx(0.5) and filas[2]["f2"] == pytest.approx(3 / 8)


def test_epsilon_restriccion_corto(tmp_path, monkeypatch):
    from menus_milp.epsilon_highs import frente_epsilon
    monkeypatch.chdir(tmp_path)
    filas = frente_epsilon("nivel1", 0, tiempo_limite=25, max_puntos=2, grafica=False)
    ext = [f for f in filas if f["tipo"] == "extremo_Z2"][0]
    eps = sorted([f for f in filas if f["tipo"] == "epsilon"], key=lambda f: int(f["punto"]))
    assert eps, "no se resolvió ningún punto"
    for f in eps:
        if f.get("Z1") not in (None, ""):
            assert int(float(f["violaciones"])) == 0
            assert float(f["Z2"]) >= float(ext["cota"]) - 1e-6     # nunca por debajo de la cota de Z2*
    if len(eps) == 2 and eps[1].get("Z2") not in (None, ""):
        assert float(eps[1]["Z2"]) <= float(eps[0]["Z2"]) - 0.0005 + 1e-9   # cada punto con menos Z2
        assert float(eps[1]["Z1"]) >= float(eps[0]["Z1"]) - 1e-6           # ... y más costo
