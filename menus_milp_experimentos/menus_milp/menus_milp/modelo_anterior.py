"""Modelo anterior (póster ExpoIngenierías): compra única al inicio de la semana.

Transcripción de las ecuaciones (1)-(30) del póster. Los números entre corchetes en los
comentarios corresponden a la numeración del póster.

Decisiones de interpretación (marcadas con NOTA):
  * [3]-[5] y [6]-[8] se escriben en el póster con S_ij; corresponden a congelador (3),
    refrigerador (4)/(7) y ambiente (5)/(8), según el término que restan.
  * [30] usa tau_ik y "Entradas_it" sin definirlos. Se usa la misma lógica que en el modelo
    nuevo: Entradas al refrigerador = S^Ini_i2 + G_i X_i2 el día 1 y T_{i,t-1} los días t >= 2;
    tau_ik = {max(1, k - H_i2 + 2), ..., k}. Esto es consistente con [28]-[29]: lo que entra el
    día t se puede usar hasta el día t + H - 1.
  * [27] tal como está en el póster multiplica por sum_{i no P} sum_u E_iu, que vale |U| si
    las proporciones de cada receta suman 1. Con reserva_complemento="poster" se respeta;
    con "corregida" se usa alpha * 2N sum_l D_l G_l^Comp (una comida de complemento).
"""
from __future__ import annotations

import pulp

from .comun import ModeloConstruido
from .instancias import AMB, CONG, REF, Instancia


