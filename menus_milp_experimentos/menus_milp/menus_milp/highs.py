"""Resolución con HiGHS (highspy) a través de PuLP.

Por qué se lee la información directamente de HiGHS:
  * PuLP traduce el estado "Time limit reached" de HiGHS a LpStatus = "Optimal" y
    sol_status = "IntegerFeasible" AUNQUE NO EXISTA NINGUNA SOLUCIÓN. Aquí se usa
    info.primal_solution_status de HiGHS (2 = hay solución factible).
  * La cota dual (mip_dual_bound), el gap y los nodos se leen de HiGHS, sin parsear logs.

Opciones relevantes de HiGHS:
  * random_seed: semilla interna del solver. HiGHS es determinista: con la misma semilla,
    la misma máquina y el mismo modelo repite exactamente la misma búsqueda. Para medir la
    variabilidad del desempeño, cada corrida usa una semilla distinta.
  * mip_rel_gap: HiGHS se detiene por defecto al llegar a 0.01 % de gap (1e-4). Aquí el valor
    por defecto es 0, igual que CBC, para que "óptimo" signifique gap 0.
"""
from __future__ import annotations

import math
import os
import tempfile
import time
import warnings
from dataclasses import asdict, dataclass

import pulp

warnings.filterwarnings("ignore", category=DeprecationWarning, module=r"pulp(\..*)?")

try:
    import highspy
except ImportError:  # pragma: no cover
    highspy = None


@dataclass
class ResultadoHiGHS:
    estado: str               # optimo | limite_tiempo_factible | limite_tiempo_sin_solucion | infactible | no_acotado | otro
    objetivo: float | None    # mejor solución entera encontrada
    cota: float | None        # mejor cota dual (inferior, al minimizar)
    gap: float | None         # |objetivo - cota| / |objetivo|  (misma definición usada con CBC)
    gap_highs: float | None   # gap que reporta HiGHS (info.mip_gap)
    nodos: int | None
    tiempo_s: float           # tiempo de ejecución que reporta HiGHS (incluye presolve)
    tiempo_pared_s: float     # tiempo de pared de prob.solve (incluye que PuLP pase el modelo a HiGHS)
    estado_highs: str
    semilla_solver: int
    version_highs: str
    ruta_log: str
    tiempo_primera_solucion_s: float | None = None   # cuándo apareció la primera solución factible
    objetivo_primera_solucion: float | None = None
    n_soluciones_mejoradas: int = 0
    soluciones: str = ""                              # "tiempo:objetivo:cota;..." de cada solución mejorada

    def como_dict(self):
        return asdict(self)


def version_highs() -> str:
    if highspy is None:
        return "no instalado"
    try:
        return highspy.Highs().version()
    except Exception:
        return "desconocida"


def _finito(x):
    return x is not None and math.isfinite(x) and abs(x) < 1e30


class _HiGHSConInicio(pulp.HiGHS):
    """HiGHS de PuLP que entrega una solución inicial (dict nombre -> valor) antes de resolver."""

    def __init__(self, inicio=None, **kw):
        super().__init__(**kw)
        self.inicio = inicio

    def callSolver(self, lp):
        if self.inicio:
            sol = highspy.HighsSolution()
            sol.col_value = [float(self.inicio.get(v.name, 0.0)) for v in lp.variables()]
            sol.value_valid = True
            lp.solverModel.setSolution(sol)
        super().callSolver(lp)


