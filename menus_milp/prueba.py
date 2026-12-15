from menus_milp.escalamiento import correr_escalamiento
niveles = [dict(n_proteinas=15,  n_complementos=15, recetas_extra_anterior=54,  recetas_comp_nuevo=28),
           dict(n_proteinas=25, n_complementos=25, recetas_extra_anterior=74, recetas_comp_nuevo=28)]
correr_escalamiento(niveles, semillas=[0], modelos=["anterior_continuas","anterior_enteras","nuevo"],
                    tiempo_limite=900, tiempos_curva=(30, 60, 120), salida="escalamiento5.csv",
                    parametros_fijos=dict(n_tiendas=4, dias=7))


