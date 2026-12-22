# Plan: instancia real a partir de `caso_real/`

Idea: se conservan las recetas de la instancia (generada con `generar_instancia`). Los ingredientes de esas recetas se buscan en las tiendas para saber qué productos hay, su precio y su disponibilidad. El ruteo usa las sucursales cercanas, cada una con su propio precio y disponibilidad (sin suponer que son iguales en toda la cadena). Cada paso es un archivo o función de menos de 250 líneas, revisado antes de seguir.

## Paso 1: instancia base y lista de búsqueda
- `generar_instancia(...)` da las recetas, `E`, `U_c`, `H`, `V`, `R`, `A`, `D`, demanda, `kappa`, `F`, `beta` y `c_km`.
- Lista de búsqueda = `inst.ingredientes` (solo los que usan las recetas), con acentos para buscar ("atun" -> "atún").

## Paso 2: sucursales cercanas, con su ID en la cadena
- Origen (casa) = `get_origin()`. Las sucursales salen de cada cadena, no de OpenStreetMap, para tener el ID con el que se piden sus precios:
  - Chedraui: `/api/checkout/pub/pickup-points?geoCoordinates=lon;lat` -> ID de seller (`chedrauimx0023`), nombre y coordenadas.
  - Soriana: `Stores-FindStores?radius=15|30|50|100|300` (cada radio devuelve una lista fija; se juntan) -> ID (`0105`), nombre y coordenadas.
- Se quedan las que estén a `max_km` o menos de la casa (línea recta).
- Las de OpenStreetMap sin ID en la cadena (p. ej. MEGA Soriana Madero) se reportan y quedan fuera: no hay precios de esa sucursal.

## Paso 3: precio y disponibilidad por sucursal
- Chedraui: `search_ingredient` da el catálogo (IDs de producto); `orderForms/simulation` con `seller` = cada sucursal da precio y `availability` de cada producto en cada sucursal (una petición por ingrediente).
- Soriana: por cada sucursal, sesión con `Stores-SelectStore?id=...` y luego la búsqueda; lo que no sale en esa sucursal no está disponible ahí.
- Cada vez que se arma la instancia; no se guardan precios aparte.

## Paso 4: limpiar productos (TODO 3.1 a 3.5)
- Filtro: el nombre debe contener el ingrediente, y una lista de palabras prohibidas lo descarta ("condensada", "sopa", "sabor"...).
- Gramos: convertir `contenido` a g (ml y l con densidad 1 por ahora), multiplicar los packs ("6 piezas") y descartar los que salgan `None`.
- Si se vende por kg: gramos = `multiplicador` × 1000 y precio = `precio` × `multiplicador`.
- Dejar 2 presentaciones por ingrediente y cadena: la más barata por kg y la más chica.

## Paso 5: disponibilidad
- `disponible[m][s] = 1` solo si la sucursal `s` devolvió el producto `m` como disponible; `precio[m][s]` es el de esa sucursal.
- Si un ingrediente no está en ninguna de las tiendas cercanas, avisar y detenerse: las recetas que lo usan no se podrían cocinar.

## Paso 6: armar `DatosNuevo`
- `tiendas` = ["casa", sucursales cercanas...], con `coords` en km proyectadas desde la casa (equirectangular).
- `d[s][s']` = `haversine_km` × 1.25, el mismo factor de rodeo que usa el generador.
- `productos`, `G_im`, `precio[m][s]` y `disponible[m][s]` salen de los pasos 4 y 5; las recetas no cambian.
- `DatosAnterior`: `costo` y `gramos_unidad` con el producto real más barato por kg de cada ingrediente.

## Paso 7: verificar y correr
- Cada ingrediente tiene al menos un producto disponible, y `volumen_producto(m) <= kappa`.
- Guardar con `a_json()`, correr `construir_modelo_nuevo` + `resolver` y revisar con `verificar_nuevo`.
- Revisar a mano 2 o 3 precios y una ruta.

## Archivos (en `caso_real/instancia/`)
- `construir_instancia.py` (pasos 1, 6 y 7), `tiendas_reales.py` (paso 2), `precios_sucursal.py` (paso 3), `limpiar_productos.py` (paso 4), `matrices_modelo.py` (paso 5).
