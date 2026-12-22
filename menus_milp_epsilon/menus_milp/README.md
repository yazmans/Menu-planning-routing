# menus_milp

Modelos MILP de planeación de menús con inventario perecedero:

| Modelo | Archivo | Descripción |
|---|---|---|
| `anterior_continuas` | `modelo_anterior.py` | Modelo del póster, compras continuas (ecuaciones 1–30) |
| `anterior_enteras` | `modelo_anterior.py` | Igual, pero con unidades de compra enteras |
| `nuevo` | `modelo_nuevo.py` | Modelo con compras diarias en varias tiendas y ruteo (documento `modelo_menus_ruteo.tex`) |

## Instalación

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Las versiones están fijas a propósito: **PuLP 4.x cambia la API** y este código no corre ahí.
Probado con Python 3.13 y PuLP 3.3.2.

## Uso rápido

```python
from menus_milp import generar_instancia, construir_modelo_nuevo, resolver, verificar_nuevo

inst = generar_instancia(semilla=0, n_tiendas=4, dias=7)
inst.a_json("instancia_0.json")              # para reutilizarla con el algoritmo genético

mod = construir_modelo_nuevo(inst, objetivo="ponderado", lam=0.5)
res = resolver(mod.prob, tiempo_limite=60)   # estado, objetivo, cota, gap
print(res.estado, res.objetivo, res.gap)

rep = verificar_nuevo(inst, mod.solucion())  # verificación independiente
print(rep.resumen(), rep.rutas, rep.objetivos)
```

Objetivos del modelo nuevo: `"ponderado"` (λ·Z1 + (1−λ)·c_km·Z2), `"z1"`, `"z2"` y
`"epsilon"` (min Z1 s.a. Z2 ≤ ε). Los dos últimos sirven para construir el frente de Pareto
de referencia contra el que se compara NSGA-II.

## Plan para la presentación (Windows)

1. Instalar: `pip install -r requirements.txt` (agrega matplotlib para la gráfica del frente).
2. Copiar a esta carpeta el `highs_corridas.csv` del experimento anterior.
3. Doble clic en `correr_experimentos.bat` (o correrlo desde la terminal en esta carpeta).
4. Al terminar (o cuando haga falta), `python -m menus_milp.reporte` arma `tablas_presentacion.tex`,
   `tablas_presentacion.md` y la gráfica `pareto_nivel1_inst0.png`.

El `.bat` corre en orden de prioridad y se puede interrumpir y reanudar. Antes de dejarlo corriendo:
laptop conectada, suspensión en "Nunca" y sin otros programas pesados abiertos.

## Experimento con HiGHS (varias instancias por nivel)

`menus_milp/experimento_highs.py` resuelve las instancias de la tabla con HiGHS. Cada nivel se
evalúa en varias instancias generadas con semillas distintas del generador (`--semillas-instancia`),
y el resumen promedia entre ellas.

| Instancia | Descripción | Modelos | Límite |
|---|---|---|---|
| `caso_real` | Modelo del notebook con los datos reales (una sola instancia) | base | 900 s |
| `nivel1` | 7 días, 15 proteínas + 15 complementos | base, extendido | 900 s |
| `nivel2` | 7 días, 25 + 25 ingredientes | base, extendido | 900 s |
| `nivel3` | 14 días, 50 + 50 ingredientes | base, extendido | 3600 s |
| `inter_14d_50i` | nivel 2 con 14 días | base, extendido | 3600 s |
| `inter_7d_100i` | nivel 3 con 7 días | base, extendido | 3600 s |

```bash
python -m menus_milp.experimento_highs --semillas-instancia 0 1 2 --importar highs_corridas.csv
python -m menus_milp.experimento_highs --instancias nivel1 nivel2 --semillas-instancia 0 1 2 3 4
```

* **Semilla de instancia 0 = la instancia de la tabla original.** Para ella se revisa que el modelo
  tenga exactamente las variables, enteras, binarias y restricciones de la tabla. Con otras semillas
  el tamaño varía un poco (menos de 6 %) y se reporta el promedio.
* **`--importar highs_corridas.csv`** reutiliza del experimento anterior las corridas con semilla del
  solver 0: son la instancia 0 resuelta con el mismo protocolo, así que no se repiten.
* **`--corridas N`** (opcional) repite además cada instancia con N semillas del solver. Por defecto 1.
* Salida: `highs_instancias_corridas.csv`, `highs_instancias_resumen.csv` y `logs_highs_instancias/`
  (nombres distintos al experimento anterior para no mezclar corridas).
* El GAP promedio sólo usa las corridas con solución; revisa `con_solucion` y `sin_solucion`.
  `gap_mejor_conocido_prom` combina, en cada instancia, su mejor solución con su mejor cota.
