"""Resolve a numeric method and its starting points without evaluating a model.

Registered selectors map to SciPy 1.18.1 calls or mathParam composites:
TRF [Branch, Coleman & Li 1999, doi:10.1137/S1064827595289108],
SLSQP [Kraft 1988], and the other requests documented in
``resources/ALGORITHM-SOURCES.md``. This module performs selection only and
does not reproduce an external optimizer.
"""
from dataclasses import dataclass
import math
import sys

from ..model import Diagnostic, Model, Parameter


TRF = "scipy.least_squares.trf"
TRF_SCALED = "scipy.least_squares.trf.scaled"
ROOTS = "scipy.least_squares.trf.multistart"
ROOT_ONCE = "scipy.least_squares.trf.single"
SLSQP = "scipy.minimize.slsqp"
BRUTE = "scipy.brute"
PROFILE = "scipy.brute+least_squares.trf"
MIXED = "scipy.differential_evolution+least_squares.trf"
MIXED_DE = "scipy.differential_evolution.integral"
OSCILLATORY = "scipy.oscillatory"
MPDE = "mathparam.mpde"
MAX_GRID = 100_000  # Before SciPy allocates a bounded discrete mesh.
POPULATION = 5  # SciPy multiplier per free discrete coordinate.


@dataclass(frozen=True, slots=True)
class Method:
    algorithm: str
    initial: tuple[float, ...]
    free: tuple[int, ...] = ()
    grid: tuple[tuple[int, int], ...] = ()  # (parameter position, cardinality)
    candidates: int | None = None
    starts: tuple[tuple[float, ...], ...] = ()
    oscillation: object = None
    explicit: tuple[bool, ...] = ()


def bounds(p: Parameter) -> tuple[float, float]:
    if p.kind == "binary":
        return 0.0, 1.0
    lo = -math.inf if p.lower is None else p.lower
    hi = math.inf if p.upper is None else p.upper
    if p.kind in ("whole", "integer"):
        if not (math.isfinite(lo) and math.isfinite(hi)):
            raise Diagnostic("E050", p.span, "finite_integer_domain_required")
        if max(abs(lo), abs(hi)) > 2**53:
            raise Diagnostic("E050", p.span, "integer_precision")
        return math.ceil(lo), math.floor(hi)
    return lo, hi


def from_lower_bound(lo):
    """Finite seed even if adding half the magnitude would exceed binary64."""
    step = max(1.0, abs(lo) * 0.5)
    if lo > 0:
        step = min(step, (sys.float_info.max - lo) * 0.5)
    return lo + step


def _center(lo, hi):
    # Use zero only strictly inside the interval. Starting TRF at a zero endpoint
    # can give it a near-zero first trust radius after SciPy moves it just inside.
    if lo == hi:
        return lo
    if lo < 0 < hi:
        return 0.0
    if not math.isfinite(hi):
        return from_lower_bound(lo)
    if not math.isfinite(lo):
        return -from_lower_bound(-hi)
    return lo * 0.5 + hi * 0.5


def _dimension(p: Parameter):
    """Return a legal initial value and cardinality. None denotes a free real."""
    if p.kind == "choice":
        if len(p.choices) > MAX_GRID:
            raise Diagnostic("E050", p.span, "discrete_axis_limit")
        if not p.choices or len(set(p.choices)) != len(p.choices) or not all(map(math.isfinite, p.choices)):
            raise Diagnostic("E026", p.span, p.name)
        value = p.choices[0] if p.start is None else p.start
        if value not in p.choices:
            raise Diagnostic("E026", p.span, p.name)
        return float(value), len(p.choices)
    if p.kind not in ("real", "whole", "integer", "binary"):
        raise Diagnostic("E050", p.span, "unsupported_domain")
    lo, hi = bounds(p)
    left, right = p.search or (lo, hi)
    if p.kind != "real":
        left, right = math.ceil(left), math.floor(right)
    if not lo <= left <= right <= hi:
        raise Diagnostic("E026", p.span, p.name)
    value = p.start
    if value is None:
        value = _center(left, right)
        if p.kind != "real":
            value = math.floor(value)
    if not math.isfinite(value) or not lo <= value <= hi:
        raise Diagnostic("E026", p.span, p.name)
    if p.kind == "real":
        return float(value), 1 if lo == hi else None
    if not float(value).is_integer():
        raise Diagnostic("E026", p.span, p.name)
    return float(value), int(hi - lo) + 1