def resolver_highs(prob: pulp.LpProblem, tiempo_limite: float | None = None, semilla: int = 0,
                   gap_relativo: float = 0.0, hilos: int | None = None, ruta_log: str | None = None,
                   mostrar: bool = False, inicio: dict | None = None, **opciones) -> ResultadoHiGHS:
    """Resuelve `prob` con HiGHS y regresa estado, solución, cota, gap y nodos.

    `opciones` se pasan tal cual a HiGHS (p. ej. presolve="off", mip_heuristic_effort=0.1).
    `inicio`: solución inicial {nombre de variable: valor}; HiGHS la usa como incumbente si es factible.
    """
    if highspy is None:
        raise ImportError("Falta highspy: pip install highspy")
    if ruta_log is None:
        fd, ruta_log = tempfile.mkstemp(prefix="highs_", suffix=".log")
        os.close(fd)
    elif os.path.exists(ruta_log):
        os.remove(ruta_log)   # HiGHS agrega al final del archivo; se empieza limpio

    eventos = []

    def _cb(tipo, mensaje, datos_salida, datos_entrada, usuario):
        try:
            eventos.append((float(datos_salida.running_time), float(datos_salida.objective_function_value),
                            float(datos_salida.mip_dual_bound)))
        except Exception:
            pass

    solver = _HiGHSConInicio(inicio=inicio, msg=True, timeLimit=tiempo_limite, gapRel=gap_relativo, threads=hilos,
                        random_seed=int(semilla), log_file=ruta_log, log_to_console=bool(mostrar),
                        callbackTuple=(_cb, None),
                        callbacksToActivate=[highspy.cb.HighsCallbackType.kCallbackMipImprovingSolution],
                        **opciones)
    t0 = time.perf_counter()
    try:
        prob.solve(solver)
        error = None
    except Exception as e:   # p. ej. PuLP falla al copiar una solución vacía
        error = e
    t_pared = time.perf_counter() - t0

    h = getattr(prob, "solverModel", None)
    if h is None:
        raise RuntimeError(f"HiGHS no se ejecutó: {error!r}")
    info = h.getInfo()
    st = h.getModelStatus()
    st_txt = h.modelStatusToString(st)
    hay_solucion = info.primal_solution_status == 2   # kSolutionStatusFeasible
    MS = highspy.HighsModelStatus

    if st == MS.kOptimal:
        estado = "optimo"
    elif st in (MS.kInfeasible,):
        estado = "infactible"
    elif st in (MS.kUnbounded, MS.kUnboundedOrInfeasible):
        estado = "no_acotado"
    elif st == MS.kTimeLimit:
        estado = "limite_tiempo_factible" if hay_solucion else "limite_tiempo_sin_solucion"
    else:
        estado = "otro"

    obj = info.objective_function_value if hay_solucion else None
    cota = info.mip_dual_bound if _finito(info.mip_dual_bound) else None
    if estado == "optimo" and cota is None:
        cota = obj
    const = prob.objective.constant if prob.objective is not None else 0.0
    if const:
        obj = obj + const if obj is not None else None
        cota = cota + const if cota is not None else None
    gap = abs(obj - cota) / max(abs(obj), 1e-9) if (obj is not None and cota is not None) else None
    gap_h = info.mip_gap if (hay_solucion and _finito(info.mip_gap)) else None
    if error is not None and hay_solucion:
        raise RuntimeError(f"HiGHS encontró solución pero PuLP no pudo leerla: {error!r}")

    eventos.sort()
    if hay_solucion and not eventos and obj is not None:
        eventos = [(round(h.getRunTime(), 3), obj, cota if cota is not None else float("nan"))]

    return ResultadoHiGHS(estado=estado, objetivo=obj, cota=cota, gap=gap, gap_highs=gap_h,
                          tiempo_primera_solucion_s=round(eventos[0][0], 3) if eventos else None,
                          objetivo_primera_solucion=eventos[0][1] if eventos else None,
                          n_soluciones_mejoradas=len(eventos),
                          soluciones=";".join(f"{a:.2f}:{b:.6g}:{c:.6g}" for a, b, c in eventos),
                          nodos=int(info.mip_node_count) if info.mip_node_count >= 0 else None,
                          tiempo_s=round(h.getRunTime(), 3), tiempo_pared_s=round(t_pared, 3),
                          estado_highs=st_txt, semilla_solver=int(semilla), version_highs=version_highs(),
                          ruta_log=ruta_log)