* `mip_rel_gap = 0` por defecto (`--gap-relativo`), igual que CBC.
* Cada corrida guarda `tiempo_primera_solucion_s` (cuándo apareció la primera solución factible) y
  `soluciones` (tiempo:objetivo:cota de cada solución nueva, para curvas de convergencia).
* PuLP reporta "Optimal" cuando HiGHS se detiene por tiempo, haya o no solución; el estado se toma
  de HiGHS (`primal_solution_status`), no de PuLP.

## Frente de Pareto (suma ponderada normalizada)

```bash
python -m menus_milp.pareto_highs --instancia nivel1 --semillas-instancia 0 --tiempo 600
python -m menus_milp.pareto_highs --solo-grafica
```

1. **Extremos lexicográficos (tabla de pagos):** min Z1 y luego min Z2 sin empeorar Z1; min Z2 y luego
   min Z1 sin empeorar Z2. El segundo paso arranca con la solución del primero (solución inicial
   para HiGHS), así que nunca empeora.
2. **Normalización:** f1 = (Z1 − Z1_ideal)/(Z1_nadir − Z1_ideal), igual para f2.
3. **Barrido de pesos:** min w·f1 + (1 − w)·f2 para w = 0.1, ..., 0.9 (`--pesos`).
4. Se marcan los puntos no dominados; f1 y f2 del CSV se recalculan con el mejor ideal conocido y el
   nadir de los no dominados.

Salida: `pareto_puntos.csv` y `pareto_nivel1_inst0.png`. Son 4 + 9 resoluciones (≈ 2.2 h con 600 s).

Al presentar: con tiempo límite es el frente *mejor conocido* (se guarda el gap de cada punto), y la
suma ponderada sólo encuentra puntos de la envolvente convexa; los puntos de compromiso en zonas no
convexas requieren ε-restricción.

## Frente de Pareto por ε-restricción

```bash
python -m menus_milp.epsilon_highs --instancia nivel1 --semillas-instancia 0 --tiempo 3600
python -m menus_milp.epsilon_highs --solo-grafica
```

Recorre el frente punto por punto, de menor costo a menor recorrido:

0. min Z2 (ruta más corta). Su solución sirve como solución inicial de todos los puntos y su cota
   dual dice cuándo ya no puede haber rutas más cortas.
1. min Z1 + ρ·Z2 sin cota (el punto de menor costo; ρ = 0.001 sólo desempata).
2. min Z1 + ρ·Z2 sujeto a Z2 ≤ Z2(anterior) − 0.0005, y se repite hasta que sea infactible, se llegue
   a la ruta más corta o a `--max-puntos` (15).

Cada resolución da un punto distinto del frente, sin duplicados, e incluye los puntos no soportados
que la suma ponderada no puede encontrar. El número de puntos no se conoce de antemano: el tiempo
total es (puntos + 1) × `--tiempo`. Se puede interrumpir y reanudar.

Salida: `epsilon_puntos.csv` (columna `optimo` = 1 si el punto está demostrado), `epsilon_nivel1_inst0.png`
y, si en la carpeta está `pareto_puntos.csv`, `comparacion_frentes_nivel1_inst0.png`.

`--gap-relativo 0.001` detiene cada punto al llegar a 0.1 % de gap, para ahorrar tiempo.

## Sensibilidad del modelo extendido

`menus_milp/sensibilidad_highs.py` cambia un parámetro a la vez (los demás quedan en su valor
original) y resuelve cada escenario en varias instancias del nivel:

| Parámetro | Original | Valores por defecto |
|---|---|---|
| `F` (km equivalentes por viaje) | 10 | 0, 50, 100 |
| `kappa` (L del vehículo) | 250 | 150, 500 |
| `c_km` (MXN por km) | 8 | 0, 16, 32, 64 (sólo si se pide) |
| `beta` (MXN por receta) | 30 | 0, 60 (sólo si se pide) |
| `lam` (λ) | 0.5 | 0.25, 0.75 (sólo si se pide) |

```bash
python -m menus_milp.sensibilidad_highs --semillas-instancia 0 1 2 --tiempo 300
```

Por defecto sólo varía `F` y `kappa`: cambiar `c_km` o λ equivale a mover el peso entre Z1 y Z2,
que es lo que ya recorre el frente de Pareto. `F` está en km equivalentes y se multiplica por `c_km`.

## Gap de CBC con tiempo límite

```python
from menus_milp import generar_instancia
from menus_milp.experimentos import probar_gap
fila = probar_gap(generar_instancia(0), "nuevo", tiempo_limite=120, tiempos_curva=(10, 30, 60, 120))
```

Desde la terminal (escribe un CSV y guarda los logs de CBC en `logs/`):

```bash
python -m menus_milp.experimentos --modelos anterior_continuas anterior_enteras nuevo \
    --semillas 0 1 2 3 4 --tiempo 120 --curva 10 30 60 120 --salida resultados.csv
```

