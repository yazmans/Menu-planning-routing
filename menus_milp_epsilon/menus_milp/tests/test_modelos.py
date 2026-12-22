"""Pruebas de los modelos. Correr con:  python -m pytest -q tests
(tardan unos minutos porque resuelven con CBC)."""
import math

import pulp
import pytest

from menus_milp.cbc import calcular_gap, leer_log_cbc, resolver
from menus_milp.experimentos import gap_en, probar_gap, trayectoria_cbc
from menus_milp.instancias import Instancia, generar_instancia
from menus_milp.modelo_anterior import construir_modelo_anterior
from menus_milp.modelo_nuevo import construir_modelo_nuevo
from menus_milp.verificar import tsp_fuerza_bruta, verificar_anterior, verificar_nuevo

# ---------------------------------------------------------------- lectura de logs
LOG_210_TIEMPO = """Welcome to the CBC MILP Solver
Version: 2.10.3
Cbc0010I After 0 nodes, 1 on tree, 1e+50 best solution, best possible 7619.3044 (1.80 seconds)
Cbc0004I Integer solution of 8952.079 found after 30721 iterations and 1441 nodes (14.96 seconds)
Cbc0010I After 1500 nodes, 1004 on tree, 8952.079 best solution, best possible 7628.6676 (15.38 seconds)
Cbc0005I Partial search - best objective 8952.079 (best possible 7628.6676), took 1 iterations and 2152 nodes (20.01 seconds)
Result - Stopped on time limit

Objective value:                8952.07900000
Lower bound:                    7628.668
Gap:                            0.17
Enumerated nodes:               2152
"""
LOG_210_OPT = """Version: 2.10.3
Result - Optimal solution found

Objective value:                -4177.00000000
Enumerated nodes:               37307
"""
LOG_DEVEL_TIEMPO = """CBC devel (git:4e30be6)
✔ Stopped (time limit) — BestSol: -11053   Bound: -11094.4140   Gap: 0.37%   Nodes: 19.7K
Result - Stopped on time limit
Objective value:                -11053
Lower bound:                    -11094.4
Gap:                            0.00373285
"""


LOG_DEVEL_TABLA = """     Nodes   OnTree  Depth         BestSol Method                 BestBound     Gap%   Time(s)
         0        1      0               —                        7638.2182        —      2.87
 ★    1415      941     39       9047.6830 RINS                   7639.1846   15.57%      9.92
      1416      486      1       8773.0450                        7639.1846   12.92%      10.4
"""


def test_curva_formato_devel():
    tray = trayectoria_cbc(LOG_DEVEL_TABLA)
    assert len(tray) == 3
    assert gap_en(tray, 5)[0] is None
    assert gap_en(tray, 10)[1] == pytest.approx(9047.683)
    assert gap_en(tray, 11)[1] == pytest.approx(8773.045)


def test_lectura_logs():
    a = leer_log_cbc(LOG_210_TIEMPO)
    assert a["resultado"] == "Stopped on time limit"
    assert a["objetivo"] == pytest.approx(8952.079)
    assert a["cota"] == pytest.approx(7628.668)
    assert a["nodos"] == 2152
    # El gap se recalcula: CBC 2.10 lo imprime con 2 decimales
    assert calcular_gap(a["objetivo"], a["cota"]) == pytest.approx((8952.079 - 7628.668) / 8952.079)
    b = leer_log_cbc(LOG_210_OPT)
    assert b["resultado"].startswith("Optimal") and b["objetivo"] == -4177
    c = leer_log_cbc(LOG_DEVEL_TIEMPO)
    assert c["objetivo"] == -11053 and c["cota"] == pytest.approx(-11094.4)
    tray = trayectoria_cbc(LOG_210_TIEMPO)
    assert gap_en(tray, 10)[0] is None                      # aún sin incumbente
    assert gap_en(tray, 15)[1] == pytest.approx(8952.079)   # incumbente a los 15 s


