@echo off
REM ============================================================================
REM  Experimentos para la presentacion. Correr desde la carpeta menus_milp
REM  (la que tiene README.md). Copiar antes aqui el highs_corridas.csv anterior.
REM
REM  Van en orden de prioridad: si se acaba el tiempo, lo mas importante ya esta.
REM  Cada paso se puede interrumpir (Ctrl+C) y al volver a correr este archivo
REM  continua donde iba, sin repetir corridas terminadas.
REM
REM  Tiempo estimado (si todo llega al limite de tiempo):
REM    1) Tabla principal, instancias 1 y 2 (la 0 se importa) ......... 6.0 h
REM       (los modelos base de los niveles 1 y 2 suelen terminar en 1-4 min,
REM        asi que en la practica son ~4.5 h)
REM    2) Frente de Pareto, nivel 1, instancia 0 ....................... 2.2 h
REM    3) Sensibilidad F y kappa, nivel 1, instancias 0-2 ............... 1.5 h
REM    4) Instancias intermedias (modelo extendido), instancias 0-2 ..... 3.0 h
REM    5) Tablas para la presentacion .................................. segundos
REM ============================================================================

echo [1/5] Tabla principal (instancias 0, 1 y 2 de cada nivel)
python -m menus_milp.experimento_highs --semillas-instancia 0 1 2 --importar highs_corridas.csv
if errorlevel 1 goto error

echo [2/5] Frente de Pareto (nivel 1, instancia 0)
python -m menus_milp.pareto_highs --instancia nivel1 --semillas-instancia 0 --tiempo 600
if errorlevel 1 goto error

echo [3/5] Sensibilidad (F y kappa, nivel 1)
python -m menus_milp.sensibilidad_highs --semillas-instancia 0 1 2 --tiempo 300
if errorlevel 1 goto error

echo [4/5] Instancias intermedias (modelo extendido)
python -m menus_milp.experimento_highs --instancias inter_14d_50i inter_7d_100i --modelos extendido --semillas-instancia 0 1 2 --tiempo 1800 --salida intermedias_corridas.csv --resumen intermedias_resumen.csv --logs logs_intermedias
if errorlevel 1 goto error

echo [5/5] Tablas
python -m menus_milp.reporte
echo Listo.
goto fin

:error
echo Hubo un error. Revisa el mensaje de arriba; al volver a correr este archivo continua donde iba.

:fin
pause
