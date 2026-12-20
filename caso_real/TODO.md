# De las APIs al modelo `nuevo`

Meta: llenar con datos reales los campos de `DatosNuevo` (`menus_milp/menus_milp/instancias.py`)
que dependen de las tiendas: `productos`, `G_im`, `precio[m][s]`, `disponible[m][s]`,
`tiendas`, `coords` y `d`.

Cada paso es un archivo o función pequeña (< 250 líneas) que se revisa antes del siguiente.

## 1. Pedir datos
- [ ] **1.1 Cargar la lista de APIs:** `supermarket_apis.json` -> `list[SupermarketApi]`, con `typeResponse` por tienda.
- [ ] **1.2 Hacer la petición:** `fetch(api, ingrediente) -> ApiResponse` con `status`, `http_status`, `content_type` y el JSON crudo. Sin parsear todavía.
- [ ] **1.3 Caché:** guardar la respuesta cruda por `(supermercado, ingrediente, fecha)` para no repetir peticiones (como `supermarkets_cache.json`). Máximo 1 petición por segundo.

## 2. Convertir la respuesta a dataclasses
- [ ] **2.1 Parser VTEX:** JSON de Chedraui -> `list[VtexProduct]` (con `VtexItem`, `VtexSeller`, `VtexOffer`).
- [ ] **2.2 Errores:** HTML -> `NOT_JSON`, JSON raro -> `UNKNOWN_FORMAT`, 403/404 -> `HTTP_ERROR`, sin red -> `NETWORK_ERROR`. Nunca lanzar excepción.

## 3. Limpiar: de "lo que vende la tienda" a "producto del modelo"
- [ ] **3.1 Filtrar productos que no son el ingrediente:** "Arroz con Tomate Knorr" no es arroz. Reglas simples (palabras prohibidas, categoría de VTEX) y revisión manual.
- [ ] **3.2 Sacar los gramos de cada presentación:** del nombre ("900g", "2.2kg", "1 L") o de `measurement_unit` + `unit_multiplier` (venta por kg en pasos de 0.25). Resultado: `G_im` en gramos.
- [ ] **3.3 Precio por unidad de compra:** si se vende por kg, precio de una unidad = `price * unit_multiplier`. Comprobar con 2 o 3 productos a mano.
- [ ] **3.4 Disponible:** `disponible = is_available and available_quantity > 0`.
- [ ] **3.5 Quedarse con 1 o 2 presentaciones por ingrediente y tienda** (como `presentaciones_por_ingrediente` del generador), por ejemplo la más barata por kg y la más chica.
- [ ] **3.6 Guardar el catálogo limpio** en un JSON: `ingrediente, cadena, producto, gramos, precio, disponible, fecha`.

## 4. Unir tiendas reales y precios
- [ ] **4.1 Cadena de cada supermercado de OpenStreetMap:** "Chedraui", "MEGA Soriana", "Bodega Aurrera"... -> cadena de `supermarket_apis.json`. Los que no tengan API (Piticó, Waldos...) se quedan sin precios.
- [ ] **4.2 Elegir las tiendas del modelo:** las N más cercanas *que tengan precios* (paso 3 de `next_supermarket.py`, `nearest`).
- [ ] **4.3 Precio igual en todas las sucursales de una cadena:** la API da el precio en línea, no el de cada sucursal. Dejarlo anotado como supuesto.

## 5. Construir los datos del modelo
- [ ] **5.1 Nodos:** 0 = casa (ubicación actual), 1..|S| = tiendas elegidas -> `tiendas`.
- [ ] **5.2 Coordenadas en km:** el modelo usa km, no lat/lon. Proyectar respecto a la casa (equirectangular basta en una ciudad) -> `coords`.
- [ ] **5.3 Distancias:** `d[s][s']` con `haversine_km` (línea recta). Después, si hace falta, distancia por calle.
- [ ] **5.4 Matrices:** `productos`, `G_im[i][m]`, `precio[m][s]` y `disponible[m][s]` con la posición 0 (casa) sin usar.
- [ ] **5.5 Lo que no dan las APIs:** vida útil `H`, volumen `V`, recetas, demanda, `kappa`, `F`, `beta`, `c_km`. Tomarlos de `CLASES` del generador o de las recetas de `Extraer.py`.
- [ ] **5.6 Crear la `Instancia`** y guardarla con `a_json()`.

## 6. Verificar
- [ ] **6.1 Cada ingrediente tiene al menos un producto disponible en alguna tienda** (si no, el modelo es infactible). Reportar los que faltan.
- [ ] **6.2 Cada producto cabe en el vehículo:** `volumen_producto(m) <= kappa`.
- [ ] **6.3 Correr el modelo** (`construir_modelo_nuevo`, `resolver`) y revisar con `verificar_nuevo`.
- [ ] **6.4 Revisar a mano** precios y rutas de una solución: ¿tienen sentido?