# ---------------------------------------------------------------- generador
def test_generador_reproducible_y_consistente(tmp_path):
    a, b = generar_instancia(5), generar_instancia(5)
    assert a == b
    ruta = tmp_path / "i.json"
    a.a_json(str(ruta))
    assert Instancia.de_json(str(ruta)) == a
    for s in range(15):
        inst = generar_instancia(s)
        n, ant = inst.nuevo, inst.anterior
        for u in range(len(n.recetas)):
            assert math.isclose(sum(n.E[i][u] for i in inst.I), 1.0, abs_tol=1e-9)
        for u in range(len(ant.recetas)):
            assert math.isclose(sum(ant.E[i][u] for i in inst.I), 1.0, abs_tol=1e-9)
            assert all(ant.E[i][u] == 0 for i in inst.P)
        for c in range(3):
            prots = {i for u in n.U_c[c] for i in inst.P if n.E[i][u] > 0}
            assert len(prots) >= 2
            assert len(ant.P_c[c]) >= 3
        for m in range(len(n.productos)):
            assert any(n.disponible[m][1:]) and n.disponible[m][0] == 0
            assert inst.volumen_producto(m) <= n.kappa


# ---------------------------------------------------------------- modelo anterior
@pytest.mark.parametrize("semilla", [0, 1])
@pytest.mark.parametrize("reserva", ["poster", "corregida"])
@pytest.mark.parametrize("fugas", [False, True])
def test_anterior_continuo_optimo_y_verificado(semilla, reserva, fugas):
    inst = generar_instancia(semilla)
    m = construir_modelo_anterior(inst, "continuas", reserva, corregir_fugas=fugas)
    r = resolver(m.prob, tiempo_limite=60)
    assert r.estado == "optimo"
    rep = verificar_anterior(inst, m.solucion(), "continuas", reserva, corregir_fugas=fugas)
    assert rep.ok, rep.resumen()
    assert rep.objetivos["costo"] == pytest.approx(r.objetivo, rel=1e-6)


def test_anterior_entero_no_mejor_que_continuo():
    inst = generar_instancia(0)
    mc = construir_modelo_anterior(inst, "continuas")
    rc = resolver(mc.prob, tiempo_limite=60)
    me = construir_modelo_anterior(inst, "enteras")
    re_ = resolver(me.prob, tiempo_limite=20)
    assert re_.objetivo is not None
    # El modelo continuo es una relajación del entero
    assert re_.objetivo >= rc.objetivo - 1e-6
    assert re_.cota <= re_.objetivo + 1e-6
    sol = me.solucion()
    assert all(abs(x - round(x)) < 1e-6 for x in sol["X"].values())
    rep = verificar_anterior(inst, sol, "enteras")
    assert rep.ok, rep.resumen()


# ---------------------------------------------------------------- modelo nuevo
@pytest.fixture(scope="module")
def nuevo_resuelto():
    inst = generar_instancia(0)
    m = construir_modelo_nuevo(inst)
    r = resolver(m.prob, tiempo_limite=60)
    return inst, m, r


def test_nuevo_factible_y_verificado(nuevo_resuelto):
    inst, m, r = nuevo_resuelto
    assert r.objetivo is not None, "CBC no encontró solución en 60 s"
    rep = verificar_nuevo(inst, m.solucion())
    assert rep.ok, rep.resumen()
    o = rep.objetivos
    n = inst.nuevo
    assert 0.5 * o["Z1"] + 0.5 * n.c_km * o["Z2"] == pytest.approx(r.objetivo, rel=1e-6)
    assert o["Z1"] == pytest.approx(m.valor("Z1"), rel=1e-6)
    assert o["Z2"] == pytest.approx(m.valor("Z2"), rel=1e-6)


def test_subtour_forzado_es_infactible():
    inst = generar_instancia(0)
    m = construir_modelo_nuevo(inst)
    w = m.var["w"]
    m.prob += w[2, 3, 1] == 1
    m.prob += w[3, 2, 1] == 1      # ciclo 2 -> 3 -> 2 sin pasar por casa
    m.prob.solve(pulp.PULP_CBC_CMD(msg=False, mip=False))
    assert pulp.LpStatus[m.prob.status] == "Infeasible"


