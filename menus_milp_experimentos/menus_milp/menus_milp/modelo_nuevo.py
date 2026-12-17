"""Modelo nuevo: menús + inventario perecedero + compras en varias tiendas con ruteo diario.

Transcripción del documento modelo_menus_ruteo.tex. Los números entre corchetes en los
comentarios son los de las ecuaciones del documento.

Equivalencias de implementación (no cambian el modelo):
  * [16] B_ukc = 0 para u fuera de U_c: no se crean Y_ukc ni B_ukc para esas recetas.
  * [12] X_msk <= M sigma_ms gamma_sk: no se crean X_msk con sigma_ms = 0; para las demás se usa
    M_m = floor(kappa / nu_m), que es válida porque [14] ya implica X_msk <= kappa / nu_m.
  * [15] Y_ukc <= M B_ukc con M_uc = min(Dmax^Prot_c / pP_u, Dmax^Comp_c / pC_u), donde pP_u y pC_u son
    la fracción de proteína y de complemento de la receta. Es válida porque [22]-[23] acotan
    pP_u Y_ukc y pC_u Y_ukc.
  * [19] con M = Dmax^Prot_c, válida por [22].
  * B^Prot_ikc sólo se crea si alguna receta de U_c contiene la proteína i.
"""
from __future__ import annotations

import math

import pulp

from .comun import ModeloConstruido
from .instancias import AMB, CONG, REF, Instancia


def cotas_demanda(inst: Instancia):
    """Dmin/Dmax de proteína y complemento por comida c (definidas en la sección 2 del documento)."""
    n = inst.nuevo
    L = range(3)
    out = {}
    for c in range(3):
        base = n.req[c] * inst.N
        out[c] = dict(
            pmin=base * sum(inst.D[l] * (1 - n.delta_prot[l]) * inst.G_prot[l] for l in L),
            pmax=base * sum(inst.D[l] * (1 + n.delta_prot[l]) * inst.G_prot[l] for l in L),
            cmin=base * sum(inst.D[l] * (1 - n.delta_comp[l]) * inst.G_comp[l] for l in L),
            cmax=base * sum(inst.D[l] * (1 + n.delta_comp[l]) * inst.G_comp[l] for l in L),
        )
    return out


def cotas_reserva(inst: Instancia):
    n = inst.nuevo
    L = range(3)
    a, N = inst.alpha, inst.N
    return dict(
        pmin=a * N * sum(inst.D[l] * inst.G_prot[l] for l in L),
        pmax=a * N * sum(inst.D[l] * (1 + n.delta_prot[l]) * inst.G_prot[l] for l in L),
        cmin=a * N * sum(inst.D[l] * inst.G_comp[l] for l in L),
        cmax=a * N * sum(inst.D[l] * (1 + n.delta_comp[l]) * inst.G_comp[l] for l in L),
    )


