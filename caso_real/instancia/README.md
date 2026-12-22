# Instancia real

Arma una instancia de `menus_milp` con productos, precios y disponibilidad reales de
las sucursales de Chedraui y Soriana cercanas a la ubicación actual (ver
`../PLAN_instancia.md`). Las recetas, demanda, `H`, `V`, `kappa`, etc. salen de
`generar_instancia()`; las tiendas y los productos se reemplazan por los reales.

## Generar una instancia nueva

```bash
cd caso_real/instancia
python3 construir_instancia.py [max_km] [salida.json]
```

- `max_km`: radio en línea recta desde la casa para incluir sucursales (por omisión `3`).
- `salida.json`: dónde guardarla (por omisión `caso_real/instancia/instancia_real.json`).

La ubicación de la casa se toma de la IP (`get_origin()`). Los precios se piden a las
tiendas en cada corrida (tarda varios minutos); no se guardan aparte.

Ejemplo:

```bash
python3 construir_instancia.py 3 instancia_real_2026-12-22.json
```

## Usarla

```python
from menus_milp import Instancia
inst = Instancia.de_json("caso_real/instancia/instancia_real.json")
```

Se le pasa a `construir_modelo_nuevo` igual que una instancia sintética.

## Formato del JSON

Es `asdict(Instancia)`, lo mismo que `Instancia.a_json()`. Lo que cambia respecto a la
sintética:

| Campo | Contenido real |
|---|---|
| `nuevo.tiendas` | `["casa", "Chedraui CHEDRAUI OAXACA LA NORIA", ...]` |
| `nuevo.coords` | `(x, y)` en km desde la casa (x este, y norte); la casa es `(0, 0)` |
| `nuevo.d[s][s']` | km por calle = `haversine_km` × 1.25 |
| `nuevo.productos` | `ingrediente_gramosg_Cadena_idProducto`, p. ej. `arroz_900g_Soriana_11708713` |
| `nuevo.G_im[i][m]` | gramos del ingrediente `i` en una unidad del producto `m` |
| `nuevo.precio[m][s]` | MXN por unidad en la sucursal `s` (columna 0 = casa, sin uso) |
| `nuevo.disponible[m][s]` | 1 si la sucursal `s` tiene el producto `m` |
| `anterior.costo[i]`, `anterior.gramos_unidad[i]` | producto real más barato por kg de `i` (los ingredientes que no usan las recetas conservan el valor sintético) |

Si algún ingrediente de las recetas no está disponible en ninguna sucursal cercana, el
script se detiene sin guardar; se puede reintentar con un `max_km` mayor.
