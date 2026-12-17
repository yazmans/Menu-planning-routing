"""Resolución con CBC y lectura del gap a partir del log.

Por qué se lee el log:
  * Cuando CBC se detiene por tiempo con una solución entera, PuLP reporta
    LpStatus = "Optimal". Sólo prob.sol_status = 2 (LpSolutionIntegerFeasible) indica que
    NO está demostrada la optimalidad. Este módulo usa el log como fuente principal.
  * CBC 2.10 (el que viene con PuLP) imprime "Gap: 0.00" con 2 decimales, así que el gap se
    recalcula con "Objective value" y "Lower bound" (o "best possible").

Formatos soportados: CBC 2.10.x clásico y CBC "devel" (líneas con "BestSol/Bound/Gap").
"""
from __future__ import annotations

import os
import re
import tempfile
import time
from dataclasses import asdict, dataclass

import pulp

_NUM = r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?|[-+]?inf(?:inity)?)"


@dataclass
class ResultadoCBC:
    estado: str                    # optimo | limite_tiempo_factible | limite_tiempo_sin_solucion | infactible | no_acotado | desconocido
    objetivo: float | None         # mejor solución entera (incumbente)
    cota: float | None             # mejor cota (dual) conocida
    gap: float | None              # |obj - cota| / max(|obj|, 1e-9)
    tiempo_s: float                # tiempo de pared medido en Python
    nodos: int | None
    estado_pulp: str
    sol_status_pulp: int
    ruta_log: str

    def como_dict(self):
        return asdict(self)


def _float(s: str) -> float:
    s = s.lower()
    if "inf" in s:
        return float("-inf") if s.startswith("-") else float("inf")
    return float(s)


def leer_log_cbc(texto: str) -> dict:
    """Extrae estado, incumbente, cota y nodos del log de CBC (2.10 o devel)."""
    out = {"resultado": None, "objetivo": None, "cota": None, "nodos": None,
           "sin_solucion": bool(re.search(r"No feasible solution|no integer solution|BestSol: -?inf|No solution", texto,
                                          flags=re.I))}
    m = re.findall(r"^Result - (.+)$", texto, flags=re.M)
    if m:
        out["resultado"] = m[-1].strip()
    m = re.findall(r"^Objective value:\s*" + _NUM, texto, flags=re.M)
    if m:
        out["objetivo"] = _float(m[-1])
    m = re.findall(r"^Lower bound:\s*" + _NUM, texto, flags=re.M)
    if m:
        out["cota"] = _float(m[-1])
    else:
        # CBC 2.10: "Partial search - best objective X (best possible Y)"
        m = re.findall(r"best possible\s*" + _NUM, texto)
        if m and out["resultado"] and "Optimal" not in out["resultado"]:
            out["cota"] = _float(m[-1])
        # CBC devel: "... Bound: Y ..."
        m2 = re.findall(r"Bound:\s*" + _NUM, texto)
        if out["cota"] is None and m2:
            out["cota"] = _float(m2[-1])
    m = re.findall(r"^Enumerated nodes:\s*(\d+)", texto, flags=re.M)
    if m:
        out["nodos"] = int(m[-1])
    return out


def calcular_gap(objetivo, cota):
    if objetivo is None or cota is None:
        return None
    if cota in (float("inf"), float("-inf")):
        return None
    return abs(objetivo - cota) / max(abs(objetivo), 1e-9)


def resolver(prob: pulp.LpProblem, tiempo_limite: float | None = None, hilos: int | None = None,
             gap_relativo: float | None = None, ruta_log: str | None = None, mostrar: bool = False,
             binario: str = "pulp") -> ResultadoCBC:
    """Resuelve con CBC y regresa estado, incumbente, cota y gap.

    binario="pulp" usa el CBC 2.10 que viene con PuLP (PULP_CBC_CMD);
    binario="sistema" usa el cbc del PATH (COIN_CMD); cualquier otra cadena es la ruta al ejecutable.
    """
    if ruta_log is None:
        fd, ruta_log = tempfile.mkstemp(prefix="cbc_", suffix=".log")
        os.close(fd)
    kw = dict(msg=mostrar, logPath=ruta_log)
    if tiempo_limite is not None:
        kw["timeLimit"] = tiempo_limite
    if hilos is not None:
        kw["threads"] = hilos
    if gap_relativo is not None:
        kw["gapRel"] = gap_relativo
    if binario == "pulp":
        solver = pulp.PULP_CBC_CMD(**kw)
    elif binario == "sistema":
        solver = pulp.COIN_CMD(**kw)
    else:
        solver = pulp.COIN_CMD(path=binario, **kw)

    t0 = time.perf_counter()
    prob.solve(solver)
    dt = time.perf_counter() - t0

    with open(ruta_log, encoding="utf-8", errors="replace") as f:
        texto = f.read()
    info = leer_log_cbc(texto)
    res = (info["resultado"] or "").lower()
    if not res:
        # Infactibilidad/no acotamiento detectados en el preprocesamiento: no hay línea "Result -"
        if re.search(r"Problem is infeasible|infeasible", texto, flags=re.I) or prob.status == pulp.LpStatusInfeasible:
            res = "infeasible"
        elif re.search(r"Problem is unbounded|unbounded", texto, flags=re.I) or prob.status == pulp.LpStatusUnbounded:
            res = "unbounded"
    if "optimal" in res:
        estado = "optimo"
    elif "infeasible" in res:
        estado = "infactible"
    elif "unbounded" in res:
        estado = "no_acotado"
    elif "time" in res or "stopped" in res:
        hay_sol = (prob.sol_status == pulp.LpSolutionIntegerFeasible) or \
            (info["objetivo"] is not None and not info["sin_solucion"] and abs(info["objetivo"]) < 1e40)
        estado = "limite_tiempo_factible" if hay_sol else "limite_tiempo_sin_solucion"
    else:
        estado = "desconocido"

    objetivo = info["objetivo"]
    cota = info["cota"]
    if estado == "optimo":
        cota = objetivo if cota is None else cota
    if estado == "limite_tiempo_sin_solucion":
        objetivo = None
    # El log de CBC no incluye constantes del objetivo; PuLP sí. Si difieren, se ajusta.
    if objetivo is not None and prob.objective is not None:
        const = prob.objective.constant
        if const:
            objetivo += const
            cota = cota + const if cota is not None else None

    return ResultadoCBC(estado=estado, objetivo=objetivo, cota=cota, gap=calcular_gap(objetivo, cota),
                        tiempo_s=dt, nodos=info["nodos"], estado_pulp=pulp.LpStatus[prob.status],
                        sol_status_pulp=prob.sol_status, ruta_log=ruta_log)
