"""Generador de instancias para los modelos de menús (anterior y nuevo con ruteo).

Convenciones de índices (iguales en todo el paquete):
  - Ingredientes i = 0..|I|-1. Proteínas P = {i : es_proteina[i]}.
  - Almacenamiento j: AMB=0 (ambiente), REF=1 (refrigerador), CONG=2 (congelador).
    En el documento LaTeX son 1, 2, 3 respectivamente.
  - Días k = 1..|K| (base 1, porque el día 0 representa el inventario inicial).
  - Comidas c = 0 (desayuno), 1 (comida), 2 (cena).
  - Porciones l = 0 (pequeña), 1 (mediana), 2 (grande).
  - Nodos de la red: 0 = casa, 1..|S| = tiendas. Las listas indexadas por nodo
    (precio[m][s], disponible[m][s]) tienen longitud |S|+1 y la posición 0 no se usa.

Unidades:
  - Inventarios, consumos y recetas en gramos.
  - V[i] en litros por gramo (L/g). El póster usa S/1000 * V con V en L/kg;
    es la misma cantidad física.
  - A[j] y kappa en litros. Distancias en km. Precios en MXN.
"""
from __future__ import annotations

import json
import math
import random
from dataclasses import asdict, dataclass, field

AMB, REF, CONG = 0, 1, 2
ALMACENES = ["ambiente", "refrigerador", "congelador"]
COMIDAS = ["desayuno", "comida", "cena"]
PORCIONES = ["pequeña", "mediana", "grande"]

# Catálogo por clase de ingrediente.
# H = (vida útil ambiente, refrigerador, congelador) en días; 0 = no se puede guardar ahí de un día a otro.
CLASES = {
    "carne":     dict(prot=True,  H=(0, 3, 90),     V=0.0011, precio_kg=(95, 180),  paquetes=(500, 1000)),
    "pescado":   dict(prot=True,  H=(0, 2, 90),     V=0.0012, precio_kg=(100, 170), paquetes=(500, 1000)),
    "huevo":     dict(prot=True,  H=(14, 28, 0),    V=0.0022, precio_kg=(40, 55),   paquetes=(360, 1080)),
    "lata":      dict(prot=True,  H=(365, 365, 0),  V=0.0012, precio_kg=(150, 220), paquetes=(140, 420)),
    "grano":     dict(prot=False, H=(180, 0, 0),    V=0.0013, precio_kg=(20, 45),   paquetes=(500, 1000)),
    "tuberculo": dict(prot=False, H=(20, 30, 0),    V=0.0015, precio_kg=(18, 30),   paquetes=(1000, 2000)),
    "verdura":   dict(prot=False, H=(4, 7, 0),      V=0.0020, precio_kg=(15, 40),   paquetes=(500, 1000)),
    "tortilla":  dict(prot=False, H=(2, 5, 30),     V=0.0025, precio_kg=(20, 28),   paquetes=(500, 1000)),
}

PROTEINAS_ORDEN = [("pollo", "carne"), ("res", "carne"), ("mojarra", "pescado"), ("huevo", "huevo"),
                   ("cerdo", "carne"), ("atun", "lata"), ("pavo", "carne"), ("tilapia", "pescado")]
COMPLEMENTOS_ORDEN = [("arroz", "grano"), ("frijol", "grano"), ("pasta", "grano"), ("tortilla", "tortilla"),
                      ("papa", "tuberculo"), ("zanahoria", "verdura"), ("calabacita", "verdura"),
                      ("jitomate", "verdura"), ("lenteja", "grano"), ("cebolla", "verdura"),
                      ("avena", "grano"), ("chayote", "verdura"), ("camote", "tuberculo"),
                      ("garbanzo", "grano"), ("pan", "tortilla"), ("ejote", "verdura")]


