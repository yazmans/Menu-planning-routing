"""Modelo del notebook RetoOptimizacion (caso real) - copia de prueba_gap_original.py.

En el paquete se usa para el "caso real" del experimento con HiGHS (datos_originales,
construir_modelo y verificar). También conserva las funciones de CBC del script original.

Prueba de gap de CBC con tiempo límite - MODELO ANTERIOR CONTINUO.

Usa exactamente la formulación y los parámetros del notebook "RetoOptimizacion":
  * datos_originales():            celda 2 (16 ingredientes, 8 recetas; costo óptimo $19,360.14)
  * generar_instancia_sintetica(): celda 4 (instancias sintéticas para escalar)
  * construir_modelo():            celda 2 (compras continuas)

Qué agrega respecto al notebook:
  1. El estado, la mejor solución, la cota y el GAP se leen del log de CBC. PuLP reporta
     "Optimal" aunque CBC se haya detenido por tiempo con una solución no demostrada óptima;
     por eso en el notebook aparecen corridas "Optimal" con el límite alcanzado.
  2. Curva de gap a tiempos intermedios (p. ej. 30, 60, 120 s) a partir de una sola corrida.
     Por defecto (reloj_final="pared") el resultado final se ubica en el tiempo total de pared de
     CBC. Se guardan siempre las dos columnas: tiempo_busqueda_s (cuando CBC terminó de buscar)
     y tiempo_cbc_s (total de pared, incluye el posproceso posterior a la búsqueda).
  3. Verificación independiente de cada solución (recalcula restricciones y simula PEPS).
  4. CSV que se guarda después de cada corrida y se puede reanudar.

Diferencia importante entre celdas del notebook:
  La celda 4 NO incluye la restricción de caducidad del refrigerador que sí tiene la celda 2.
  Aquí, por defecto, se usa el modelo completo de la celda 2 (caducidad_refri=True).
  Para reproducir exactamente los resultados de la celda 4 use caducidad_refri=False
  (o --sin-caducidad-refri en la terminal).

Requisitos:  pip install pulp==3.3.2
             (PuLP 4.x cambia la API y este código no corre ahí)

Uso en Colab / Jupyter:
    from prueba_gap_original import *
    probar_gap(datos_originales(), tiempo_limite=60)                     # instancia real
    escalamiento(TAMANOS_NOTEBOOK, tiempo_limite=120, semillas=[42],
                 tiempos_curva=(30, 60, 120), salida="gap_escalamiento.csv")

Uso en terminal:
    python prueba_gap_original.py --original --tiempo 60
    python prueba_gap_original.py --tamanos 100,250,200 200,350,300 400,550,500 \
        --semillas 42 --tiempo 120 --curva 30 60 120 --salida gap_escalamiento.csv
"""
from __future__ import annotations

import argparse
import csv
import os
import random
import re
import tempfile
import time
import warnings

import pulp

warnings.filterwarnings("ignore", category=DeprecationWarning, module=r"pulp(\..*)?")

# Tamaños usados en las celdas 4-6 del notebook: (n_proteinas, n_ingredientes_base, n_complementos)
TAMANOS_NOTEBOOK = [
    (100, 250, 200), (150, 300, 250), (200, 350, 300), (250, 400, 350), (300, 450, 400),
    (350, 500, 450), (400, 550, 500), (500, 650, 600), (600, 750, 700), (700, 850, 800),
    (800, 950, 900), (900, 1050, 1000), (1000, 1150, 1100), (1100, 1250, 1200),
    (1200, 1400, 1400), (1300, 1550, 1500), (1400, 1700, 1700), (1500, 1900, 1900),
    (1600, 2100, 2100),
]


