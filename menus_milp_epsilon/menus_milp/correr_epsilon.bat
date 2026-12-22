@echo off
REM Frente de Pareto por epsilon-restriccion, nivel 1, instancia 0, 1 hora por punto.
REM Tiempo total = (numero de puntos + 1) horas. Se puede interrumpir y reanudar.
REM Copia aqui pareto_puntos.csv si quieres la grafica comparativa con la suma ponderada.
python -m menus_milp.epsilon_highs --instancia nivel1 --semillas-instancia 0 --tiempo 3600
pause