Cada fila incluye: estado, incumbente, cota, gap, nodos, tiempo, tamaño del modelo, versión de
CBC, gap a tiempos intermedios (`gap_t10`, ...) y el número de violaciones encontradas por el
verificador.

Detalles importantes:

* **No se confía en el estado de PuLP.** Cuando CBC se detiene por tiempo con una solución,
  PuLP dice "Optimal". El estado se lee del log: `optimo`, `limite_tiempo_factible`,
  `limite_tiempo_sin_solucion`, `infactible`.
* **El gap se recalcula** como |incumbente − cota| / |incumbente|, porque CBC 2.10 lo imprime
  con sólo 2 decimales.
* **La curva de gap** se reconstruye de una sola corrida, con las líneas de progreso del log. La
  cota sólo se conoce cuando CBC la imprime, así que el gap intermedio es aproximado.
* **Hay dos binarios de CBC** y dan resultados distintos: `binario="pulp"` (CBC 2.10.3, incluido
  en PuLP, opción por defecto) y `binario="sistema"` (cbcbox, el que instala `pulp[cbc]`, más
  nuevo y en general más rápido). Usa el mismo en todas las corridas que compares; la columna
  `version_cbc` lo registra.

## Escalamiento: más ingredientes y recetas

`menus_milp/escalamiento.py` corre el mismo tiempo límite sobre instancias cada vez más grandes y
junta todo en un solo CSV. Cada nivel se define con parámetros del generador:

| Parámetro | Qué controla |
|---|---|
| `n_proteinas` (≥ 5) | Ingredientes proteína. En el modelo nuevo cada uno genera 1–2 platos fuertes |
| `n_complementos` (≥ 6) | Ingredientes de complemento |
| `recetas_extra_anterior` | Recetas de complemento del modelo anterior, además de 6 base |
| `recetas_comp_nuevo` | Guarniciones del modelo nuevo, además de los platos fuertes |
| `n_tiendas`, `dias` | Fijos en todos los niveles por defecto (4 y 7) |

```bash
python -m menus_milp.escalamiento \
    --proteinas    6  8 10 12 \
    --complementos 10 14 18 24 \
    --recetas-extra 4  8 12 20 \
    --recetas-comp  8 12 16 24 \
    --semillas 0 1 2 3 4 --modelos anterior_enteras nuevo \
    --tiempo 120 --curva 30 60 120 --salida escalamiento.csv
```

Las listas se emparejan por posición (nivel 1 = primeros valores). Si el proceso se interrumpe,
repetir el mismo comando salta las corridas que ya están en el CSV. El tiempo total es
aproximadamente niveles × semillas × modelos × tiempo límite.

## Verificador independiente

`verificar.py` recalcula cada restricción desde los datos de la instancia, sin usar el código de
los modelos, y además:

* simula el inventario lote por lote con PEPS para comprobar que nada se use ni se guarde
  caducado;
* reconstruye cada ruta desde la casa (detecta subtours) y avisa si no es la más corta para las
  tiendas visitadas (TSP por enumeración);
* recalcula Z1 y Z2.

Sirve también para validar las soluciones del algoritmo genético: arma un diccionario con la
misma estructura que `ModeloConstruido.solucion()` y pásalo al verificador.

## Opciones de los modelos

`construir_modelo_anterior(inst, compras, reserva_complemento, corregir_fugas)`

* `reserva_complemento="poster"` reproduce la ec. (27) tal cual; como multiplica por
  Σ_{i∉P} Σ_u E_iu = |U|, la reserva de complemento queda |U| veces más grande de lo previsto.
  `"corregida"` usa α·2N·Σ_l D_l G_l^Comp.
* `corregir_fugas=False` (por defecto, para reproducir el póster). Ver abajo.

`construir_modelo_nuevo(inst, objetivo, lam, epsilon, rho, corregir_fugas=True)`

* `corregir_fugas=True` agrega las restricciones (31)–(32):
  * `T_{i,|K|} = 0`: lo descongelado el último día no entra a ningún almacén y saldría del modelo
    sin consumirse. Sin esta restricción el solver lo usa como basurero gratuito; en una prueba
    "tiró" 15 kg de pollo para cumplir el tope de la reserva de emergencia.
  * `Q_ijk = S^Ini_ij = 0` si `H_ij = 0`: nada entra a un almacén donde no puede guardarse.

## Pruebas

```bash
python -m pytest -q tests      # ~2 minutos
```

## Convenciones

Almacenes `0=ambiente, 1=refrigerador, 2=congelador` (en el documento son 1, 2, 3); días
`1..|K|`; comidas `0=desayuno, 1=comida, 2=cena`; nodo `0` = casa. `V` está en L/g.
