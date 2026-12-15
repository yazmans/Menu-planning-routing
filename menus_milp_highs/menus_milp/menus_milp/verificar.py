"""Verificación independiente de soluciones.

Recalcula cada restricción a partir de los datos crudos de la instancia y los valores de las
variables, sin reutilizar código de construcción de los modelos. Además:
  * Simula el inventario lote por lote con política PEPS (FIFO) y revisa que nada se use ni se
    quede guardado después de caducar. Es una prueba semántica de las restricciones de caducidad:
    "S_k <= entradas recientes" equivale a que PEPS sea factible.
  * Reconstruye la ruta de cada día desde la casa y revisa que sea un solo ciclo que pase por
    todas las tiendas visitadas (sin subtours).
  * Recalcula los objetivos.

Uso:
    rep = verificar_nuevo(inst, modelo.solucion())
    rep.ok, rep.violaciones, rep.advertencias, rep.objetivos, rep.rutas
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import permutations

AMB, REF, CONG = 0, 1, 2


@dataclass
class Reporte:
    violaciones: list[str] = field(default_factory=list)
    advertencias: list[str] = field(default_factory=list)
    objetivos: dict = field(default_factory=dict)
    rutas: dict = field(default_factory=dict)

    @property
    def ok(self):
        return not self.violaciones

    def resumen(self, n=10):
        s = f"violaciones={len(self.violaciones)} advertencias={len(self.advertencias)}"
        for v in self.violaciones[:n]:
            s += "\n  X " + v
        for v in self.advertencias[:n]:
            s += "\n  ! " + v
        return s


def _tol(ref):
    return 1e-3 + 1e-6 * abs(ref)


class _Chequeo:
    def __init__(self, rep):
        self.rep = rep

    def eq(self, lhs, rhs, etiqueta):
        if abs(lhs - rhs) > _tol(max(abs(lhs), abs(rhs))):
            self.rep.violaciones.append(f"{etiqueta}: {lhs:.6g} != {rhs:.6g}")

    def le(self, lhs, rhs, etiqueta):
        if lhs - rhs > _tol(max(abs(lhs), abs(rhs))):
            self.rep.violaciones.append(f"{etiqueta}: {lhs:.6g} > {rhs:.6g}")

    def ge(self, lhs, rhs, etiqueta):
        self.le(rhs, lhs, etiqueta)

    def entero(self, x, etiqueta):
        if abs(x - round(x)) > 1e-6:
            self.rep.violaciones.append(f"{etiqueta}: {x} no es entero")

    def binaria(self, x, etiqueta):
        if min(abs(x), abs(x - 1)) > 1e-6:
            self.rep.violaciones.append(f"{etiqueta}: {x} no es binaria")


def _lector(sol):
    def get(grupo, *llave):
        return sol.get(grupo, {}).get(tuple(llave), 0.0)
    return get


def simular_peps(H, dias, entradas, salidas, etiqueta, rep, tolg=1e-3):
    """Simula un almacén con PEPS.

    entradas[k] y salidas[k] para k = 1..dias (gramos). Lo que entra el día t se puede usar
    del día t al t+H-1 (siempre puede usarse el mismo día que entra). Al final del día k sólo
    puede quedar lo que todavía sirve el día k+1, es decir, t + H - 1 >= k + 1.
    """
    lotes = []  # [dia_entrada, gramos]
    for k in range(1, dias + 1):
        if entradas.get(k, 0) > tolg:
            lotes.append([k, entradas[k]])
        por_sacar = salidas.get(k, 0)
        while por_sacar > tolg and lotes:
            t, g = lotes[0]
            if t < k and k > t + H - 1:
                rep.violaciones.append(f"PEPS {etiqueta}: el día {k} se usaría un lote caducado del día {t}")
            tomar = min(g, por_sacar)
            lotes[0][1] -= tomar
            por_sacar -= tomar
            if lotes[0][1] <= tolg:
                lotes.pop(0)
        if por_sacar > 1e-2:
            rep.violaciones.append(f"PEPS {etiqueta}: el día {k} salen {por_sacar:.4g} g más de lo que hay")
        for t, g in lotes:
            if g > 1e-2 and t + H - 1 < k + 1:
                rep.violaciones.append(
                    f"PEPS {etiqueta}: al final del día {k} quedan {g:.4g} g del día {t} (vida útil {H})")
    return sum(g for _, g in lotes)


def tsp_fuerza_bruta(d, visitadas):
    """Distancia mínima de un ciclo casa(0) -> tiendas visitadas -> casa, por enumeración."""
    visitadas = list(visitadas)
    if not visitadas:
        return 0.0, [0]
    mejor, ruta = float("inf"), None
    for perm in permutations(visitadas):
        r = (0,) + perm + (0,)
        dist = sum(d[r[a]][r[a + 1]] for a in range(len(r) - 1))
        if dist < mejor - 1e-12:
            mejor, ruta = dist, list(r)
    return mejor, ruta


# ---------------------------------------------------------------------------
# Modelo anterior
# ---------------------------------------------------------------------------
def verificar_anterior(inst, sol, compras="continuas", reserva_complemento="poster",
                       corregir_fugas=False) -> Reporte:
    rep = Reporte()
    ch = _Chequeo(rep)
    get = _lector(sol)
    a = inst.anterior
    nI, dias = len(inst.ingredientes), inst.dias
    P = [i for i in range(nI) if inst.es_proteina[i]]
    NP = [i for i in range(nI) if not inst.es_proteina[i]]
    K = range(1, dias + 1)
    dem_p = inst.N * sum(inst.D[l] * inst.G_prot[l] for l in range(3))
    dem_c = inst.N * sum(inst.D[l] * inst.G_comp[l] for l in range(3))
    nU = len(a.recetas)

    # Naturaleza de variables
    for (i, j), x in sol.get("X", {}).items():
        ch.ge(x, 0, f"X[{i},{j}] >= 0")
        if compras == "enteras":
            ch.entero(x, f"X[{i},{j}]")
    for grp in ("Bp", "Bc"):
        for key, x in sol.get(grp, {}).items():
            ch.binaria(x, f"{grp}{key}")
    for grp in ("Y", "W", "Sini", "S", "T", "Camb", "Cref", "Ctot"):
        for key, x in sol.get(grp, {}).items():
            ch.ge(x, 0, f"{grp}{key} >= 0")

    # Variables que no deben existir fuera de P_c / U_c
    for (i, k, c), x in sol.get("Y", {}).items():
        if i not in a.P_c[c]:
            ch.le(x, 0, f"Y[{i},{k},{c}] fuera de P_c")
    for (u, k, c), x in sol.get("W", {}).items():
        if u not in a.U_c[c]:
            ch.le(x, 0, f"W[{u},{k},{c}] fuera de U_c")

    def Sp(i, j, k):
        return get("Sini", i, j) if k == 1 else get("S", i, j, k - 1)

    for i in range(nI):
        ch.eq(sum(get("Sini", i, j) for j in range(3)), inst.R[i], f"[2] inicial {i}")
        for k in K:
            comp = {j: (get("X", i, j) * a.gramos_unidad[i] if k == 1 else 0.0) for j in range(3)}
            ch.eq(get("S", i, CONG, k), Sp(i, CONG, k) + comp[CONG] - get("T", i, k), f"[3/6] cong {i},{k}")
            ch.eq(get("S", i, REF, k), Sp(i, REF, k) + comp[REF] + (get("T", i, k - 1) if k > 1 else 0)
                  - get("Cref", i, k), f"[4/7] ref {i},{k}")
            ch.eq(get("S", i, AMB, k), Sp(i, AMB, k) + comp[AMB] - get("Camb", i, k), f"[5/8] amb {i},{k}")
            ch.eq(get("Ctot", i, k), get("Camb", i, k) + get("Cref", i, k), f"[9] {i},{k}")
    for j in range(3):
        for k in K:
            ch.le(sum(get("S", i, j, k) / 1000 * (inst.V[i] * 1000) for i in range(nI)), inst.A[j],
                  f"[10] capacidad {j},{k}")

    # Menú: se usan los gramos para saber qué se sirve realmente
    for k in K:
        for c in range(3):
            ch.eq(sum(get("Bp", i, k, c) for i in a.P_c[c]), 1, f"[15] una proteína {k},{c}")
            ch.eq(sum(get("Bc", u, k, c) for u in a.U_c[c]), 1, f"[16] un complemento {k},{c}")
            ch.ge(sum(get("Y", i, k, c) for i in a.P_c[c]), dem_p, f"[21] demanda proteína {k},{c}")
            ch.ge(sum(get("W", u, k, c) for u in a.U_c[c]), 2 * dem_c, f"[22] demanda complemento {k},{c}")
            for i in a.P_c[c]:
                y = get("Y", i, k, c)
                if y > 1e-6 and get("Bp", i, k, c) < 0.5:
                    rep.violaciones.append(f"[11] Y[{i},{k},{c}]={y:.4g} con Bp=0")
                if y >= 0.99 * a.M:
                    rep.advertencias.append(f"[11] Y[{i},{k},{c}] toca la gran M")
                ch.ge(y, a.req_prot[c] * get("Bp", i, k, c), f"[23] mínimo proteína {i},{k},{c}")
            for u in a.U_c[c]:
                wv = get("W", u, k, c)
                if wv > 1e-6 and get("Bc", u, k, c) < 0.5:
                    rep.violaciones.append(f"[12] W[{u},{k},{c}]={wv:.4g} con Bc=0")
                if wv >= 0.99 * a.M:
                    rep.advertencias.append(f"[12] W[{u},{k},{c}] toca la gran M")
            if k < dias:
                for i in a.P_c[c]:
                    ch.le(get("Bp", i, k, c) + get("Bp", i, k + 1, c), 1, f"[13] repetición proteína {i},{k},{c}")
                for u in a.U_c[c]:
                    ch.le(get("Bc", u, k, c) + get("Bc", u, k + 1, c), 1, f"[14] repetición receta {u},{k},{c}")
        for i in P:
            ch.le(sum(get("Bp", i, k, c) for c in range(3)), 1, f"[17] proteína una vez al día {i},{k}")
            ch.eq(get("Ctot", i, k), sum(get("Y", i, k, c) for c in range(3)), f"[19] consumo proteína {i},{k}")
        for u in range(nU):
            ch.le(sum(get("Bc", u, k, c) for c in range(3)), 1, f"[18] receta una vez al día {u},{k}")
        for i in NP:
            ch.eq(get("Ctot", i, k), sum(a.E[i][u] * get("W", u, k, c) for u in range(nU) for c in range(3)),
                  f"[20] consumo complemento {i},{k}")
    for i in a.obligatorias:
        ch.ge(sum(get("Bp", i, k, a.comida_obligatoria) for k in K), 1, f"[24-25] obligatoria {i}")

    ch.ge(sum(get("S", i, j, dias) for i in P for j in range(3)), inst.alpha * dem_p, "[26] reserva proteína")
    factor = sum(a.E[i][u] for i in NP for u in range(nU)) if reserva_complemento == "poster" else 1.0
    ch.ge(sum(get("S", i, j, dias) for i in NP for j in range(3)), inst.alpha * factor * 2 * dem_c,
          "[27] reserva complemento")

    # Caducidad: fórmula del póster y simulación PEPS
    for i in range(nI):
        for k in K:
            if k >= inst.H[i][AMB]:
                ch.le(get("S", i, AMB, k), 0, f"[28] caducidad ambiente {i},{k}")
            if k >= inst.H[i][CONG]:
                ch.le(get("S", i, CONG, k), 0, f"[29] caducidad congelador {i},{k}")
        for j in range(3):
            ent = {k: 0.0 for k in K}
            sal = {k: 0.0 for k in K}
            ent[1] += get("Sini", i, j) + get("X", i, j) * a.gramos_unidad[i]
            for k in K:
                if j == REF and k > 1:
                    ent[k] += get("T", i, k - 1)
                sal[k] = {AMB: get("Camb", i, k), REF: get("Cref", i, k), CONG: get("T", i, k)}[j]
            simular_peps(inst.H[i][j], dias, ent, sal, f"{inst.ingredientes[i]}/{inst.almacenes[j]}", rep)
        if get("T", i, dias) > 1e-3:
            rep.advertencias.append(f"Se descongelan {get('T', i, dias):.4g} g de {inst.ingredientes[i]} el último "
                                    f"día y salen del modelo (no llegan a ningún almacén)")

    if corregir_fugas:
        _chequear_fugas(inst, get, ch, lambda i, j: get("X", i, j) + get("Sini", i, j))
    rep.objetivos["costo"] = sum(a.costo[i] * get("X", i, j) for i in range(nI) for j in range(3))
    return rep


# ---------------------------------------------------------------------------
# Modelo nuevo
# ---------------------------------------------------------------------------
def _chequear_fugas(inst, get, ch, entra):
    """[31]-[32]: entra(i, j) devuelve los gramos que entran por compra/inicial al almacén j."""
    for i in range(len(inst.ingredientes)):
        ch.le(get("T", i, inst.dias), 0, f"[31] descongelado último día {i}")
        for j in range(3):
            if inst.H[i][j] == 0:
                ch.le(entra(i, j), 0, f"[32] entra a almacén {j} con H=0, ingrediente {i}")


def verificar_nuevo(inst, sol, corregir_fugas=True) -> Reporte:
    rep = Reporte()
    ch = _Chequeo(rep)
    get = _lector(sol)
    n = inst.nuevo
    nI, dias = len(inst.ingredientes), inst.dias
    P = [i for i in range(nI) if inst.es_proteina[i]]
    NP = [i for i in range(nI) if not inst.es_proteina[i]]
    K = range(1, dias + 1)
    nU, nM = len(n.recetas), len(n.productos)
    nodos = range(len(n.tiendas))
    tiendas = range(1, len(n.tiendas))
    L = range(3)

    # Naturaleza de variables
    for key, x in sol.get("X", {}).items():
        ch.ge(x, 0, f"X{key} >= 0")
        ch.entero(x, f"X{key}")
    for grp in ("B", "Bp", "theta", "gamma", "w"):
        for key, x in sol.get(grp, {}).items():
            ch.binaria(x, f"{grp}{key}")
    for grp in ("Y", "Q", "Sini", "S", "T", "Camb", "Cref", "Ctot", "pi"):
        for key, x in sol.get(grp, {}).items():
            ch.ge(x, 0, f"{grp}{key} >= 0")

    def Sp(i, j, k):
        return get("Sini", i, j) if k == 1 else get("S", i, j, k - 1)

    # [3]-[8]
    for i in range(nI):
        ch.eq(sum(get("Sini", i, j) for j in range(3)), inst.R[i], f"[3] inicial {i}")
        for k in K:
            ch.eq(get("S", i, CONG, k), Sp(i, CONG, k) + get("Q", i, CONG, k) - get("T", i, k), f"[5] cong {i},{k}")
            ch.eq(get("S", i, REF, k), Sp(i, REF, k) + get("Q", i, REF, k) + (get("T", i, k - 1) if k > 1 else 0)
                  - get("Cref", i, k), f"[6] ref {i},{k}")
            ch.eq(get("S", i, AMB, k), Sp(i, AMB, k) + get("Q", i, AMB, k) - get("Camb", i, k), f"[7] amb {i},{k}")
            ch.eq(get("Ctot", i, k), get("Camb", i, k) + get("Cref", i, k), f"[8] {i},{k}")
    # [9]
    for j in range(3):
        for k in K:
            ch.le(sum(inst.V[i] * get("S", i, j, k) for i in range(nI)), inst.A[j], f"[9] capacidad {j},{k}")
    # [10] fórmula + PEPS
    for i in range(nI):
        for j in range(3):
            H = inst.H[i][j]
            ent = {}
            for k in K:
                ent[k] = get("Q", i, j, k) + (get("T", i, k - 1) if (j == REF and k > 1) else 0) + \
                    (get("Sini", i, j) if k == 1 else 0)
            for k in K:
                ventana = sum(ent[t] for t in range(max(1, k - H + 2), k + 1))
                ch.le(get("S", i, j, k), ventana, f"[10] caducidad {i},{j},{k}")
            sal = {k: {AMB: get("Camb", i, k), REF: get("Cref", i, k), CONG: get("T", i, k)}[j] for k in K}
            simular_peps(H, dias, ent, sal, f"{inst.ingredientes[i]}/{inst.almacenes[j]}", rep)
        if get("T", i, dias) > 1e-3:
            rep.advertencias.append(f"Se descongelan {get('T', i, dias):.4g} g de {inst.ingredientes[i]} el último "
                                    f"día y salen del modelo (no llegan a ningún almacén)")

    # [11]-[14] compras
    vol = [sum(n.G_im[i][m] * inst.V[i] for i in range(nI)) for m in range(nM)]
    for i in range(nI):
        for k in K:
            ch.eq(sum(get("Q", i, j, k) for j in range(3)),
                  sum(n.G_im[i][m] * get("X", m, s, k) for m in range(nM) for s in tiendas), f"[11] {i},{k}")
    for (m, s, k), x in sol.get("X", {}).items():
        if x > 1e-6:
            if not n.disponible[m][s]:
                rep.violaciones.append(f"[12] se compra {n.productos[m]} en {n.tiendas[s]} donde no está disponible")
            if get("gamma", s, k) < 0.5:
                rep.violaciones.append(f"[12] se compra en {n.tiendas[s]} el día {k} sin visitarla")
    for k in K:
        for s in tiendas:
            ch.le(get("gamma", s, k), get("theta", k), f"[13] {s},{k}")
        ch.le(sum(vol[m] * get("X", m, s, k) for m in range(nM) for s in tiendas), n.kappa * get("theta", k),
              f"[14] vehículo día {k}")

    # [15]-[21] recetas
    for (u, k, c), y in sol.get("Y", {}).items():
        if u not in n.U_c[c] and y > 1e-6:
            rep.violaciones.append(f"[16] receta {u} servida en comida {c} sin estar permitida")
        if y > 1e-6 and get("B", u, k, c) < 0.5:
            rep.violaciones.append(f"[15] Y[{u},{k},{c}]={y:.4g} con B=0")
        if y <= 1e-6 and get("B", u, k, c) > 0.5:
            rep.advertencias.append(f"Receta {n.recetas[u]} activada sin prepararse (día {k}, comida {c})")
    for k in K:
        for u in range(nU):
            ch.le(sum(get("B", u, k, c) for c in range(3)), 1, f"[18] receta una vez al día {u},{k}")
            if k < dias:
                for c in range(3):
                    ch.le(get("B", u, k, c) + get("B", u, k + 1, c), 1, f"[17] repetición receta {u},{k},{c}")
        for i in range(nI):
            ch.eq(get("Ctot", i, k), sum(n.E[i][u] * get("Y", u, k, c) for u in range(nU) for c in range(3)),
                  f"[21] consumo {i},{k}")
    # Proteínas servidas realmente (a partir de gramos), con [19]-[20]
    servida = {}
    for k in K:
        for c in range(3):
            for i in P:
                g = sum(n.E[i][u] * get("Y", u, k, c) for u in range(nU))
                servida[i, k, c] = g > 1e-3
                if servida[i, k, c] and get("Bp", i, k, c) < 0.5:
                    rep.violaciones.append(f"[19] proteína {i} servida en {k},{c} con Bp=0")
    for i in P:
        for c in range(3):
            for k in range(1, dias):
                if servida[i, k, c] and servida[i, k + 1, c]:
                    rep.violaciones.append(f"[20] {inst.ingredientes[i]} se repite en comida {c} días {k} y {k + 1}")

    # [22]-[23] demanda
    for c in range(3):
        base = n.req[c] * inst.N
        pmin = base * sum(inst.D[l] * (1 - n.delta_prot[l]) * inst.G_prot[l] for l in L)
        pmax = base * sum(inst.D[l] * (1 + n.delta_prot[l]) * inst.G_prot[l] for l in L)
        cmin = base * sum(inst.D[l] * (1 - n.delta_comp[l]) * inst.G_comp[l] for l in L)
        cmax = base * sum(inst.D[l] * (1 + n.delta_comp[l]) * inst.G_comp[l] for l in L)
        for k in K:
            gp = sum(n.E[i][u] * get("Y", u, k, c) for u in range(nU) for i in P)
            gc = sum(n.E[i][u] * get("Y", u, k, c) for u in range(nU) for i in NP)
            ch.ge(gp, pmin, f"[22] proteína mínima {k},{c}")
            ch.le(gp, pmax, f"[22] proteína máxima {k},{c}")
            ch.ge(gc, cmin, f"[23] complemento mínimo {k},{c}")
            ch.le(gc, cmax, f"[23] complemento máximo {k},{c}")

    # [24]-[25] reserva
    a, N = inst.alpha, inst.N
    sp = sum(get("S", i, j, dias) for i in P for j in range(3))
    sc = sum(get("S", i, j, dias) for i in NP for j in range(3))
    ch.ge(sp, a * N * sum(inst.D[l] * inst.G_prot[l] for l in L), "[24] reserva proteína mínima")
    ch.le(sp, a * N * sum(inst.D[l] * (1 + n.delta_prot[l]) * inst.G_prot[l] for l in L), "[24] reserva proteína máxima")
    ch.ge(sc, a * N * sum(inst.D[l] * inst.G_comp[l] for l in L), "[25] reserva complemento mínima")
    ch.le(sc, a * N * sum(inst.D[l] * (1 + n.delta_comp[l]) * inst.G_comp[l] for l in L), "[25] reserva complemento máxima")

    # [26]-[30] ruteo: grados y reconstrucción del ciclo
    for k in K:
        arcos = {(x, y) for x in nodos for y in nodos if x != y and get("w", x, y, k) > 0.5}
        visit = {s for s in tiendas if get("gamma", s, k) > 0.5}
        for s in tiendas:
            ch.eq(sum(1 for (x, y) in arcos if x == s), get("gamma", s, k), f"[26] salida {s},{k}")
            ch.eq(sum(1 for (x, y) in arcos if y == s), get("gamma", s, k), f"[27] entrada {s},{k}")
        ch.eq(sum(1 for (x, y) in arcos if x == 0), get("theta", k), f"[28] sale de casa {k}")
        ch.eq(sum(1 for (x, y) in arcos if y == 0), get("theta", k), f"[28] llega a casa {k}")
        ruta = []
        if get("theta", k) > 0.5:
            sig = {x: y for (x, y) in arcos}
            actual, pasos = 0, 0
            ruta = [0]
            while True:
                actual = sig.get(actual)
                pasos += 1
                if actual is None or pasos > len(nodos) + 1:
                    rep.violaciones.append(f"Ruta del día {k} no regresa a casa")
                    break
                ruta.append(actual)
                if actual == 0:
                    break
            if set(ruta) - {0} != visit:
                rep.violaciones.append(f"Subtour el día {k}: la ruta desde casa {ruta} no cubre las tiendas "
                                       f"visitadas {sorted(visit)}")
        elif arcos:
            rep.violaciones.append(f"Arcos usados el día {k} sin viaje")
        rep.rutas[k] = ruta
        if ruta and len(visit) <= 8:
            d_ruta = sum(n.d[ruta[a]][ruta[a + 1]] for a in range(len(ruta) - 1))
            d_min, r_min = tsp_fuerza_bruta(n.d, visit)
            if d_ruta > d_min + 1e-6:
                rep.advertencias.append(f"Ruta del día {k} {ruta} mide {d_ruta:.3f} km; la más corta para esas "
                                        f"tiendas es {r_min} con {d_min:.3f} km")
        for s in tiendas:
            for s2 in tiendas:
                if s != s2:
                    ch.le(get("pi", s, k) - get("pi", s2, k) + len(tiendas) * get("w", s, s2, k),
                          len(tiendas) - 1, f"[29] MTZ {s},{s2},{k}")

    if corregir_fugas:
        _chequear_fugas(inst, get, ch, lambda i, j: get("Sini", i, j) + sum(get("Q", i, j, k) for k in K))
    costo = sum(n.precio[m][s] * get("X", m, s, k) for m in range(nM) for s in tiendas for k in K)
    activas = sum(get("B", u, k, c) for u in range(nU) for k in K for c in range(3))
    dist = sum(n.d[x][y] * get("w", x, y, k) for x in nodos for y in nodos if x != y for k in K)
    viajes = sum(get("theta", k) for k in K)
    rep.objetivos = dict(costo_compra=costo, recetas_activas=activas, distancia=dist, viajes=viajes,
                         Z1=costo + n.beta * activas, Z2=dist + n.F * viajes)
    return rep