@dataclass
class DatosAnterior:
    """Datos exclusivos del modelo del póster (compra única el día 1, un producto por ingrediente)."""
    costo: list[float]                 # C_i  precio por unidad de compra del producto i
    gramos_unidad: list[float]         # G_i  gramos por unidad de compra
    recetas: list[str]                 # recetas de complemento U
    E: list[list[float]]               # E[i][u], sólo i no proteína; sum_i E[i][u] = 1
    U_c: list[list[int]]               # recetas de complemento permitidas por comida
    P_c: list[list[int]]               # proteínas permitidas por comida
    req_prot: list[float]              # Req^Prot_c (gramos mínimos de la proteína elegida)
    obligatorias: list[int]            # proteínas que deben servirse al menos una vez en la comida (res, mojarra)
    comida_obligatoria: int            # índice c de la "comida" (1)
    M: float                           # gran M


@dataclass
class DatosNuevo:
    """Datos exclusivos del modelo nuevo con ruteo."""
    recetas: list[str]
    E: list[list[float]]               # E[i][u] para todo i; sum_i E[i][u] = 1
    U_c: list[list[int]]
    req: list[float]                   # Req_c (factor por comida)
    delta_prot: list[float]            # delta_l^Prot
    delta_comp: list[float]            # delta_l^Comp
    productos: list[str]
    G_im: list[list[float]]            # G[i][m]
    tiendas: list[str]                 # nombres de nodos 0..|S| (0 = casa)
    coords: list[tuple[float, float]]  # coordenadas de nodos 0..|S| en km
    d: list[list[float]]               # d[s][s'] para s, s' en 0..|S|
    precio: list[list[float]]          # precio[m][s], s en 0..|S| (posición 0 sin uso)
    disponible: list[list[int]]        # sigma[m][s] en {0,1}
    kappa: float                       # capacidad del vehículo [L]
    F: float                           # penalización por viaje [km equivalentes]
    beta: float                        # penalización por receta activada [MXN]
    c_km: float                        # MXN por km (para ponderar Z2)


@dataclass
class Instancia:
    semilla: int
    dias: int
    N: int
    alpha: float
    ingredientes: list[str]
    clase: list[str]
    es_proteina: list[bool]
    H: list[list[int]]                 # H[i][j]
    V: list[float]                     # L/g
    R: list[float]                     # g en bodega al inicio
    A: list[float]                     # L por almacén
    D: list[float]
    G_prot: list[float]
    G_comp: list[float]
    anterior: DatosAnterior
    nuevo: DatosNuevo
    comidas: list[str] = field(default_factory=lambda: list(COMIDAS))
    porciones: list[str] = field(default_factory=lambda: list(PORCIONES))
    almacenes: list[str] = field(default_factory=lambda: list(ALMACENES))

    # ---- conjuntos derivados -------------------------------------------------
    @property
    def I(self):
        return range(len(self.ingredientes))

    @property
    def P(self):
        return [i for i in self.I if self.es_proteina[i]]

    @property
    def NP(self):
        return [i for i in self.I if not self.es_proteina[i]]

    @property
    def K(self):
        return range(1, self.dias + 1)

    @property
    def tiendas_S(self):
        return range(1, len(self.nuevo.tiendas))

    @property
    def nodos(self):
        return range(len(self.nuevo.tiendas))

    def volumen_producto(self, m: int) -> float:
        """nu_m = sum_i G_im V_i  [L por unidad]."""
        return sum(self.nuevo.G_im[i][m] * self.V[i] for i in self.I)

    # ---- serialización -------------------------------------------------------
    def a_json(self, ruta: str) -> None:
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, ensure_ascii=False, indent=1)

    @staticmethod
    def de_json(ruta: str) -> "Instancia":
        with open(ruta, encoding="utf-8") as f:
            d = json.load(f)
        d["anterior"] = DatosAnterior(**d["anterior"])
        d["nuevo"] = DatosNuevo(**d["nuevo"])
        d["nuevo"].coords = [tuple(c) for c in d["nuevo"].coords]
        return Instancia(**d)


# ---------------------------------------------------------------------------
# Generador
# ---------------------------------------------------------------------------
def _nombres(orden, n):
    """Toma los primeros n del catálogo; si se piden más, repite con sufijo."""
    out = []
    for t in range(n):
        nom, cl = orden[t % len(orden)]
        rep = t // len(orden)
        out.append((nom if rep == 0 else f"{nom}_{rep + 1}", cl))
    return out