def test_ruta_optima_con_todo_lo_demas_fijo(nuevo_resuelto):
    """Con compras, menú y visitas fijas, el modelo debe elegir el ciclo más corto (TSP exacto)."""
    inst, m0, r0 = nuevo_resuelto
    sol = m0.solucion()
    m = construir_modelo_nuevo(inst, objetivo="z2")
    # Se fijan sólo las variables enteras (fijar continuas a valores en punto flotante puede
    # volver infactible el problema por tolerancias); las continuas se reacomodan solas.
    for grupo in ("X", "B", "Bp", "theta", "gamma"):
        for key, v in m.var[grupo].items():
            m.prob += v == round(sol[grupo][key])
    r = resolver(m.prob, tiempo_limite=60)
    assert r.estado == "optimo"
    s2 = m.solucion()
    for k in inst.K:
        visit = [s for s in inst.tiendas_S if s2["gamma"][s, k] > 0.5]
        d_mod = sum(inst.nuevo.d[a][b] * s2["w"][a, b, k] for (a, b, kk) in s2["w"] if kk == k)
        d_min, _ = tsp_fuerza_bruta(inst.nuevo.d, visit)
        assert d_mod == pytest.approx(d_min, abs=1e-6)


def test_probar_gap_y_curva():
    inst = generar_instancia(1)
    fila = probar_gap(inst, "anterior_enteras", tiempo_limite=10, tiempos_curva=(5, 10))
    assert fila["estado"] in ("optimo", "limite_tiempo_factible")
    assert fila["violaciones"] == 0
    assert fila["gap"] is not None and fila["gap"] >= 0
    assert "gap_t5" in fila and "gap_t10" in fila


def test_curva_incluye_optimo_final():
    fila = probar_gap(generar_instancia(0), "anterior_continuas", tiempo_limite=30, tiempos_curva=(25,))
    assert fila["estado"] == "optimo"
    assert fila["gap_t25"] == pytest.approx(0.0, abs=1e-9)


def test_infactible_se_reporta():
    p = pulp.LpProblem("x", pulp.LpMinimize)
    x = pulp.LpVariable("x", 0, 1, cat="Integer")
    p += x
    p += x >= 2
    assert resolver(p, tiempo_limite=5).estado == "infactible"


def test_objetivos_alternativos_construyen():
    inst = generar_instancia(2, dias=3, n_tiendas=3)
    for kw in (dict(objetivo="z1"), dict(objetivo="z2"), dict(objetivo="epsilon", epsilon=100.0, rho=1e-4)):
        m = construir_modelo_nuevo(inst, **kw)
        assert m.tamano()["restricciones"] > 0


def test_escalamiento_csv_y_reanudar(tmp_path):
    from menus_milp.escalamiento import correr_escalamiento
    niveles = [dict(n_proteinas=6, n_complementos=10), dict(n_proteinas=8, n_complementos=14,
                                                         recetas_extra_anterior=8, recetas_comp_nuevo=12)]
    salida = str(tmp_path / "esc.csv")
    filas = correr_escalamiento(niveles, [0], ["anterior_continuas"], 30, salida=salida,
                                carpeta_logs=str(tmp_path / "logs"))
    assert len(filas) == 2
    assert filas[0]["n_ingredientes"] < filas[1]["n_ingredientes"]
    assert filas[0]["n_recetas"] < filas[1]["n_recetas"]
    assert all(f["violaciones"] == 0 for f in filas)
    assert len(list((tmp_path / "logs").iterdir())) == 2          # un log por tamaño, sin sobrescribir
    filas2 = correr_escalamiento(niveles, [0], ["anterior_continuas"], 30, salida=salida,
                                 carpeta_logs=str(tmp_path / "logs"))
    assert len(filas2) == 2                                        # no repitió corridas
