"""Scalar rates and objectives specialized from the same closed arithmetic instructions."""
from math import isfinite
from operator import add, itemgetter, mul, neg, pos, sub, truediv

import numpy as np

from .model import Diagnostic


# Use ordinary binary64 operators for arithmetic. Preserve NumPy's transcendental
# functions and power on the scalar path so integrator step decisions remain stable.
_SIMPLE = {np.add: add, np.subtract: sub, np.multiply: mul, np.divide: truediv,
           np.negative: neg, np.positive: pos, np.abs: abs}
_UFUNCS = {np.power, np.sin, np.cos, np.tan, np.exp, np.log, np.sqrt,
           np.sinh, np.cosh, np.tanh, np.arcsin, np.arccos, np.arctan}


def _operation(op, args, span):
    function = _SIMPLE.get(op, op)
    first = args[0]
    second = args[1] if len(args) > 1 else None

    def apply(scope):
        try:
            value = (function(first(scope)) if second is None
                     else function(first(scope), second(scope)))
        except (ArithmeticError, ValueError):
            raise Diagnostic("E051", span) from None
        if not isfinite(value):
            raise Diagnostic("E051", span)
        return float(value)
    return apply


def _scalar(formula):
    stack = []
    for kind, operand, span in formula.instructions:
        if kind == "const" and isinstance(operand, np.float64):
            stack.append(lambda scope, v=float(operand): v)
        elif kind == "load":
            stack.append(itemgetter(operand))
        elif kind in ("one", "two") and (operand in _SIMPLE or operand in _UFUNCS):
            width = 1 if kind == "one" else 2
            stack[-width:] = [_operation(operand, stack[-width:], span)]
        else:
            return None
    return stack[0]


def scalar_formulas(formulas):
    """Share definitions within one evaluation. Return None for unsupported operations."""
    definitions = {}
    outputs = []
    for formula in formulas:
        for name, step in formula.steps:
            if name not in definitions:
                definitions[name] = _scalar(step)
                if definitions[name] is None:
                    return None
        rate = _scalar(formula.body)
        if rate is None:
            return None
        outputs.append(rate)

    def apply(scope):
        try:
            for name, step in definitions.items():
                scope[name] = step(scope)
            return [fn(scope) for fn in outputs]
        except KeyError as issue:
            raise Diagnostic("E021", detail=str(issue.args[0])) from None
    return apply


# The IVP and objective evaluators both operate on a private scope for each call.
scalar_rates = scalar_formulas