def construir_modelo_nuevo(inst: Instancia, objetivo: str = "ponderado", lam: float = 0.5,
                           epsilon: float | None = None, rho: float = 0.0,
                           subtours: str = "mtz", corregir_fugas: bool = True,
                           coef_z1: float = 1.0, coef_z2: float = 0.0,
                           max_z1: float | None = None, max_z2: float | None = None) -> ModeloConstruido:
    """Construye el modelo nuevo.

    objetivo="ponderado": min lam*Z1 + (1-lam)*c_km*Z2
    objetivo="z1" / "z2": un solo objetivo (útil para obtener los extremos del frente de Pareto)
    objetivo="epsilon":  min Z1 + rho*c_km*Z2  s.a.  Z2 <= epsilon   (rho > 0 = epsilon aumentado)
    objetivo="lineal":   min coef_z1*Z1 + coef_z2*Z2   (lo usa la suma ponderada normalizada del frente)
    max_z1 / max_z2: agregan Z1 <= max_z1 / Z2 <= max_z2 (pasos lexicográficos de la tabla de pagos)

    corregir_fugas=True agrega las restricciones [31]-[32] del documento:
      [31] T_{i,|K|} = 0: lo descongelado el último día no llega a ningún almacén y saldría del
           modelo sin consumirse (un "basurero" gratuito).
      [32] Q_ijk = S^Ini_ij = 0 si H_ij = 0: un ingrediente no entra a un almacén donde no puede
           guardarse (evita, p. ej., pasar frijol por el congelador para llevarlo al refrigerador).
    """
    if objetivo not in ("ponderado", "z1", "z2", "epsilon", "lineal"):
        raise ValueError("objetivo inválido")
    if objetivo == "epsilon" and epsilon is None:
        raise ValueError("objetivo='epsilon' requiere epsilon")
    if subtours != "mtz":
        raise ValueError("Sólo está implementado MTZ")

    n = inst.nuevo
    I, P, NP, K = list(inst.I), inst.P, inst.NP, list(inst.K)
    J = [AMB, REF, CONG]
    C = range(3)
    U = range(len(n.recetas))
    Mset = range(len(n.productos))
    S_t = list(inst.tiendas_S)            # tiendas 1..|S|
    Om = list(inst.nodos)                 # 0..|S|
    nS = len(S_t)
    ultimo = inst.dias
    dem = cotas_demanda(inst)
    res = cotas_reserva(inst)
    pP = {u: sum(n.E[i][u] for i in P) for u in U}
    pC = {u: sum(n.E[i][u] for i in NP) for u in U}

    mod = ModeloConstruido("nuevo", pulp.LpProblem("nuevo", pulp.LpMinimize))
    prob = mod.prob

    nu = {m: inst.volumen_producto(m) for m in Mset}
    X = {}
    for m in Mset:
        ub = math.floor(n.kappa / nu[m] + 1e-9)
        for s in S_t:
            if n.disponible[m][s]:
                for k in K:
                    X[m, s, k] = mod.nueva("X", (m, s, k), lowBound=0, upBound=ub, cat=pulp.LpInteger)
    Y = {(u, k, c): mod.nueva("Y", (u, k, c), lowBound=0) for c in C for u in n.U_c[c] for k in K}
    B = {(u, k, c): mod.nueva("B", (u, k, c), cat=pulp.LpBinary) for c in C for u in n.U_c[c] for k in K}
    Q = {(i, j, k): mod.nueva("Q", (i, j, k), lowBound=0) for i in I for j in J for k in K}
    Sini = {(i, j): mod.nueva("Sini", (i, j), lowBound=0) for i in I for j in J}
    S = {(i, j, k): mod.nueva("S", (i, j, k), lowBound=0) for i in I for j in J for k in K}
    T = {(i, k): mod.nueva("T", (i, k), lowBound=0) for i in I for k in K}
    Camb = {(i, k): mod.nueva("Camb", (i, k), lowBound=0) for i in I for k in K}
    Cref = {(i, k): mod.nueva("Cref", (i, k), lowBound=0) for i in I for k in K}
    Ctot = {(i, k): mod.nueva("Ctot", (i, k), lowBound=0) for i in I for k in K}
    prot_en_c = {c: [i for i in P if any(n.E[i][u] > 0 for u in n.U_c[c])] for c in C}
    Bp = {(i, k, c): mod.nueva("Bp", (i, k, c), cat=pulp.LpBinary) for c in C for i in prot_en_c[c] for k in K}
    theta = {k: mod.nueva("theta", (k,), cat=pulp.LpBinary) for k in K}
    gam = {(s, k): mod.nueva("gamma", (s, k), cat=pulp.LpBinary) for s in S_t for k in K}
    w = {(a, b, k): mod.nueva("w", (a, b, k), cat=pulp.LpBinary) for a in Om for b in Om if a != b for k in K}
    pi = {(s, k): mod.nueva("pi", (s, k), lowBound=0) for s in S_t for k in K}

    def Sprev(i, j, k):
        return Sini[i, j] if k == 1 else S[i, j, k - 1]

    def Tprev(i, k):
        return T[i, k - 1] if k > 1 else 0  # T_{i0} = 0

    # [1]-[2] objetivos
    Z1 = (pulp.lpSum(n.precio[m][s] * X[m, s, k] for (m, s, k) in X)
          + n.beta * pulp.lpSum(B.values()))
    Z2 = (pulp.lpSum(n.d[a][b] * w[a, b, k] for (a, b, k) in w) + n.F * pulp.lpSum(theta.values()))
    mod.expresiones["Z1"] = Z1
    mod.expresiones["Z2"] = Z2
    mod.expresiones["costo_compra"] = pulp.lpSum(n.precio[m][s] * X[m, s, k] for (m, s, k) in X)
    mod.expresiones["recetas_activas"] = pulp.lpSum(B.values())
    mod.expresiones["distancia"] = pulp.lpSum(n.d[a][b] * w[a, b, k] for (a, b, k) in w)
    mod.expresiones["viajes"] = pulp.lpSum(theta.values())
    if objetivo == "ponderado":
        prob += lam * Z1 + (1 - lam) * n.c_km * Z2
    elif objetivo == "z1":
        prob += Z1
    elif objetivo == "z2":
        prob += Z2
    elif objetivo == "lineal":
        prob += coef_z1 * Z1 + coef_z2 * Z2
    else:
        prob += Z1 + rho * n.c_km * Z2
        prob += Z2 <= epsilon, "epsilon_Z2"
    if max_z1 is not None:
        prob += Z1 <= max_z1, "cota_Z1"
    if max_z2 is not None:
        prob += Z2 <= max_z2, "cota_Z2"

    for i in I:
        # [3]
        prob += pulp.lpSum(Sini[i, j] for j in J) == inst.R[i], f"e3_ini_{i}"
        for k in K:
            # [5]-[7] balance
            prob += S[i, CONG, k] == Sprev(i, CONG, k) + Q[i, CONG, k] - T[i, k], f"e5_cong_{i}_{k}"
            prob += S[i, REF, k] == Sprev(i, REF, k) + Q[i, REF, k] + Tprev(i, k) - Cref[i, k], f"e6_ref_{i}_{k}"
            prob += S[i, AMB, k] == Sprev(i, AMB, k) + Q[i, AMB, k] - Camb[i, k], f"e7_amb_{i}_{k}"
            # [8]
            prob += Ctot[i, k] == Camb[i, k] + Cref[i, k], f"e8_ctot_{i}_{k}"
            # [10] caducidad
            for j in J:
                t0 = max(1, k - inst.H[i][j] + 2)
                e = []
                for t in range(t0, k + 1):
                    e.append(Q[i, j, t])
                    if j == REF and t > 1:
                        e.append(T[i, t - 1])
                    if t == 1:
                        e.append(Sini[i, j])
                prob += S[i, j, k] <= pulp.lpSum(e), f"e10_cad_{i}_{j}_{k}"
            # [11] lo comprado entra al almacenamiento
            prob += (pulp.lpSum(Q[i, j, k] for j in J) ==
                     pulp.lpSum(n.G_im[i][m] * X[m, s, k] for m in Mset if n.G_im[i][m] > 0
                                for s in S_t if (m, s, k) in X)), f"e11_q_{i}_{k}"
            # [21] consumo
            prob += (Ctot[i, k] == pulp.lpSum(n.E[i][u] * Y[u, k, c] for c in C for u in n.U_c[c]
                                              if n.E[i][u] > 0)), f"e21_cons_{i}_{k}"

    if corregir_fugas:
        for i in I:
            prob += T[i, ultimo] == 0, f"e31_T_ultimo_{i}"
            for j in J:
                if inst.H[i][j] == 0:
                    prob += Sini[i, j] == 0, f"e32_sini_H0_{i}_{j}"
                    for k in K:
                        prob += Q[i, j, k] == 0, f"e32_q_H0_{i}_{j}_{k}"

    # [9] capacidad
    for j in J:
        for k in K:
            prob += pulp.lpSum(inst.V[i] * S[i, j, k] for i in I) <= inst.A[j], f"e9_cap_{j}_{k}"

    # [12] compras sólo en tiendas visitadas (y disponibles: no se crea X si sigma = 0)
    for (m, s, k), x in X.items():
        prob += x <= x.upBound * gam[s, k], f"e12_xvis_{m}_{s}_{k}"
    for k in K:
        for s in S_t:
            prob += gam[s, k] <= theta[k], f"e13_visviaje_{s}_{k}"
        # [14] capacidad del vehículo
        prob += (pulp.lpSum(nu[m] * X[m, s, kk] for (m, s, kk) in X if kk == k)
                 <= n.kappa * theta[k]), f"e14_veh_{k}"

    for c in C:
        for k in K:
            for u in n.U_c[c]:
                Mu = min(dem[c]["pmax"] / pP[u] if pP[u] > 0 else float("inf"),
                         dem[c]["cmax"] / pC[u] if pC[u] > 0 else float("inf"))
                # [15]
                prob += Y[u, k, c] <= Mu * B[u, k, c], f"e15_act_{u}_{k}_{c}"
                # [17]
                if k < ultimo:
                    prob += B[u, k, c] + B[u, k + 1, c] <= 1, f"e17_repu_{u}_{k}_{c}"
            for i in prot_en_c[c]:
                # [19]
                prob += (pulp.lpSum(n.E[i][u] * Y[u, k, c] for u in n.U_c[c] if n.E[i][u] > 0)
                         <= dem[c]["pmax"] * Bp[i, k, c]), f"e19_actp_{i}_{k}_{c}"
                # [20]
                if k < ultimo:
                    prob += Bp[i, k, c] + Bp[i, k + 1, c] <= 1, f"e20_repp_{i}_{k}_{c}"
            # [22]-[23] demanda
            prot = pulp.lpSum(n.E[i][u] * Y[u, k, c] for u in n.U_c[c] for i in P if n.E[i][u] > 0)
            comp = pulp.lpSum(n.E[i][u] * Y[u, k, c] for u in n.U_c[c] for i in NP if n.E[i][u] > 0)
            prob += prot >= dem[c]["pmin"], f"e22_pmin_{k}_{c}"
            prob += prot <= dem[c]["pmax"], f"e22_pmax_{k}_{c}"
            prob += comp >= dem[c]["cmin"], f"e23_cmin_{k}_{c}"
            prob += comp <= dem[c]["cmax"], f"e23_cmax_{k}_{c}"
    # [18] una receta a lo más una vez al día
    for u in U:
        cs = [c for c in C if u in n.U_c[c]]
        if len(cs) > 1:
            for k in K:
                prob += pulp.lpSum(B[u, k, c] for c in cs) <= 1, f"e18_dia_{u}_{k}"

    # [24]-[25] reserva de emergencia
    sp = pulp.lpSum(S[i, j, ultimo] for i in P for j in J)
    sc = pulp.lpSum(S[i, j, ultimo] for i in NP for j in J)
    prob += sp >= res["pmin"], "e24_res_pmin"
    prob += sp <= res["pmax"], "e24_res_pmax"
    prob += sc >= res["cmin"], "e25_res_cmin"
    prob += sc <= res["cmax"], "e25_res_cmax"

    # [26]-[28] ruteo
    for k in K:
        for s in S_t:
            prob += pulp.lpSum(w[s, b, k] for b in Om if b != s) == gam[s, k], f"e26_sal_{s}_{k}"
            prob += pulp.lpSum(w[a, s, k] for a in Om if a != s) == gam[s, k], f"e27_ent_{s}_{k}"
        prob += pulp.lpSum(w[0, s, k] for s in S_t) == theta[k], f"e28_sale_casa_{k}"
        prob += pulp.lpSum(w[s, 0, k] for s in S_t) == theta[k], f"e28_llega_casa_{k}"
        # [29]-[30] MTZ
        for s in S_t:
            for s2 in S_t:
                if s != s2:
                    prob += pi[s, k] - pi[s2, k] + nS * w[s, s2, k] <= nS - 1, f"e29_mtz_{s}_{s2}_{k}"
            prob += pi[s, k] >= gam[s, k], f"e30_pimin_{s}_{k}"
            prob += pi[s, k] <= nS * gam[s, k], f"e30_pimax_{s}_{k}"

    return mod
