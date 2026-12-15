from prueba_gap_original import *

# Instancia real con tiempo límite
probar_gap(datos_originales(), tiempo_limite=60)

# Escalamiento con los tamaños del notebook (celdas 4–6), gap a 30, 60 y 120 s
escalamiento(TAMANOS_NOTEBOOK, tiempo_limite=120, semillas=[42],
             tiempos_curva=(30, 60, 120), salida="gap_escalamiento.csv")