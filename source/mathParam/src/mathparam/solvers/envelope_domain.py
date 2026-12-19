"""Finite search enclosure for a coercive two-variable objective on a nonnegative quadrant.

The exact-rational coefficient bounds and quadratic minorant are project-local
logic informed by interval analysis [Moore, Kearfott & Cloud 2009,
doi:10.1137/1.9780898717716]. No model bound is invented when the proof does
not apply. See ``resources/ALGORITHM-SOURCES.md``.
"""
from fractions import Fraction
import math

from ..logging_api import get_logger

log = get_logger(__name__)


def _interval(expression, variables):
    # Bound every polynomial coefficient by an exact rational pair. Powers and
    # products have nonnegative monomials in this orthant. |sin|, |cos| <= 1.
    op, args = expression.op, expression.args
    if op == "number":
        v = Fraction(expression.value)
        return {(0, 0): (v, v)}
    if op == "name" and expression.value in variables:
        return {variables[expression.value]: (1,1)}
    if op in ("sin", "cos"):
        return {(0,0): (-1, 1)}
    if op == "^" and args[1].op == "number" and args[1].value == 2:
        op, args = "*", (args[0], args[0])
    if op not in ("+", "-", "*"):
        raise ValueError
    a = _interval(args[0], variables)
    if len(args) == 1:
        return a if op == "+" else {k:(-hi,-lo) for k,(lo,hi) in a.items()}
    # Reusing the same subtree under a square must not double the work at
    # each level. Bound the size of exact intermediates as well as AST depth.
    b = a if args[0] is args[1] else _interval(args[1], variables)
    for coefficients in (a, b):
        for interval in coefficients.values():
            for v in interval:
                if max(v.numerator.bit_length(), v.denominator.bit_length()) > 16384:
                    raise ValueError
    result = {}
    if op == "*":
        for (i,j), (a0,a1) in a.items():
            for (r,s), (b0,b1) in b.items():
                k = i+r, j+s
                if sum(k)>2:
                    raise ValueError
                low,high = result.get(k,(0,0))
                values = (a0*b0,a0*b1,a1*b0,a1*b1)
                result[k] = low+min(values), high+max(values)
    else:
        for k in a.keys() | b.keys():
            left,right = a.get(k,(0,0)), b.get(k,(0,0))
            result[k] = ((left[0]+right[0], left[1]+right[1]) if op == "+" else
                         (left[0]-right[1], left[1]-right[0]))
    return result


def search_enclosure(model):
    """Return no enclosure rather than introduce a model bound without a proof."""
    if (len(model.parameters)!=2 or model.definitions or
            any(p.kind!="real" or p.lower is None or p.lower < 0 for p in model.parameters)):
        return None
    # Only everywhere-defined real polynomial/trigonometric compositions are admitted.
    pending = [model.objective]
    while pending:
        expr = pending.pop()
        if expr.op == "^":
            power = expr.args[1]
            if power.op != "number" or not power.value.is_integer() or not 1 <= power.value <= 8:
                return None
        elif expr.op not in ("sin","cos","+","-","*","name","number"):
            return None
        pending.extend(expr.args)
    px,py = model.parameters
    try:
        p = _interval(model.objective,{px.name:(1,0),py.name:(0,1)})
        if model.task == "maximize":
            p = {k:(-hi,-lo) for k,(lo,hi) in p.items()}
        x,y = Fraction(px.lower),Fraction(py.lower)
        upper = sum(hi*x**i*y**j for (i,j),(_,hi) in p.items())
        a,b,c,d,e,f = (p.get(k,(0,0))[0] for k in ((2,0),(1,1),(0,2),(1,0),(0,1),(0,0)))
        det = 4*a*c-b*b
        if a<=0 or c<=0 or det<=0:
            return None

        def bound(parameter, cross, direct, other):
            if parameter.upper is not None:
                return parameter.upper
            # Eliminate the other coordinate over all real numbers. The resulting
            # quadratic must exceed the feasible upper estimate AND be increasing.
            linear = 4*cross*direct-2*b*other
            constant = 4*cross*(f-upper)-other*other
            for exponent in range(512):
                edge = 1 << exponent
                if (edge > parameter.lower and 2*det*edge+linear > 0 and
                        det*edge*edge+linear*edge+constant>0):
                    return max(float(edge), parameter.start or 0., (parameter.search or (0.,0.))[1])
            raise ValueError
        limits = ((px.lower,bound(px,c,d,e)),(py.lower,bound(py,a,e,d)))
        if not all(math.isfinite(hi-lo) and math.isfinite(hi+lo) and hi>lo for lo,hi in limits):
            return None
        log.debug("derived positive-definite search enclosure for both axes")
        return limits
    except (ValueError, ArithmeticError):
        return None
