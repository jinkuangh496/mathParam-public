"""Bounded, closed-expression calculus. Never use an external process or text evaluator."""
from dataclasses import dataclass, field
from math import isfinite
import numpy as np

from .model import Diagnostic, Expr, RunStopped


@dataclass
class AnalysisWork:
    limit: int = 20_000
    cancel: object = None
    used: int = 0
    notes: list = field(default_factory=list)
    rhs: object = None

    def count(self):
        if self.cancel is not None and self.cancel.is_set():
            raise RunStopped("cancelled")
        if self.used >= self.limit:
            raise RunStopped("analysis_limit")
        self.used += 1


def _literal(value):
    return Expr("number", float(value))


def _call(op, *args):
    return Expr(op, args=args)


def _constant(node):
    return node.op != "local" and all(_constant(child) for child in node.args)


def _derivative(node):
    """Differentiate a scalar expression tree without reordering the original model."""
    if node.op == "number":
        return _literal(0)
    if node.op == "local":
        return _literal(1)
    op = node.op
    a, *rest = node.args
    da = _derivative(a)
    if op in ("+", "-"):
        return _call(op, da, _derivative(rest[0])) if rest else _call(op, da)
    if op in ("*", "/", "^"):
        b = rest[0]
        if op == "^" and _constant(b):
            # Do not introduce log(a) for a constant exponent, including -(2) or 1+1.
            # Compute the factor at evaluation time, never while checking the source.
            return _call("*", _call("_power_factor", a, b), da)
        db = _derivative(b)
        if op == "*":
            return _call("+", _call("*", da, b), _call("*", a, db))
        if op == "/":
            return _call("/", _call("-", _call("*", da, b), _call("*", a, db)), _call("^", b, _literal(2)))
        return _call("*", node, _call("+", _call("*", db, _call("log", a)),
                                     _call("*", b, _call("/", da, a))))
    if op == "sin":
        return _call("*", _call("cos", a), da)
    if op == "cos":
        return _call("*", _call("-", _call("sin", a)), da)
    if op == "log":
        return _call("/", da, a)
    if op == "exp":
        return _call("*", node, da)
    if op == "sqrt":
        return _call("/", da, _call("*", _literal(2), node))
    if op == "abs":
        return _call("*", _call("/", a, node), da)
    raise Diagnostic("E050", node.span, "derivative")


def _size(expr):
    size = 0
    stack = [(expr, 0)]
    while stack:
        current, depth = stack.pop()
        size += 1
        if size > 16384 or depth > 192:
            raise Diagnostic("E053", expr.span, "derivative")
        stack.extend((child, depth+1) for child in current.args)


def compile_calculus(node, compile_body):
    expression, *args = node.args
    local = node.value
    body, names = compile_body(expression)
    limits = [compile_body(arg) for arg in args]
    for _, dependencies in limits:
        names.update(dependencies)
    if node.op == "rootof":
        from scipy.optimize import brentq
        from .logging_api import get_logger
        log = get_logger(__name__)
        log.debug("compile bracketed root variable=%s dependencies=%d", local, len(names))

        def root(scope, work):
            # Evaluate one independent bracket per observation. Only the two
            # limits and referenced names are broadcast, never the entire table.
            keys = tuple(names)
            arrays = np.broadcast_arrays(*(evaluate(scope, work) for evaluate, _ in limits),
                                         *(scope[k] for k in keys))
            result = np.empty(arrays[0].shape, dtype=float)
            for index in np.ndindex(result.shape):
                lo, hi, *params = (item[index] for item in arrays)
                if not np.isfinite(lo) or not np.isfinite(hi) or not lo < hi:
                    raise Diagnostic("E056", node.span, "root_interval")
                frame = dict(zip(keys, params))
                def residual(value):
                    if work.cancel is not None and work.cancel.is_set():
                        raise RunStopped("cancelled")
                    frame[local] = np.float64(value)
                    y = float(body(frame, work))
                    if not isfinite(y):
                        raise Diagnostic("E056", node.span, "root_nonfinite")
                    return y
                try:
                    answer = brentq(residual, lo, hi, xtol=1e-13, rtol=1e-14, maxiter=128)
                except (ValueError, RuntimeError) as exc:
                    if isinstance(exc, (RunStopped, Diagnostic)):
                        raise
                    raise Diagnostic("E056", node.span, "root_bracket") from None
                # A sign change at a pole is not a solution.
                if abs(residual(answer)) > 1.e-8:
                    raise Diagnostic("E056", node.span, "root_residual")
                result[index] = answer
            return result if result.ndim else result[()]

        return root, names
    if node.op == "derivative":
        if names:
            raise Diagnostic("E021", node.span)
        derivative = _derivative(expression)
        _size(derivative)
        formula, _ = compile_body(derivative)

    def calculate(scope, work):
        frame = {name:scope[name] for name in names}
        values = [evaluate(scope, work) for evaluate, _ in limits]
        if not all(np.isfinite(v).all() for v in values):
            raise Diagnostic("E056", node.span)

        def sample(function, x):
            work.count()
            y = float(function({**frame, local: x}, work))
            if not isfinite(y):
                raise Diagnostic("E056", node.span)
            return y

        before = work.used
        if node.op == "derivative":
            # A derivative at a point outside the original function's domain is invalid.
            sample(body, values[0])
            value = sample(formula, values[0])
            info = dict(method="symbolic", at=values[0])
        elif any(np.ndim(v) for v in (*values, *frame.values())):
            from scipy.integrate import quad_vec
            lo, hi = values
            width = hi-lo

            def on_unit(u):
                work.count()
                v = body({**frame, local:lo+u*width}, work)*width
                if not np.isfinite(v).all():
                    raise Diagnostic("E056", node.span)
                return v

            value, error, info_vec = quad_vec(on_unit, 0., 1., epsrel=1e-10, epsabs=1e-11,
                                               limit=128, workers=1, full_output=True)
            if not info_vec.success or not isfinite(error) or info_vec.neval != work.used-before:
                raise Diagnostic("E051", node.span, "quadrature")
            info = dict(method="scipy.integrate.quad_vec", error=float(error))
        else:
            from scipy.integrate import quad
            outcome = quad(lambda x: sample(body, x), *values, full_output=1, limit=128,
                           epsabs=1e-11, epsrel=1e-11)
            if len(outcome) != 3:
                raise Diagnostic("E051", node.span, "quadrature")
            value, error, result = outcome
            if not isfinite(value) or not isfinite(error) or result["neval"] != work.used - before:
                raise Diagnostic("E056", node.span, "quadrature")
            info = dict(method="scipy.integrate.quad", interval=values, error=error)
        work.notes.append(dict(operation=node.op, variable=local, calls=work.used - before, **info))
        return value

    return calculate, names