# =============================================================================
# 1. DATOS ORIGINALES (celda 2 del notebook, sin cambios)
# =============================================================================
def datos_originales():
    I = ["Arroz", "Calabacita", "Zanahoria", "Papa", "Atun", "Pollo", "Res", "Pasta", "Frijoles", "Jitomate",
         "Mojarra", "Huevo", "Jamon", "Avena", "Leche", "Bolillo"]
    K = ["d1", "d2", "d3", "d4", "d5", "d6", "d7"]
    L = ["Pequena", "Mediana", "Grande"]
    C = ["Desayuno", "Comida", "Cena"]
    U = ["ArrozCalabacita", "PapasZanahoria", "ArrozJitomate", "PastaJitomate", "FrijolesPapa", "PastaCalabacita",
         "AvenaLeche", "BolilloFrijol"]
    P = ["Atun", "Pollo", "Res", "Mojarra", "Huevo", "Jamon"]
    No_P = [i for i in I if i not in P]
    J = ["Ambiente", "Refrigerado", "Congelado"]

    valid_P = {"Desayuno": ["Huevo", "Jamon"],
               "Comida": ["Pollo", "Res", "Mojarra"],
               "Cena": ["Atun", "Huevo", "Jamon"]}
    valid_U = {"Desayuno": ["FrijolesPapa", "AvenaLeche", "BolilloFrijol"],
               "Comida": ["ArrozCalabacita", "PapasZanahoria", "ArrozJitomate"],
               "Cena": ["PastaJitomate", "PastaCalabacita", "FrijolesPapa"]}

    costo = {"Arroz": 16.9, "Calabacita": 29.9, "Zanahoria": 15.9, "Papa": 19.9, "Atun": 14.1, "Pollo": 94.0,
             "Res": 109.0, "Pasta": 11.1, "Frijoles": 26.5, "Jitomate": 49.9, "Mojarra": 109.0, "Huevo": 50.0,
             "Jamon": 120.0, "Avena": 30.0, "Leche": 28.0, "Bolillo": 18.0}
    gramos = {"Arroz": 900, "Calabacita": 1000, "Zanahoria": 1000, "Papa": 1000, "Atun": 140, "Pollo": 1000,
              "Res": 1000, "Pasta": 200, "Frijoles": 908, "Jitomate": 1000, "Mojarra": 1000, "Huevo": 1000,
              "Jamon": 1000, "Avena": 1000, "Leche": 1000, "Bolillo": 1000}
    restante = {"Arroz": 100000, "Calabacita": 0, "Zanahoria": 0, "Papa": 0, "Atun": 7280, "Pollo": 0, "Res": 0,
                "Pasta": 60000, "Frijoles": 330000, "Jitomate": 0, "Mojarra": 0, "Huevo": 0, "Jamon": 0,
                "Avena": 0, "Leche": 0, "Bolillo": 0}
    factor_vol = {"Arroz": 1.18, "Calabacita": 2.20, "Zanahoria": 1.65, "Papa": 1.55, "Atun": 1.10, "Pollo": 1.05,
                  "Res": 0.95, "Pasta": 0.39, "Frijoles": 0.75, "Jitomate": 0.65, "Mojarra": 1.00, "Huevo": 1.0,
                  "Jamon": 1.1, "Avena": 0.4, "Leche": 1.0, "Bolillo": 0.8}
    capacidad = {"Ambiente": 999999, "Refrigerado": 550, "Congelado": 750}

    dist = {"Pequena": 0.15, "Mediana": 0.766, "Grande": 0.084}
    gram_prot = {"Pequena": 100, "Mediana": 180, "Grande": 250}
    gram_comp = {"Pequena": 52.5, "Mediana": 92.5, "Grande": 140.0}
    personas = 80
    porc_emergencia = 0.15
    personas_talla = {"Pequena": round(personas * dist["Pequena"]),
                      "Mediana": round(personas * dist["Mediana"]),
                      "Grande": round(personas * dist["Grande"])}
    diferencia = personas - sum(personas_talla.values())
    if diferencia != 0:
        personas_talla["Mediana"] += diferencia

    ceros = {u: 0 for u in U}
    receta_comp = {
        "Arroz": {**ceros, "ArrozCalabacita": 0.75, "ArrozJitomate": 0.6},
        "Calabacita": {**ceros, "ArrozCalabacita": 0.25, "PastaCalabacita": 0.6667},
        "Papa": {**ceros, "PapasZanahoria": 0.6667, "FrijolesPapa": 0.4},
        "Zanahoria": {**ceros, "PapasZanahoria": 0.3333},
        "Pasta": {**ceros, "PastaJitomate": 0.3333, "PastaCalabacita": 0.3333},
        "Frijoles": {**ceros, "FrijolesPapa": 0.6, "BolilloFrijol": 0.5},
        "Jitomate": {**ceros, "ArrozJitomate": 0.4, "PastaJitomate": 0.6667},
        "Avena": {**ceros, "AvenaLeche": 0.3},
        "Leche": {**ceros, "AvenaLeche": 0.7},
        "Bolillo": {**ceros, "BolilloFrijol": 0.5},
    }
    factor_porcion = {"Desayuno": 0.5, "Comida": 1.0, "Cena": 0.5}
    vida_util = {
        "Arroz": {"Ambiente": 730, "Refrigerado": 730, "Congelado": 0},
        "Calabacita": {"Ambiente": 4, "Refrigerado": 8, "Congelado": 240},
        "Zanahoria": {"Ambiente": 8, "Refrigerado": 25, "Congelado": 300},
        "Papa": {"Ambiente": 17, "Refrigerado": 7, "Congelado": 300},
        "Atun": {"Ambiente": 1095, "Refrigerado": 1095, "Congelado": 0},
        "Pollo": {"Ambiente": 0, "Refrigerado": 2, "Congelado": 180},
        "Res": {"Ambiente": 0, "Refrigerado": 2, "Congelado": 90},
        "Pasta": {"Ambiente": 730, "Refrigerado": 730, "Congelado": 0},
        "Frijoles": {"Ambiente": 365, "Refrigerado": 365, "Congelado": 0},
        "Jitomate": {"Ambiente": 7, "Refrigerado": 14, "Congelado": 0},
        "Mojarra": {"Ambiente": 0, "Refrigerado": 2, "Congelado": 180},
        "Huevo": {"Ambiente": 15, "Refrigerado": 15, "Congelado": 0},
        "Jamon": {"Ambiente": 0, "Refrigerado": 10, "Congelado": 0},
        "Avena": {"Ambiente": 365, "Refrigerado": 365, "Congelado": 0},
        "Leche": {"Ambiente": 180, "Refrigerado": 180, "Congelado": 0},
        "Bolillo": {"Ambiente": 3, "Refrigerado": 7, "Congelado": 30},
    }
    return dict(nombre="original", I=I, K=K, L=L, C=C, U=U, P=P, No_P=No_P, J=J, valid_P=valid_P,
                valid_U=valid_U, costo=costo, gramos=gramos, restante=restante, factor_vol=factor_vol,
                capacidad=capacidad, dist=dist, gram_prot=gram_prot, gram_comp=gram_comp, personas=personas,
                porc_emergencia=porc_emergencia, personas_talla=personas_talla, receta_comp=receta_comp,
                factor_porcion=factor_porcion, vida_util=vida_util,
                obligatorias=[("Res", "Comida"), ("Mojarra", "Comida")])