def _starts(parameters, initial, free):
    """Break symmetry in either direction, never turning a search interval into a bound."""
    starts = [initial]
    for direction in (1, -1):
        point = list(initial)
        for i, position in enumerate(free):
            param = parameters[position]
            left, right = param.search or bounds(param)
            sign = direction if i % 2 == 0 else -direction
            edge = right if sign > 0 else left
            value = point[position]
            if not left <= value <= right:
                value = _center(left, right)
            trial = (0.5 * value + 0.5 * edge if math.isfinite(edge)
                     else value + sign * max(1.0, abs(value) * 0.5))
            point[position] = trial if math.isfinite(trial) else value
        if tuple(point) not in starts:
            starts.append(tuple(point))
    return tuple(starts)


def prepare(model: Model, requested=None) -> Method:
    from .advanced import ADVANCED
    name = requested or model.strategy.method
    if name in ADVANCED:
        from .adaptive_domain import prepare_mpde
        from dataclasses import replace
        return replace(prepare_mpde(model), algorithm=ADVANCED[name])
    if name is None and model.parameter_constraints and model.task in {
            "fit", "solve", "feasible", "minimize", "maximize"}:
        from .adaptive_domain import prepare_mpde
        return prepare_mpde(model)
    if name == "mpde":
        from .adaptive_domain import prepare_mpde
        return prepare_mpde(model)
    if name in ("milp", "lattice"):
        from .discrete_search import prepare_discrete
        return prepare_discrete(model, name)
    if model.task == "simulation" and model.dynamics is not None and not model.parameters:
        return Method("direct", ())
    if model.task not in ("calculate", "fit", "solve", "minimize", "maximize", "feasible"):
        raise Diagnostic("E050", detail="unsupported_task")
    if any(relation.op not in ("=", ">=", "<=", "<", ">") for relation in model.constraints):
        raise Diagnostic("E050", detail="unsupported_constraint")
    values, free, grid = [], [], []
    count = 1
    for i, parameter in enumerate(model.expanded_parameters):
        value, cardinality = _dimension(parameter)
        values.append(value)
        if cardinality is None:
            free.append(i)
        elif cardinality > 1:
            if cardinality > MAX_GRID:
                raise Diagnostic("E050", parameter.span, "discrete_axis_limit")
            grid.append((i, cardinality))
            count = min(2**53, count * cardinality)
    initial = tuple(values)
    if model.task == "calculate" or not (grid or free):
        return Method("direct", initial)
    if grid:
        if free and model.task in ("minimize", "maximize"):
            from .mixed_extrema import validate_mixed_extrema
            selected = Method(MIXED_DE, initial, tuple(free), tuple(grid), count if count < 2**53 else None)
            validate_mixed_extrema(model, selected)
            return selected
        if free and (model.task != "fit" or model.constraints):
            raise Diagnostic("E050", detail="mixed_domain_requires_unconstrained_fit")
        if count > MAX_GRID:
            if not free:
                raise Diagnostic("E050", detail="discrete_grid_limit")
            if POPULATION * len(grid)**2 > 1_000_000:
                raise Diagnostic("E053", detail="population")
            # The Cartesian product is metadata only. Never allocate this mesh.
            return Method(MIXED, initial, tuple(free), tuple(grid), count if count < 2**53 else None)
        return Method(PROFILE if free else BRUTE, initial, tuple(free), tuple(grid), count)
    if model.task == "solve":
        # Relations are checked on roots of the unmodified equations, never relaxed.
        starts = _starts(model.expanded_parameters, initial, free)
        return Method(ROOTS, initial, tuple(free), starts=starts)
    if any(relation.op in ("<", ">") for relation in model.constraints):
        raise Diagnostic("E050", detail="open_constraint_unsupported")
    algorithm = TRF if model.task == "fit" and not (model.constraints or model.parameter_constraints) else SLSQP
    return Method(algorithm, initial, tuple(free))