def construir_modelo_anterior(inst: Instancia, compras: str = "continuas",
                              reserva_complemento: str = "poster",
                              corregir_fugas: bool = False) -> ModeloConstruido:
    """corregir_fugas=True agrega T_{i,|K|} = 0 y prohíbe comprar/guardar en j si H_ij = 0
    (mismas correcciones [31]-[32] del modelo nuevo). Por defecto es False para reproducir el póster."""
    if compras not in ("continuas", "enteras"):
        raise ValueError("compras debe ser 'continuas' o 'enteras'")
    if reserva_complemento not in ("poster", "corregida"):
        raise ValueError("reserva_complemento debe ser 'poster' o 'corregida'")
    a = inst.anterior
    I, P, NP, K = list(inst.I), inst.P, inst.NP, list(inst.K)
    J = [AMB, REF, CONG]
    C = range(3)
    L = range(3)
    U = range(len(a.recetas))
    ultimo = inst.dias
    dem_p = inst.N * sum(inst.D[l] * inst.G_prot[l] for l in L)
    dem_c = inst.N * sum(inst.D[l] * inst.G_comp[l] for l in L)

    mod = ModeloConstruido(f"anterior_{compras}", pulp.LpProblem(f"anterior_{compras}", pulp.LpMinimize))
    prob = mod.prob
    cat_x = pulp.LpInteger if compras == "enteras" else pulp.LpContinuous

    X = {(i, j): mod.nueva("X", (i, j), lowBound=0, cat=cat_x) for i in I for j in J}
    Y = {(i, k, c): mod.nueva("Y", (i, k, c), lowBound=0) for c in C for i in a.P_c[c] for k in K}
    W = {(u, k, c): mod.nueva("W", (u, k, c), lowBound=0) for c in C for u in a.U_c[c] for k in K}
    Sini = {(i, j): mod.nueva("Sini", (i, j), lowBound=0) for i in I for j in J}
    S = {(i, j, k): mod.nueva("S", (i, j, k), lowBound=0) for i in I for j in J for k in K}
    T = {(i, k): mod.nueva("T", (i, k), lowBound=0) for i in I for k in K}
    Camb = {(i, k): mod.nueva("Camb", (i, k), lowBound=0) for i in I for k in K}
    Cref = {(i, k): mod.nueva("Cref", (i, k), lowBound=0) for i in I for k in K}
    Ctot = {(i, k): mod.nueva("Ctot", (i, k), lowBound=0) for i in I for k in K}
    Bp = {(i, k, c): mod.nueva("Bp", (i, k, c), cat=pulp.LpBinary) for c in C for i in a.P_c[c] for k in K}
    Bc = {(u, k, c): mod.nueva("Bc", (u, k, c), cat=pulp.LpBinary) for c in C for u in a.U_c[c] for k in K}

    def Sprev(i, j, k):
        return Sini[i, j] if k == 1 else S[i, j, k - 1]

    # [1] Objetivo
    costo = pulp.lpSum(a.costo[i] * X[i, j] for i in I for j in J)
    mod.expresiones["costo"] = costo
    prob += costo

    for i in I:
        # [2]
        prob += pulp.lpSum(Sini[i, j] for j in J) == inst.R[i], f"c2_ini_{i}"
        for k in K:
            compra = {j: (X[i, j] * a.gramos_unidad[i] if k == 1 else 0) for j in J}
            # [3]/[6] congelador
            prob += S[i, CONG, k] == Sprev(i, CONG, k) + compra[CONG] - T[i, k], f"c3_6_cong_{i}_{k}"
            # [4]/[7] refrigerador: lo descongelado el día k-1 entra el día k (T_{i0} = 0)
            prob += (S[i, REF, k] == Sprev(i, REF, k) + compra[REF] + (T[i, k - 1] if k > 1 else 0)
                     - Cref[i, k]), f"c4_7_ref_{i}_{k}"
            # [5]/[8] ambiente
            prob += S[i, AMB, k] == Sprev(i, AMB, k) + compra[AMB] - Camb[i, k], f"c5_8_amb_{i}_{k}"
            # [9]
            prob += Ctot[i, k] == Camb[i, k] + Cref[i, k], f"c9_ctot_{i}_{k}"

    # [10] capacidad (S/1000 * V con V en L/kg  ==  S * V con V en L/g)
    for j in J:
        for k in K:
            prob += pulp.lpSum(inst.V[i] * S[i, j, k] for i in I) <= inst.A[j], f"c10_cap_{j}_{k}"

    for c in C:
        for k in K:
            # [11]
            for i in a.P_c[c]:
                prob += Y[i, k, c] <= a.M * Bp[i, k, c], f"c11_actp_{i}_{k}_{c}"
            # [12]
            for u in a.U_c[c]:
                prob += W[u, k, c] <= a.M * Bc[u, k, c], f"c12_actc_{u}_{k}_{c}"
            # [15] exactamente una proteína y [16] un complemento por comida
            prob += pulp.lpSum(Bp[i, k, c] for i in a.P_c[c]) == 1, f"c15_unaprot_{k}_{c}"
            prob += pulp.lpSum(Bc[u, k, c] for u in a.U_c[c]) == 1, f"c16_unacomp_{k}_{c}"
            # [21] demanda de proteína, [22] de complemento (2 porciones)
            prob += pulp.lpSum(Y[i, k, c] for i in a.P_c[c]) >= dem_p, f"c21_demp_{k}_{c}"
            prob += pulp.lpSum(W[u, k, c] for u in a.U_c[c]) >= 2 * dem_c, f"c22_demc_{k}_{c}"
            # [23] mínimo de la proteína elegida
            for i in a.P_c[c]:
                prob += Y[i, k, c] >= a.req_prot[c] * Bp[i, k, c], f"c23_reqp_{i}_{k}_{c}"
            # [13]/[14] no repetir en días consecutivos en la misma comida
            if k < ultimo:
                for i in a.P_c[c]:
                    prob += Bp[i, k, c] + Bp[i, k + 1, c] <= 1, f"c13_rep_p_{i}_{k}_{c}"
                for u in a.U_c[c]:
                    prob += Bc[u, k, c] + Bc[u, k + 1, c] <= 1, f"c14_rep_c_{u}_{k}_{c}"
    for k in K:
        # [17]/[18] no repetir en el mismo día
        for i in P:
            cs = [c for c in C if i in a.P_c[c]]
            if len(cs) > 1:
                prob += pulp.lpSum(Bp[i, k, c] for c in cs) <= 1, f"c17_dia_p_{i}_{k}"
        for u in U:
            cs = [c for c in C if u in a.U_c[c]]
            if len(cs) > 1:
                prob += pulp.lpSum(Bc[u, k, c] for c in cs) <= 1, f"c18_dia_c_{u}_{k}"
        # [19] consumo de proteínas, [20] consumo de ingredientes de complemento
        for i in P:
            prob += Ctot[i, k] == pulp.lpSum(Y[i, k, c] for c in C if i in a.P_c[c]), f"c19_consp_{i}_{k}"
        for i in NP:
            prob += (Ctot[i, k] == pulp.lpSum(a.E[i][u] * W[u, k, c] for c in C for u in a.U_c[c]
                                              if a.E[i][u] > 0)), f"c20_consc_{i}_{k}"

    # [24]-[25] proteínas obligatorias en la comida
    co = a.comida_obligatoria
    for i in a.obligatorias:
        prob += pulp.lpSum(Bp[i, k, co] for k in K) >= 1, f"c24_25_oblig_{i}"

    # [26]-[27] reserva de emergencia
    prob += pulp.lpSum(S[i, j, ultimo] for i in P for j in J) >= inst.alpha * dem_p, "c26_res_p"
    if reserva_complemento == "poster":
        factor = sum(a.E[i][u] for i in NP for u in U)
    else:
        factor = 1.0
    prob += (pulp.lpSum(S[i, j, ultimo] for i in NP for j in J) >= inst.alpha * factor * 2 * dem_c), "c27_res_c"

    # [28]-[30] caducidad
    for i in I:
        for k in K:
            if k >= inst.H[i][AMB]:
                prob += S[i, AMB, k] == 0, f"c28_cad_amb_{i}_{k}"
            if k >= inst.H[i][CONG]:
                prob += S[i, CONG, k] == 0, f"c29_cad_cong_{i}_{k}"
            t0 = max(1, k - inst.H[i][REF] + 2)
            entradas = []
            for t in range(t0, k + 1):
                if t == 1:
                    entradas += [Sini[i, REF], a.gramos_unidad[i] * X[i, REF]]
                else:
                    entradas.append(T[i, t - 1])
            prob += S[i, REF, k] <= pulp.lpSum(entradas), f"c30_cad_ref_{i}_{k}"

    if corregir_fugas:
        for i in I:
            prob += T[i, ultimo] == 0, f"c31_T_ultimo_{i}"
            for j in J:
                if inst.H[i][j] == 0:
                    prob += X[i, j] == 0, f"c32_x_H0_{i}_{j}"
                    prob += Sini[i, j] == 0, f"c32_sini_H0_{i}_{j}"

    return mod