# =============================================================================
# 2. GENERADOR SINTÉTICO (celda 4 del notebook, sin cambios)
# =============================================================================
def generar_instancia_sintetica(n_proteinas, n_ingredientes_base, n_complementos, n_dias=7, seed=None):
    rng = random.Random(seed)

    K = [f"d{i+1}" for i in range(n_dias)]
    C = ["Desayuno", "Comida", "Cena"]
    J = ["Ambiente", "Refrigerado", "Congelado"]
    L = ["Pequena", "Mediana", "Grande"]

    P = [f"Prot{i+1}" for i in range(n_proteinas)]
    No_P = [f"Ing{i+1}" for i in range(n_ingredientes_base)]
    I = P + No_P
    U = [f"Comp{i+1}" for i in range(n_complementos)]

    costo = {i: round(rng.uniform(10, 120), 2) for i in I}
    gramos = {i: rng.choice([200, 500, 900, 1000]) for i in I}
    restante = {i: 0 for i in I}
    factor_vol = {i: round(rng.uniform(0.4, 2.2), 2) for i in I}

    vida_util = {}
    for i in I:
        vida_util[i] = {
            "Ambiente": rng.choice([0, 3, 7, 15, 30, 365, 730]),
            "Refrigerado": rng.choice([2, 7, 15, 25, 365, 730]),
            "Congelado": rng.choice([0, 90, 180, 240, 300]),
        }

    receta_comp = {i: {u: 0.0 for u in U} for i in No_P}
    for u in U:
        n_comp = rng.randint(2, min(3, len(No_P)))
        ingredientes_u = rng.sample(No_P, n_comp)
        pesos = [rng.random() for _ in ingredientes_u]
        total = sum(pesos)
        for ing, w in zip(ingredientes_u, pesos):
            receta_comp[ing][u] = round(w / total, 4)

    valid_P = {c: rng.sample(P, max(2, len(P) // 2)) for c in C}
    valid_U = {c: rng.sample(U, max(2, len(U) // 2)) for c in C}

    capacidad = {"Ambiente": 999999, "Refrigerado": 550, "Congelado": 750}
    dist = {"Pequena": 0.15, "Mediana": 0.766, "Grande": 0.084}
    gram_prot = {"Pequena": 100, "Mediana": 180, "Grande": 250}
    gram_comp = {"Pequena": 52.5, "Mediana": 92.5, "Grande": 140.0}
    factor_porcion = {"Desayuno": 0.5, "Comida": 1.0, "Cena": 0.5}

    personas = 80
    porc_emergencia = 0.15
    personas_talla = {l: round(personas * dist[l]) for l in L}
    diferencia = personas - sum(personas_talla.values())
    personas_talla["Mediana"] += diferencia

    return dict(nombre=f"sintetica_{n_proteinas}_{n_ingredientes_base}_{n_complementos}_d{n_dias}_s{seed}",
                I=I, K=K, L=L, C=C, U=U, P=P, No_P=No_P, J=J, valid_P=valid_P, valid_U=valid_U, costo=costo,
                gramos=gramos, restante=restante, factor_vol=factor_vol, capacidad=capacidad, dist=dist,
                gram_prot=gram_prot, gram_comp=gram_comp, personas=personas, porc_emergencia=porc_emergencia,
                personas_talla=personas_talla, receta_comp=receta_comp, factor_porcion=factor_porcion,
                vida_util=vida_util, obligatorias=[])   # la celda 4 omite Res/Mojarra (nombres sintéticos)


# =============================================================================
# 3. MODELO (celda 2 del notebook; compras continuas)
# =============================================================================
def construir_modelo(datos, caducidad_refri=True, M=100000):
    I, K, L, C, U, P = datos["I"], datos["K"], datos["L"], datos["C"], datos["U"], datos["P"]
    No_P, J = datos["No_P"], datos["J"]
    valid_P, valid_U = datos["valid_P"], datos["valid_U"]
    costo, gramos, restante = datos["costo"], datos["gramos"], datos["restante"]
    factor_vol, capacidad = datos["factor_vol"], datos["capacidad"]
    gram_prot, gram_comp = datos["gram_prot"], datos["gram_comp"]
    personas_talla, porc_emergencia = datos["personas_talla"], datos["porc_emergencia"]
    receta_comp, factor_porcion, vida_util = datos["receta_comp"], datos["factor_porcion"], datos["vida_util"]

    req_prot_comida = sum(personas_talla[l] * gram_prot[l] for l in L)
    req_comp_comida = sum(personas_talla[l] * gram_comp[l] for l in L)

    model = pulp.LpProblem("Menus_3Comidas", pulp.LpMinimize)

    x_store = pulp.LpVariable.dicts("X_Store", (I, J), lowBound=0, cat="Continuous")
    inv_inicial = pulp.LpVariable.dicts("Inv_Inicial", (I, J), lowBound=0, cat="Continuous")
    inv = pulp.LpVariable.dicts("Inv", (I, J, K), lowBound=0, cat="Continuous")
    transfer = pulp.LpVariable.dicts("Transfer", (I, K), lowBound=0, cat="Continuous")
    consumo_amb = pulp.LpVariable.dicts("ConsumoAmb", (I, K), lowBound=0, cat="Continuous")
    consumo_refri = pulp.LpVariable.dicts("ConsumoRefri", (I, K), lowBound=0, cat="Continuous")
    consumo_total = pulp.LpVariable.dicts("ConsumoTotal", (I, K), lowBound=0, cat="Continuous")
    y_prot = pulp.LpVariable.dicts("Y_Prot", (I, K, C), lowBound=0, cat="Continuous")
    w = pulp.LpVariable.dicts("W", (U, K, C), lowBound=0, cat="Continuous")
    b_prot = pulp.LpVariable.dicts("B_Prot", (I, K, C), cat="Binary")
    b_comp = pulp.LpVariable.dicts("B_Comp", (U, K, C), cat="Binary")

    model += pulp.lpSum(costo[i] * x_store[i][j] for i in I for j in J), "Z_CostoTotal"

    # Inventario inicial
    for i in I:
        model += pulp.lpSum(inv_inicial[i][j] for j in J) == restante[i]
        for j in J:
            if vida_util[i][j] == 0:
                model += inv[i][j][K[0]] + inv_inicial[i][j] + x_store[i][j] == 0

    # Balances de inventario
    for i in I:
        model += inv[i]["Congelado"][K[0]] == inv_inicial[i]["Congelado"] + x_store[i]["Congelado"] * gramos[i] - transfer[i][K[0]]
        model += inv[i]["Refrigerado"][K[0]] == inv_inicial[i]["Refrigerado"] + x_store[i]["Refrigerado"] * gramos[i] - consumo_refri[i][K[0]]
        model += inv[i]["Ambiente"][K[0]] == inv_inicial[i]["Ambiente"] + x_store[i]["Ambiente"] * gramos[i] - consumo_amb[i][K[0]]
        for k_idx in range(1, len(K)):
            k, k_prev = K[k_idx], K[k_idx - 1]
            model += inv[i]["Congelado"][k] == inv[i]["Congelado"][k_prev] - transfer[i][k]
            model += inv[i]["Refrigerado"][k] == inv[i]["Refrigerado"][k_prev] + transfer[i][k_prev] - consumo_refri[i][k]
            model += inv[i]["Ambiente"][k] == inv[i]["Ambiente"][k_prev] - consumo_amb[i][k]

    # Consumo total
    for i in I:
        for k in K:
            model += consumo_total[i][k] == consumo_amb[i][k] + consumo_refri[i][k]
            if i in P:
                model += consumo_total[i][k] == pulp.lpSum(y_prot[i][k][c] for c in C)
            else:
                model += consumo_total[i][k] == pulp.lpSum(
                    w[u][k][c] * receta_comp.get(i, {}).get(u, 0) for u in U for c in C)

    # Demandas
    for k in K:
        for c in C:
            req_prot_actual = req_prot_comida * factor_porcion[c]
            req_comp_actual = (req_comp_comida * 2) * factor_porcion[c]

            model += pulp.lpSum(y_prot[i][k][c] for i in valid_P[c]) >= req_prot_actual
            model += pulp.lpSum(w[u][k][c] for u in valid_U[c]) >= req_comp_actual
            model += pulp.lpSum(b_prot[i][k][c] for i in valid_P[c]) == 1
            model += pulp.lpSum(b_comp[u][k][c] for u in valid_U[c]) == 1

            for i in P:
                if i not in valid_P[c]:
                    model += b_prot[i][k][c] == 0
                    model += y_prot[i][k][c] == 0
                else:
                    model += y_prot[i][k][c] <= M * b_prot[i][k][c]
                    model += y_prot[i][k][c] >= req_prot_actual * b_prot[i][k][c]
            for u in U:
                if u not in valid_U[c]:
                    model += b_comp[u][k][c] == 0
                    model += w[u][k][c] == 0
                else:
                    model += w[u][k][c] <= M * b_comp[u][k][c]
                    model += w[u][k][c] >= req_comp_actual * b_comp[u][k][c]

    # Variedad
    for k in K:
        for i in P:
            model += pulp.lpSum(b_prot[i][k][c] for c in C) <= 1
        for u in U:
            model += pulp.lpSum(b_comp[u][k][c] for c in C) <= 1
    for k_idx in range(len(K) - 1):
        k, k_next = K[k_idx], K[k_idx + 1]
        for c in C:
            for i in P:
                model += b_prot[i][k][c] + b_prot[i][k_next][c] <= 1
            for u in U:
                model += b_comp[u][k][c] + b_comp[u][k_next][c] <= 1

    # Proteínas obligatorias (Res y Mojarra en la comida; sólo en la instancia original)
    for (i, c) in datos.get("obligatorias", []):
        model += pulp.lpSum(b_prot[i][k][c] for k in K) >= 1

    # Capacidad
    for j in J:
        if j != "Ambiente":
            for k in K:
                model += pulp.lpSum((inv[i][j][k] / 1000) * factor_vol[i] for i in I) <= capacidad[j]

    # Mínimos de emergencia
    total_mult_dia = sum(factor_porcion.values())
    model += pulp.lpSum(inv[i][j][K[-1]] for i in P for j in J) >= porc_emergencia * (req_prot_comida * total_mult_dia)
    emergencia_comp_rhs = porc_emergencia * sum(
        sum(receta_comp.get(i, {}).get(u, 0) * (req_comp_comida * 2 * total_mult_dia) for u in U) for i in No_P)
    model += pulp.lpSum(inv[i][j][K[-1]] for i in No_P for j in J) >= emergencia_comp_rhs

    # Caducidad
    for i in I:
        v_amb = vida_util[i]["Ambiente"]
        if 0 < v_amb < len(K):
            for k_idx in range(len(K)):
                if (k_idx + 1) >= v_amb:
                    model += inv[i]["Ambiente"][K[k_idx]] == 0
        v_cong = vida_util[i]["Congelado"]
        if 0 < v_cong < len(K):
            for k_idx in range(len(K)):
                if (k_idx + 1) >= v_cong:
                    model += inv[i]["Congelado"][K[k_idx]] == 0
        v_ref = vida_util[i]["Refrigerado"]
        if caducidad_refri and 0 < v_ref < len(K):
            for k_idx in range(len(K)):
                k = K[k_idx]
                dia_actual = k_idx + 1
                t_min = dia_actual - v_ref + 2
                inflows_validos = []
                if t_min <= 1:
                    inflows_validos.append(inv_inicial[i]["Refrigerado"] + x_store[i]["Refrigerado"] * gramos[i])
                for t_llegada in range(max(2, t_min), dia_actual + 1):
                    inflows_validos.append(transfer[i][K[t_llegada - 2]])
                model += inv[i]["Refrigerado"][k] <= pulp.lpSum(inflows_validos)

    variables = dict(x_store=x_store, inv_inicial=inv_inicial, inv=inv, transfer=transfer, consumo_amb=consumo_amb,
                     consumo_refri=consumo_refri, consumo_total=consumo_total, y_prot=y_prot, w=w,
                     b_prot=b_prot, b_comp=b_comp)
    return model, variables


# =============================================================================
# 4. CBC: estado, solución, cota y gap leídos del log
# =============================================================================
_N = r"([-+]?\d+\.?\d*(?:[eE][-+]?\d+)?)"


def leer_log_cbc(texto):
    def ultimo(patron):
        m = re.findall(patron, texto, flags=re.M)
        return m[-1] if m else None

    res = (ultimo(r"^Result - (.+)$") or "").strip()
    obj = ultimo(r"^Objective value:\s*" + _N)
    cota = ultimo(r"^Lower bound:\s*" + _N)
    if cota is None and res and "Optimal" not in res:
        cota = ultimo(r"best possible\s*" + _N)
    nodos = ultimo(r"^Enumerated nodes:\s*(\d+)")
    t_cbc = ultimo(r"^Time \(Wallclock seconds\):\s*" + _N)
    sin_sol = bool(re.search(r"No feasible solution|no integer solution", texto, flags=re.I))
    return dict(resultado=res, objetivo=float(obj) if obj else None, cota=float(cota) if cota else None,
                nodos=int(nodos) if nodos else None, tiempo_cbc_s=float(t_cbc) if t_cbc else None,
                sin_solucion=sin_sol, version=(ultimo(r"^Version:\s*(\S+)") or "desconocida"))


def trayectoria_cbc(texto, cota_lp=True):
    """(tiempo, mejor solución, cota) a partir de las líneas de progreso de CBC 2.10.

    Los tiempos de cada línea son segundos de pared desde que arranca CBC (se comprobó que van
    ~0.3 s detrás del reloj real). cota_lp=False omite la cota de la relajación lineal, como en
    las versiones anteriores de menus_milp."""
    ev = []
    for m in re.finditer(r"Cbc0010I After \d+ nodes, \d+ on tree, " + _N + r" best solution, best possible " + _N
                         + r" \(" + _N + r" seconds\)", texto):
        inc = float(m.group(1))
        ev.append((float(m.group(3)), None if abs(inc) >= 1e49 else inc, float(m.group(2))))
    for m in re.finditer(r"Cbc00(?:04|12)I Integer solution of " + _N + r" found.*?\(" + _N + r" seconds\)", texto):
        ev.append((float(m.group(2)), float(m.group(1)), None))
    # Cota de la relajación lineal (válida desde que se resuelve)
    for m in (re.finditer(r"Continuous objective value is " + _N + r" - " + _N + r" seconds", texto) if cota_lp else []):
        ev.append((float(m.group(2)), None, float(m.group(1))))
    ev.sort(key=lambda e: e[0])
    tray, inc, cota = [], None, None
    for t, i, c in ev:
        if i is not None:
            inc = i if inc is None else min(inc, i)
        if c is not None:
            cota = c
        tray.append((t, inc, cota))
    return tray


def gap(obj, cota):
    if obj is None or cota is None:
        return None
    return abs(obj - cota) / max(abs(obj), 1e-9)


def resolver_cbc(model, tiempo_limite, ruta_log=None, hilos=None, reloj_final="pared", cota_lp=True):
    """reloj_final="pared": el resultado final se ubica en la curva en el tiempo total de pared de
    CBC ("Time (Wallclock seconds)"), que incluye el posproceso después de terminar la búsqueda.
    reloj_final="busqueda": se ubica cuando CBC terminó la búsqueda (demostró el óptimo o se detuvo)."""
    if reloj_final not in ("pared", "busqueda"):
        raise ValueError("reloj_final debe ser 'pared' o 'busqueda'")
    if ruta_log is None:
        fd, ruta_log = tempfile.mkstemp(prefix="cbc_", suffix=".log")
        os.close(fd)
    kw = dict(msg=False, timeLimit=tiempo_limite, logPath=ruta_log)
    if hilos:
        kw["threads"] = hilos
    t0 = time.perf_counter()
    model.solve(pulp.PULP_CBC_CMD(**kw))
    t_total = time.perf_counter() - t0
    with open(ruta_log, encoding="utf-8", errors="replace") as f:
        texto = f.read()
    info = leer_log_cbc(texto)
    r = info["resultado"].lower()
    if "optimal" in r:
        estado = "optimo"
    elif "infeasible" in r or (not r and model.status == pulp.LpStatusInfeasible):
        estado = "infactible"
    elif "time" in r or "stopped" in r:
        hay = model.sol_status == pulp.LpSolutionIntegerFeasible or (
            info["objetivo"] is not None and not info["sin_solucion"] and abs(info["objetivo"]) < 1e40)
        estado = "limite_tiempo_factible" if hay else "limite_tiempo_sin_solucion"
    else:
        estado = "desconocido"
    obj, cota = info["objetivo"], info["cota"]
    if estado == "optimo" and cota is None:
        cota = obj
    if estado in ("limite_tiempo_sin_solucion", "infactible", "desconocido"):
        obj = None
    tray = trayectoria_cbc(texto, cota_lp)
    m = re.findall(r"Cbc000[15]I (?:Search completed|Partial search).*?\(" + _N + r" seconds\)", texto)
    t_busqueda = float(m[-1]) if m else None
    if obj is not None:
        if reloj_final == "pared" or t_busqueda is None:
            t_fin = info["tiempo_cbc_s"] or t_total
        else:
            t_fin = t_busqueda
        tray.append((t_fin, obj, cota))
    return dict(estado=estado, objetivo=obj, cota=cota, gap=gap(obj, cota), nodos=info["nodos"],
                tiempo_busqueda_s=t_busqueda, tiempo_cbc_s=info["tiempo_cbc_s"], tiempo_total_s=round(t_total, 2),
                reloj_final=reloj_final, cota_lp=cota_lp,
                estado_pulp=pulp.LpStatus[model.status], version_cbc=info["version"], ruta_log=ruta_log,
                trayectoria=tray)


# =============================================================================
# 5. VERIFICACIÓN INDEPENDIENTE (recalcula todo con los valores de la solución)
# =============================================================================
def verificar(datos, v, caducidad_refri=True, tol_abs=1e-3, tol_rel=1e-6):
    I, K, L, C, U, P, No_P, J = (datos[x] for x in ("I", "K", "L", "C", "U", "P", "No_P", "J"))
    vu, rc, fp = datos["vida_util"], datos["receta_comp"], datos["factor_porcion"]
    pt = datos["personas_talla"]
    rp = sum(pt[l] * datos["gram_prot"][l] for l in L)
    rcm = sum(pt[l] * datos["gram_comp"][l] for l in L)
    viol = []

    def val(x):
        return x.varValue or 0.0

    def chk(cond_lhs, rhs, sentido, etiqueta):
        t = tol_abs + tol_rel * max(abs(cond_lhs), abs(rhs))
        if (sentido == "<=" and cond_lhs > rhs + t) or (sentido == ">=" and cond_lhs < rhs - t) or \
                (sentido == "==" and abs(cond_lhs - rhs) > t):
            viol.append(f"{etiqueta}: {cond_lhs:.6g} {sentido} {rhs:.6g}")

    inv = lambda i, j, k: val(v["inv"][i][j][k])
    ini = lambda i, j: val(v["inv_inicial"][i][j])
    x = lambda i, j: val(v["x_store"][i][j])
    tr = lambda i, k: val(v["transfer"][i][k])
    ca = lambda i, k: val(v["consumo_amb"][i][k])
    cr = lambda i, k: val(v["consumo_refri"][i][k])

    for i in I:
        chk(sum(ini(i, j) for j in J), datos["restante"][i], "==", f"inicial {i}")
        for j in J:
            if vu[i][j] == 0:
                chk(inv(i, j, K[0]) + ini(i, j) + x(i, j), 0, "==", f"vida útil 0 {i},{j}")
        for n, k in enumerate(K):
            prev = (lambda j: ini(i, j)) if n == 0 else (lambda j, kp=K[n - 1]: inv(i, j, kp))
            compra = (lambda j: x(i, j) * datos["gramos"][i]) if n == 0 else (lambda j: 0.0)
            chk(inv(i, "Congelado", k), prev("Congelado") + compra("Congelado") - tr(i, k), "==", f"balance cong {i},{k}")
            chk(inv(i, "Refrigerado", k), prev("Refrigerado") + compra("Refrigerado")
                + (tr(i, K[n - 1]) if n > 0 else 0) - cr(i, k), "==", f"balance ref {i},{k}")
            chk(inv(i, "Ambiente", k), prev("Ambiente") + compra("Ambiente") - ca(i, k), "==", f"balance amb {i},{k}")
            cons = ca(i, k) + cr(i, k)
            if i in P:
                chk(cons, sum(val(v["y_prot"][i][k][c]) for c in C), "==", f"consumo proteína {i},{k}")
            else:
                chk(cons, sum(val(v["w"][u][k][c]) * rc.get(i, {}).get(u, 0) for u in U for c in C), "==",
                    f"consumo complemento {i},{k}")

    servidas_p, servidas_u = {}, {}
    for k in K:
        for c in C:
            bp = [i for i in datos["valid_P"][c] if val(v["b_prot"][i][k][c]) > 0.5]
            bu = [u for u in datos["valid_U"][c] if val(v["b_comp"][u][k][c]) > 0.5]
            if len(bp) != 1 or len(bu) != 1:
                viol.append(f"{k},{c}: {len(bp)} proteínas y {len(bu)} complementos (debe ser 1 y 1)")
            chk(sum(val(v["y_prot"][i][k][c]) for i in datos["valid_P"][c]), rp * fp[c], ">=", f"demanda prot {k},{c}")
            chk(sum(val(v["w"][u][k][c]) for u in datos["valid_U"][c]), 2 * rcm * fp[c], ">=", f"demanda comp {k},{c}")
            for i in P:
                y = val(v["y_prot"][i][k][c])
                if y > 1e-6 and (i not in datos["valid_P"][c] or val(v["b_prot"][i][k][c]) < 0.5):
                    viol.append(f"se sirve {i} en {k},{c} sin estar activada/permitida")
                servidas_p[i, k, c] = i in bp
            for u in U:
                ww = val(v["w"][u][k][c])
                if ww > 1e-6 and (u not in datos["valid_U"][c] or val(v["b_comp"][u][k][c]) < 0.5):
                    viol.append(f"se sirve {u} en {k},{c} sin estar activada/permitida")
                servidas_u[u, k, c] = u in bu
            for i in bp:
                chk(val(v["y_prot"][i][k][c]), rp * fp[c], ">=", f"mínimo proteína elegida {i},{k},{c}")
            for u in bu:
                chk(val(v["w"][u][k][c]), 2 * rcm * fp[c], ">=", f"mínimo receta elegida {u},{k},{c}")
    for n in range(len(K)):
        k = K[n]
        for i in P:
            if sum(servidas_p[i, k, c] for c in C) > 1:
                viol.append(f"{i} se sirve más de una vez el día {k}")
        for u in U:
            if sum(servidas_u[u, k, c] for c in C) > 1:
                viol.append(f"{u} se sirve más de una vez el día {k}")
        if n < len(K) - 1:
            for c in C:
                for i in P:
                    if servidas_p[i, k, c] and servidas_p[i, K[n + 1], c]:
                        viol.append(f"{i} se repite en {c} los días {k} y {K[n + 1]}")
                for u in U:
                    if servidas_u[u, k, c] and servidas_u[u, K[n + 1], c]:
                        viol.append(f"{u} se repite en {c} los días {k} y {K[n + 1]}")
    for (i, c) in datos.get("obligatorias", []):
        if not any(servidas_p[i, k, c] for k in K):
            viol.append(f"{i} nunca se sirve en {c}")

    for j in J:
        if j != "Ambiente":
            for k in K:
                chk(sum(inv(i, j, k) / 1000 * datos["factor_vol"][i] for i in I), datos["capacidad"][j], "<=",
                    f"capacidad {j},{k}")
    tm = sum(fp.values())
    chk(sum(inv(i, j, K[-1]) for i in P for j in J), datos["porc_emergencia"] * rp * tm, ">=", "emergencia proteína")
    chk(sum(inv(i, j, K[-1]) for i in No_P for j in J),
        datos["porc_emergencia"] * sum(rc.get(i, {}).get(u, 0) * rcm * 2 * tm for i in No_P for u in U), ">=",
        "emergencia complemento")

    # Caducidad: simulación PEPS lote por lote con la misma regla del notebook
    # (sólo aplica si 0 < vida útil < número de días; lo que entra el día t sirve hasta el día t+H-1).
    nd = len(K)
    for i in I:
        for j in J:
            H = vu[i][j]
            if not (0 < H < nd) or (j == "Refrigerado" and not caducidad_refri):
                continue
            lotes = []
            for n, k in enumerate(K, start=1):
                entra = (ini(i, j) + x(i, j) * datos["gramos"][i]) if n == 1 else 0.0
                if j == "Refrigerado" and n > 1:
                    entra += tr(i, K[n - 2])
                if entra > 1e-6:
                    lotes.append([n, entra])
                sale = {"Ambiente": ca(i, k), "Refrigerado": cr(i, k), "Congelado": tr(i, k)}[j]
                while sale > 1e-6 and lotes:
                    tomar = min(lotes[0][1], sale)
                    lotes[0][1] -= tomar
                    sale -= tomar
                    if lotes[0][1] <= 1e-6:
                        lotes.pop(0)
                for t, g in lotes:
                    if g > 1e-2 and t + H - 1 < n + 1:
                        viol.append(f"PEPS {i}/{j}: al final del día {k} quedan {g:.4g} g del día {t} (vida {H})")

    costo = sum(datos["costo"][i] * x(i, j) for i in I for j in J)
    return viol, costo


# =============================================================================
# 6. PRUEBA DE GAP Y ESCALAMIENTO
# =============================================================================
def probar_gap(datos, tiempo_limite=60, tiempos_curva=(), caducidad_refri=True, carpeta_logs="logs_gap",
               hilos=None, verificar_solucion=True, mostrar=True, reloj_final="pared", cota_lp=True):
    """Construye el modelo continuo, lo resuelve con tiempo límite y regresa una fila de resultados."""
    os.makedirs(carpeta_logs, exist_ok=True)
    t0 = time.perf_counter()
    model, v = construir_modelo(datos, caducidad_refri=caducidad_refri)
    t_constr = time.perf_counter() - t0
    vs = model.variables()
    n_bin = sum(1 for x in vs if x.cat == pulp.LpInteger)
    ruta_log = os.path.join(carpeta_logs, f"{datos['nombre']}_t{tiempo_limite:g}"
                                          f"{'' if caducidad_refri else '_sincadref'}.log")
    r = resolver_cbc(model, tiempo_limite, ruta_log, hilos, reloj_final, cota_lp)

    fila = dict(instancia=datos["nombre"], n_proteinas=len(datos["P"]), n_ingredientes_base=len(datos["No_P"]),
                n_complementos=len(datos["U"]), n_dias=len(datos["K"]), caducidad_refri=caducidad_refri,
                tiempo_limite=tiempo_limite, n_variables=len(vs), n_binarias=n_bin,
                n_restricciones=len(model.constraints), tiempo_construccion_s=round(t_constr, 2))
    fila.update({k: val for k, val in r.items() if k != "trayectoria"})
    for t in tiempos_curva:
        inc = cota = None
        for tt, i_, c_ in r["trayectoria"]:
            if tt > t:
                break
            inc, cota = i_, c_
        fila[f"gap_t{t:g}"] = gap(inc, cota)
        fila[f"obj_t{t:g}"] = inc
    if verificar_solucion and r["objetivo"] is not None:
        viol, costo = verificar(datos, v, caducidad_refri)
        fila["violaciones"] = len(viol)
        fila["primera_violacion"] = viol[0] if viol else ""
        fila["costo_recalculado"] = costo
    if mostrar:
        g = fila["gap"]
        print(f"{datos['nombre']}: {fila['estado']}  obj={fila['objetivo']}  cota={fila['cota']}  "
              f"gap={'—' if g is None else f'{100 * g:.3f}%'}  binarias={n_bin}  "
              f"construcción={fila['tiempo_construccion_s']}s  CBC={fila['tiempo_cbc_s']}s  "
              f"violaciones={fila.get('violaciones')}", flush=True)
    return fila


def _guardar_csv(filas, salida):
    cols = []
    for f in filas:
        cols += [c for c in f if c not in cols]
    tmp = salida + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=cols)
        wr.writeheader()
        wr.writerows(filas)
    os.replace(tmp, salida)


def escalamiento(tamanos=TAMANOS_NOTEBOOK, tiempo_limite=120, semillas=(42,), n_dias=7, tiempos_curva=(),
                 caducidad_refri=True, salida="gap_escalamiento.csv", carpeta_logs="logs_gap", hilos=None,
                 reanudar=True, reloj_final="pared", cota_lp=True):
    """Corre probar_gap sobre instancias sintéticas de tamaño creciente (generador de la celda 4).
    El CSV se reescribe después de cada corrida; con reanudar=True se saltan las ya hechas."""
    filas, hechas = [], set()
    if reanudar and os.path.exists(salida):
        with open(salida, newline="", encoding="utf-8") as fh:
            filas = list(csv.DictReader(fh))
        hechas = {(f["instancia"], f["tiempo_limite"], f["caducidad_refri"]) for f in filas}
    for (n_p, n_i, n_c) in tamanos:
        for s in semillas:
            datos = generar_instancia_sintetica(n_p, n_i, n_c, n_dias, seed=s)
            llave = (datos["nombre"], str(float(tiempo_limite)), str(caducidad_refri))
            if llave in hechas:
                print(f"ya existe: {datos['nombre']}", flush=True)
                continue
            fila = probar_gap(datos, float(tiempo_limite), tiempos_curva, caducidad_refri, carpeta_logs, hilos,
                              reloj_final=reloj_final, cota_lp=cota_lp)
            fila["semilla"] = s
            filas.append(fila)
            _guardar_csv(filas, salida)
    return filas


def _main():
    ap = argparse.ArgumentParser(description="Gap de CBC - modelo anterior continuo (parámetros del notebook)")
    ap.add_argument("--original", action="store_true", help="resolver la instancia real (celda 2)")
    ap.add_argument("--tamanos", nargs="*", default=None,
                    help="tamaños 'proteinas,ingredientes,complementos'; sin valores = los del notebook")
    ap.add_argument("--semillas", nargs="+", type=int, default=[42])
    ap.add_argument("--dias", type=int, default=7)
    ap.add_argument("--tiempo", type=float, default=120)
    ap.add_argument("--curva", nargs="*", type=float, default=[])
    ap.add_argument("--sin-caducidad-refri", action="store_true",
                    help="reproduce la celda 4 (sin caducidad del refrigerador)")
    ap.add_argument("--salida", default="gap_escalamiento.csv")
    ap.add_argument("--logs", default="logs_gap")
    ap.add_argument("--hilos", type=int, default=None)
    ap.add_argument("--reloj-final", choices=["pared", "busqueda"], default="pared")
    ap.add_argument("--sin-cota-lp", action="store_true")
    a = ap.parse_args()
    cad = not a.sin_caducidad_refri
    if a.original:
        probar_gap(datos_originales(), a.tiempo, a.curva, cad, a.logs, a.hilos,
                   reloj_final=a.reloj_final, cota_lp=not a.sin_cota_lp)
    if a.tamanos is not None:
        tam = [tuple(int(x) for x in t.split(",")) for t in a.tamanos] if a.tamanos else TAMANOS_NOTEBOOK
        escalamiento(tam, a.tiempo, a.semillas, a.dias, a.curva, cad, a.salida, a.logs, a.hilos,
                     reloj_final=a.reloj_final, cota_lp=not a.sin_cota_lp)
    if not a.original and a.tamanos is None:
        ap.print_help()


if __name__ == "__main__":
    _main()
