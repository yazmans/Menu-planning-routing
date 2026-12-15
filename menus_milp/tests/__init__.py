from menus_milp.escalamiento import correr_escalamiento
niveles = [dict(n_proteinas=6,  n_complementos=10, recetas_extra_anterior=4,  recetas_comp_nuevo=8),
           dict(n_proteinas=10, n_complementos=18, recetas_extra_anterior=12, recetas_comp_nuevo=16)]
correr_escalamiento(niveles, semillas=[0, 1, 2], modelos=["anterior_enteras", "nuevo"],
                    tiempo_limite=300, tiempos_curva=(30, 60, 120), salida="escalamiento.csv",
                    parametros_fijos=dict(n_tiendas=4, dias=7))

import pandas as pd
df = pd.read_csv("escalamiento.csv")
df.groupby(["modelo", "n_ingredientes"]).agg(
    gap_medio=("gap", "mean"),
    sin_solucion=("estado", lambda s: (s == "limite_tiempo_sin_solucion").mean()),
    variables=("n_variables", "mean"))