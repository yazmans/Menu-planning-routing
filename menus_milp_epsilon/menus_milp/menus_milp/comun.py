"""Utilidades compartidas por los modelos."""
from __future__ import annotations

from dataclasses import dataclass, field

import warnings

import pulp

# PuLP 3.3 avisa que LpVariable(...) y PULP_CBC_CMD desaparecen en PuLP 4.0. Este paquete fija
# pulp==3.3.2 (ver requirements.txt), así que se silencian esos avisos para no llenar la salida.
warnings.filterwarnings("ignore", category=DeprecationWarning, module=r"pulp(\..*)?")


@dataclass
class ModeloConstruido:
    """Problema de PuLP más sus variables, agrupadas por nombre y llave (tupla de índices)."""
    nombre: str
    prob: pulp.LpProblem
    var: dict[str, dict[tuple, pulp.LpVariable]] = field(default_factory=dict)
    expresiones: dict[str, pulp.LpAffineExpression] = field(default_factory=dict)

    def nueva(self, grupo: str, llave: tuple, **kw) -> pulp.LpVariable:
        nombre = grupo + "_" + "_".join(str(x) for x in llave)
        v = pulp.LpVariable(nombre, **kw)
        self.var.setdefault(grupo, {})[llave] = v
        return v

    def solucion(self) -> dict[str, dict[tuple, float]]:
        """Valores de todas las variables (None se reporta como 0)."""
        return {g: {k: (v.varValue or 0.0) for k, v in d.items()} for g, d in self.var.items()}

    def valor(self, nombre_expr: str) -> float:
        return pulp.value(self.expresiones[nombre_expr])

    def tamano(self) -> dict[str, int]:
        vs = self.prob.variables()
        return {
            "variables": len(vs),
            "enteras": sum(1 for v in vs if v.cat == pulp.LpInteger and not (v.lowBound == 0 and v.upBound == 1)),
            "binarias": sum(1 for v in vs if v.cat == pulp.LpInteger and v.lowBound == 0 and v.upBound == 1),
            "restricciones": len(self.prob.constraints),
        }


def g(d: dict, *llave, defecto=0.0):
    """Lee un valor de un diccionario de solución con defecto 0 si la variable no existe."""
    return d.get(tuple(llave), defecto)