def _proporciones(rng, n, minimo=0.15):
    """n proporciones que suman exactamente 1, cada una >= minimo, redondeadas a 2 decimales."""
    while True:
        w = [rng.random() for _ in range(n)]
        s = sum(w)
        p = [round(x / s, 2) for x in w]
        p[-1] = round(1 - sum(p[:-1]), 2)
        if min(p) >= minimo:
            return p


def generar_instancia(
    semilla: int = 0,
    n_proteinas: int = 6,
    n_complementos: int = 10,
    n_tiendas: int = 4,
    dias: int = 7,
    N: int = 80,
    alpha: float = 0.15,
    recetas_extra_anterior: int = 4,
    recetas_comp_nuevo: int = 8,
    presentaciones_por_ingrediente: int = 2,
    prob_disponible: float = 0.75,
    holgura_almacen: tuple[float, float, float] = (1.0, 0.4, 0.6),
    kappa: float = 250.0,
    F: float = 10.0,
    beta: float = 30.0,
    c_km: float = 8.0,
    lado_km: float = 8.0,
) -> Instancia:
    """Genera una instancia aleatoria reproducible.

    Garantías de construcción (para evitar instancias infactibles por diseño):
      * Cada comida tiene >= 3 proteínas permitidas (modelo anterior) y >= 2 proteínas
        distintas en sus recetas de plato fuerte (modelo nuevo), para poder alternar.
      * Cada comida tiene 2 recetas de complemento exclusivas hechas sólo de ingredientes
        de larga vida (granos/tubérculos), porque en el modelo anterior todo se compra el día 1.
      * Cada producto está disponible en al menos una tienda y cabe en el vehículo.
    """
    if n_proteinas < 5:
        raise ValueError("n_proteinas >= 5 para poder alternar proteínas sin repetir en el día")
    if n_complementos < 6:
        raise ValueError("n_complementos >= 6")
    rng = random.Random(semilla)

    prot = _nombres(PROTEINAS_ORDEN, n_proteinas)
    comp = _nombres(COMPLEMENTOS_ORDEN, n_complementos)
    lista = prot + comp
    ingredientes = [n for n, _ in lista]
    clase = [c for _, c in lista]
    es_proteina = [CLASES[c]["prot"] for c in clase]
    nI = len(lista)
    P = [i for i in range(nI) if es_proteina[i]]
    NP = [i for i in range(nI) if not es_proteina[i]]

    # Vida útil con ligera variación en perecederos (0 se queda en 0).
    H = []
    for c in clase:
        h = list(CLASES[c]["H"])
        for j in range(3):
            if 0 < h[j] <= 7:
                h[j] = max(1, h[j] + rng.choice([-1, 0, 1]))
        H.append(h)
    V = [CLASES[c]["V"] * rng.uniform(0.9, 1.1) for c in clase]
    V = [round(v, 6) for v in V]

    # Inventario inicial sólo en productos de larga vida (evita suponer frescura de perecederos).
    R = [float(rng.choice([0, 500, 1000, 2000])) if CLASES[c]["H"][AMB] >= 30 else 0.0 for c in clase]

    D = [0.2, 0.5, 0.3]
    G_prot = [80.0, 120.0, 160.0]
    G_comp = [100.0, 150.0, 200.0]
    dem_p = N * sum(D[l] * G_prot[l] for l in range(3))
    dem_c = N * sum(D[l] * G_comp[l] for l in range(3))

    # Capacidad: proporcional al volumen semanal del modelo anterior (todo se compra el día 1).
    gramos_semana = dias * 3 * (dem_p + 2 * dem_c)
    v_medio = sum(V) / nI
    A = [round(holgura_almacen[j] * gramos_semana * v_medio, 1) for j in range(3)]

    # ------------------------------------------------------------------ anterior
    precio_kg = [rng.uniform(*CLASES[c]["precio_kg"]) for c in clase]
    gramos_unidad = [float(CLASES[c]["paquetes"][1]) for c in clase]
    costo = [round(precio_kg[i] * gramos_unidad[i] / 1000, 2) for i in range(nI)]

    # Proteínas por comida
    P_c = [[], [], []]
    for i in P:
        cl = clase[i]
        if cl == "huevo":
            comidas = [0, 2]
        elif cl == "lata":
            comidas = [0, 1, 2]
        else:
            comidas = [1] + ([rng.choice([0, 2])] if rng.random() < 0.6 else [])
        for c in comidas:
            P_c[c].append(i)
    for c in range(3):
        while len(P_c[c]) < 3:
            cand = [i for i in P if i not in P_c[c]]
            P_c[c].append(rng.choice(cand))
        P_c[c].sort()
    obligatorias = [ingredientes.index(n) for n in ("res", "mojarra") if n in ingredientes]
    for i in obligatorias:
        if i not in P_c[1]:
            P_c[1].append(i)
            P_c[1].sort()

    larga_vida = [i for i in NP if H[i][AMB] >= dias]
    perecederos = [i for i in NP if i not in larga_vida]
    if len(larga_vida) < 2:
        raise ValueError("Se requieren al menos 2 complementos de larga vida")

    rec_ant, E_ant_cols, U_c_ant = [], [], [[], [], []]

    def nueva_receta_ant(nombre, ings, comidas):
        props = _proporciones(rng, len(ings))
        col = [0.0] * nI
        for i, p in zip(ings, props):
            col[i] = p
        u = len(rec_ant)
        rec_ant.append(nombre)
        E_ant_cols.append(col)
        for c in comidas:
            U_c_ant[c].append(u)

    for c in range(3):
        for r in range(2):
            ings = rng.sample(larga_vida, k=min(2, len(larga_vida)))
            nueva_receta_ant(f"base_{COMIDAS[c]}_{r + 1}", ings, [c])
    for r in range(recetas_extra_anterior):
        n_ing = rng.choice([2, 3])
        if perecederos:   # al menos un perecedero para que la receta dependa de la frescura
            p0 = rng.choice(perecederos)
            ings = [p0] + rng.sample([i for i in NP if i != p0], k=n_ing - 1)
        else:
            ings = rng.sample(NP, k=n_ing)
        nueva_receta_ant(f"comp_{r + 1}", ings, sorted(rng.sample(range(3), k=rng.choice([1, 2]))))
    E_ant = [[E_ant_cols[u][i] for u in range(len(rec_ant))] for i in range(nI)]

    req_prot = [0.5 * dem_p] * 3
    M_ant = 10.0 * gramos_semana

    anterior = DatosAnterior(costo=costo, gramos_unidad=gramos_unidad, recetas=rec_ant, E=E_ant,
                             U_c=U_c_ant, P_c=P_c, req_prot=req_prot, obligatorias=obligatorias,
                             comida_obligatoria=1, M=M_ant)

    # ------------------------------------------------------------------ nuevo
    rec_new, E_new_cols, U_c_new = [], [], [[], [], []]

    def nueva_receta_new(nombre, ings, props, comidas):
        col = [0.0] * nI
        for i, p in zip(ings, props):
            col[i] = p
        u = len(rec_new)
        rec_new.append(nombre)
        E_new_cols.append(col)
        for c in comidas:
            U_c_new[c].append(u)

    # Platos fuertes: cada proteína con 1 o 2 recetas; participación de proteína en [0.5, 0.8]
    # (debe ser > ~0.4 para poder cumplir la demanda de proteína sin exceder la de complemento).
    for i in P:
        comidas_i = [c for c in range(3) if i in P_c[c]]
        for r in range(rng.choice([1, 2])):
            s = round(rng.uniform(0.5, 0.8), 2)
            acomp = rng.sample(NP, k=rng.choice([1, 2]))
            resto = _proporciones(rng, len(acomp), minimo=0.2)
            props = [s] + [round((1 - s) * x, 2) for x in resto]
            props[-1] = round(1 - sum(props[:-1]), 2)
            nueva_receta_new(f"{ingredientes[i]}_{r + 1}", [i] + acomp, props, comidas_i)
    # Garantía: >= 2 proteínas distintas y >= 3 platos fuertes por comida
    for c in range(3):
        def prot_de(u):
            return {i for i in P if E_new_cols[u][i] > 0}
        while len(set().union(*[prot_de(u) for u in U_c_new[c]]) if U_c_new[c] else set()) < 2 \
                or len(U_c_new[c]) < 3:
            cand = [u for u in range(len(rec_new)) if u not in U_c_new[c]]
            U_c_new[c].append(rng.choice(cand))
    # Complementos
    for r in range(recetas_comp_nuevo):
        ings = rng.sample(NP, k=rng.choice([2, 3]))
        nueva_receta_new(f"guarnicion_{r + 1}", ings, _proporciones(rng, len(ings)),
                         sorted(rng.sample(range(3), k=rng.choice([1, 2]))))
    for c in range(3):
        comps = [u for u in U_c_new[c] if all(E_new_cols[u][i] == 0 for i in P)]
        while len(comps) < 3:
            cand = [u for u in range(len(rec_new)) if all(E_new_cols[u][i] == 0 for i in P)
                    and u not in U_c_new[c]]
            u = rng.choice(cand)
            U_c_new[c].append(u)
            comps.append(u)
    for c in range(3):
        U_c_new[c] = sorted(set(U_c_new[c]))
    E_new = [[E_new_cols[u][i] for u in range(len(rec_new))] for i in range(nI)]

    # Productos: presentaciones por ingrediente
    productos, G_cols, pkg_precio_kg = [], [], []
    for i in range(nI):
        paq = CLASES[clase[i]]["paquetes"]
        for g in paq[:presentaciones_por_ingrediente]:
            col = [0.0] * nI
            col[i] = float(g)
            productos.append(f"{ingredientes[i]}_{g}g")
            G_cols.append(col)
            descuento = 0.95 if g == max(paq) else 1.0
            pkg_precio_kg.append(precio_kg[i] * descuento)
    nM = len(productos)
    G_im = [[G_cols[m][i] for m in range(nM)] for i in range(nI)]

    tiendas = ["casa"] + [f"tienda_{s}" for s in range(1, n_tiendas + 1)]
    coords = [(0.0, 0.0)] + [(round(rng.uniform(-lado_km, lado_km), 2), round(rng.uniform(-lado_km, lado_km), 2))
                             for _ in range(n_tiendas)]
    nodos = len(tiendas)
    d = [[round(1.25 * math.dist(coords[a], coords[b]), 3) if a != b else 0.0 for b in range(nodos)]
         for a in range(nodos)]
    factor_tienda = [1.0] + [rng.uniform(0.9, 1.15) for _ in range(n_tiendas)]
    disponible = [[0] * nodos for _ in range(nM)]
    precio = [[0.0] * nodos for _ in range(nM)]
    for m in range(nM):
        for s in range(1, nodos):
            disponible[m][s] = 1 if rng.random() < prob_disponible else 0
        if not any(disponible[m][1:]):
            disponible[m][rng.randrange(1, nodos)] = 1
        g = sum(G_cols[m])
        for s in range(1, nodos):
            precio[m][s] = round(pkg_precio_kg[m] * g / 1000 * factor_tienda[s] * rng.uniform(0.95, 1.05), 2)

    req = [0.5, 1.0, 0.5]
    delta_prot = [0.05, 0.10, 0.15]
    delta_comp = [0.10, 0.15, 0.20]

    inst_tmp_vol = max(sum(G_cols[m][i] * V[i] for i in range(nI)) for m in range(nM))
    if inst_tmp_vol > kappa:
        raise ValueError("Hay un producto que no cabe en el vehículo; aumente kappa")

    nuevo = DatosNuevo(recetas=rec_new, E=E_new, U_c=U_c_new, req=req, delta_prot=delta_prot,
                       delta_comp=delta_comp, productos=productos, G_im=G_im, tiendas=tiendas,
                       coords=coords, d=d, precio=precio, disponible=disponible, kappa=kappa,
                       F=F, beta=beta, c_km=c_km)

    return Instancia(semilla=semilla, dias=dias, N=N, alpha=alpha, ingredientes=ingredientes,
                     clase=clase, es_proteina=es_proteina, H=H, V=V, R=R, A=A, D=D,
                     G_prot=G_prot, G_comp=G_comp, anterior=anterior, nuevo=nuevo)
