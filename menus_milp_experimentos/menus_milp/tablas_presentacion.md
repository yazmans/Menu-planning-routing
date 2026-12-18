### Resultados con HiGHS (varias instancias por nivel)

| Instancia | Días | Ingred. | Modelo | Variables | Enteras | Binarias | Restr. | Límite (s) | Con sol. | Óptimas | GAP (%) | Tiempo (s) | 1.ª sol. (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Caso real | 7 | 16 | Base | 1,468 | 0 | 294 | 1,659 | 900 | 1/1 | 1/1 | 0.00 | 0.2 | – |
| Sintética 1 | 7 | 30 | Base | 3,288 | 0 | 819 | 3,623 | 900 | 3/3 | 2/3 | 0.05 ± 0.09 | 383.2 ± 451.6 | 0.2 ± 0.0 |
| Sintética 1 | 7 | 30 | Extendido | 5,060 | 1,267 | 973 | 5,556 | 900 | 3/3 | 0/3 | 2.65 ± 0.36 | 901.0 ± 0.5 | 40.8 ± 27.6 |
| Sintética 2 | 7 | 50 | Base | 5,018 | 0 | 1,134 | 5,454 | 900 | 3/3 | 3/3 | 0.00 ± 0.00 | 302.4 ± 240.4 | 0.2 ± 0.0 |
| Sintética 2 | 7 | 50 | Extendido | 7,850 | 2,086 | 1,295 | 8,518 | 900 | 3/3 | 0/3 | 4.98 ± 3.12 | 1,035.8 ± 234.9 | 301.2 ± 176.5 |
| Sintética 3 | 14 | 100 | Base | 21,619 | 0 | 5,609 | 24,347 | 3,600 | 3/3 | 0/3 | 3.03 ± 0.88 | 3,602.4 ± 1.0 | 5.4 ± 1.0 |
| Sintética 3 | 14 | 100 | Extendido | 36,583 | 8,493 | 7,681 | 39,932 | 3,600 | 0/3 | 0/3 | – | 3,600.8 ± 0.5 | – |

Promedio ± desviación estándar entre instancias (semillas del generador). El GAP promedia sólo las corridas con solución; 'Con sol.' indica cuántas la encontraron. Variables, enteras, binarias y restricciones son promedios entre instancias.

### Sensibilidad del modelo extendido

| Escenario | Con sol. | GAP (%) | Compra ($) | Logístico ($) | km | Viajes | Tiendas | Recetas |
|---|---|---|---|---|---|---|---|---|
| original | 3/3 | 2.94 ± 0.68 | 12,498 ± 282 | 477 ± 111 | 39.7 ± 13.9 | 2.0 ± 0.0 | 2.3 ± 1.5 | 47.3 ± 1.5 |
| F=0 | 3/3 | 2.28 ± 0.51 | 12,486 ± 291 | 325 ± 126 | 40.6 ± 15.7 | 2.0 ± 0.0 | 2.0 ± 1.0 | 44.0 ± 0.0 |
| F=50 | 3/3 | 3.02 ± 1.91 | 12,538 ± 232 | 1,151 ± 116 | 43.9 ± 14.5 | 2.0 ± 0.0 | 2.3 ± 1.5 | 45.3 ± 0.6 |
| F=100 | 3/3 | 2.77 ± 0.88 | 12,450 ± 315 | 1,973 ± 128 | 46.6 ± 15.9 | 2.0 ± 0.0 | 2.3 ± 1.5 | 46.7 ± 2.5 |
| kappa=150 | 3/3 | 3.45 ± 2.05 | 12,538 ± 211 | 766 ± 162 | 59.1 ± 14.5 | 3.7 ± 0.6 | 2.0 ± 1.0 | 45.7 ± 2.1 |
| kappa=500 | 3/3 | 1.26 ± 0.32 | 12,396 ± 314 | 283 ± 80 | 25.4 ± 10.0 | 1.0 ± 0.0 | 2.3 ± 1.5 | 44.7 ± 1.2 |

Promedio ± desviación estándar entre instancias. Un parámetro a la vez; los demás en su valor original.

### Frente de Pareto — Sintética 1, instancia 0

| Punto | Z1 ($) | Z2 (km eq.) | Compra ($) | km | Viajes | Tiendas | f1 | f2 | GAP (%) |
|---|---|---|---|---|---|---|---|---|---|
| w = 0.2 | 16,737.83 | 41.04 | 15,417.83 | 21.0 | 2 | 1 | 1.000 | 0.000 | 0.17 |
| w = 0.6 | 14,634.34 | 44.65 | 13,344.34 | 24.6 | 2 | 2 | 0.230 | 0.500 | 0.77 |
| w = 0.9 | 14,005.55 | 48.26 | 12,715.55 | 28.3 | 2 | 1 | 0.000 | 1.000 | 0.68 |

Sólo puntos no dominados. Con tiempo límite es el frente mejor conocido; f1 y f2 normalizados con el mejor ideal y el nadir de los puntos no dominados.

