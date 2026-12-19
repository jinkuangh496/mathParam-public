"""Bounded scalar optimization with a separable sine or cosine modulation.

This is a mathParam-composed strategy. Its envelope search calls SciPy
DIRECT, differential evolution and L-BFGS-B; phase projection calls SLSQP;
the final original-objective polish calls Nelder-Mead. The expression split
and exact rational enclosure are project-local. See
``resources/ALGORITHM-SOURCES.md`` for original papers and component links.
"""
from dataclasses import dataclass, replace
import math
from time import perf_counter

from ..logging_api import get_logger
from ..model import Diagnostic, Expr, InvalidTrial, Model, RunStopped

log = get_logger(__name__)
ALGORITHM = "scipy.oscillatory"
_AMBIGUOUS = object()


@dataclass(frozen=True, slots=True)
class _NoPolish:
    success: bool = False
    status: int = 2
    nfev: int = 0
    fun: float = math.inf


@dataclass(frozen=True, slots=True)
class Oscillation:
    base: Expr
    amplitude: Expr
    phase: Expr
    wave: str
    enclosure: tuple = ()


def _split(expr, symbols):
    """Return dependence (constant, affine, nonlinear) and one isolatable modulation."""
    op = expr.op
    if op == "name":
        return symbols.get(expr.value, (0, None))
    parts = [_split(child, symbols) for child in expr.args]
    degrees = [part[0] for part in parts]
    if not any(degrees):
        return 0, None
    if op in ("sin", "cos") and degrees[0] == 2:
        return 2, Oscillation(Expr("number", 0.), Expr("number", 1.), expr.args[0], op)
    if op in ("+", "-"):
        degree = max(degrees)
    elif op == "*":
        degree = min(2, sum(degrees))
    elif op == "/" and degrees[1] == 0:
        degree = degrees[0]
    elif op == "^" and expr.args[1].op == "number" and expr.args[1].value in (0, 1):
        degree = degrees[0] if expr.args[1].value == 1 else 0
    else:
        degree = 2

    carriers = [(i, part) for i, (_, part) in enumerate(parts) if part is not None]
    if not carriers:
        return degree, None
    if len(carriers) != 1 or op not in ("+", "-", "*", "/"):
        return degree, _AMBIGUOUS
    i, term = carriers[0]
    if term is _AMBIGUOUS or (op == "/" and i != 0):
        return degree, _AMBIGUOUS

    def substitute(replacement):
        children = list(expr.args)
        children[i] = replacement
        return replace(expr, args=tuple(children))

    amplitude = term.amplitude
    if op in ("*", "/"):
        amplitude = substitute(amplitude)
    elif op == "-" and (i == 1 or len(parts) == 1):
        amplitude = Expr("-", args=(amplitude,), span=expr.span)
    return degree, replace(term, base=substitute(term.base), amplitude=amplitude)


def prepare_oscillatory(model: Model) -> Oscillation | None:
    """Detect structure only. No objective probes or speculative numerical substitutions."""
    if (model.task not in ("minimize", "maximize") or model.objective is None
            or model.constraints or model.equations or model.dynamics is not None):
        return None
    enclosure = ()
    if any(p.upper is None for p in model.parameters):
        from .envelope_domain import search_enclosure
        enclosure = search_enclosure(model)
        if not enclosure:
            return None
    symbols = {}
    for i, parameter in enumerate(model.parameters):
        lo, hi = enclosure[i] if enclosure else (parameter.lower, parameter.upper)
        if (parameter.kind != "real" or parameter.binding != "global" or lo is None or hi is None
                or not (lo <= hi and math.isfinite(hi-lo))):
            return None
        symbols[parameter.name] = (int(hi > lo), None)
    if not 1 <= sum(degree for degree, _ in symbols.values()) <= 12:
        return None
    for name, definition in model.definitions:
        symbols[name] = _split(definition, symbols)
    _, spec = _split(model.objective, symbols)
    if not isinstance(spec, Oscillation):
        return None
    # A chain of derived variables can make a substituted expression deeper than
    # any one source statement. Reject it before passing it to the formula compiler.
    pending = [(node, 1) for node in (spec.base, spec.amplitude, spec.phase)]
    while pending:
        node, depth = pending.pop()
        if depth > 128:
            return None
        pending.extend((child, depth+1) for child in node.args)
    return replace(spec, enclosure=enclosure)


def _axis_grid(model, spec):
    """Find extrema of axis-aligned waves on a positive-definite envelope."""
    if len(model.parameters) != 2:
        return ()
    enclosure = spec.enclosure
    if not enclosure:
        # A supplied finite box can have the same structure as a derived
        # enclosure. Verify it by the same algebra without changing either bound.
        from .envelope_domain import search_enclosure
        enclosure = search_enclosure(model)
        if not enclosure:
            return ()
    names = {p.name: i for i, p in enumerate(model.parameters)}
    waves = [set(), set()]
    pending = [spec.base, spec.amplitude]
    while pending:
        node = pending.pop()
        if node.op in ("sin", "cos"):
            arg = node.args[0]
            if arg.op != "name" or arg.value not in names:
                return ()
            waves[names[arg.value]].add(node.op)
        else:
            pending.extend(node.args)
    if any(len(w) != 1 for w in waves):
        return ()
    axes = []
    for functions, (lo, hi) in zip(waves, enclosure, strict=True):
        if not 2*math.pi <= hi-lo <= 64*math.pi or math.ulp(hi) >= 0.01:
            return ()
        offset = math.pi/2 if "sin" in functions else 0.
        first = math.ceil((lo-offset)/math.pi)
        last = math.floor((hi-offset)/math.pi)
        levels = (offset + i*math.pi for i in range(first, last+1))
        axes.append((lo, *(v for v in levels if lo < v < hi), hi))
    if len(axes[0])*len(axes[1]) > 1536:
        return ()
    return tuple((x, y) for x in axes[0] for y in axes[1])


class _Samples:
    """All subproblems share one callback and the same full, measured objective."""
    def __init__(self, model, initial, evaluate, max_fe):
        self.direction = -1 if model.task == "maximize" else 1
        self.evaluate, self.initial, self.max_fe = evaluate, initial, max_fe
        self.free = [i for i, p in enumerate(model.parameters) if p.lower != p.upper]
        self.bounds = [(model.parameters[i].lower, model.parameters[i].upper) for i in self.free]
        self.used = 0
        self.fault = None
        self.best = self.anchor = None
        self.lower = math.inf
        self.highest = -math.inf

    def coordinates(self, point):
        return [point.parameters[i] for i in self.free]

    def sample(self, vector):
        if self.fault is not None:
            raise self.fault
        if self.used >= self.max_fe:
            self.fault = RunStopped("limit")
            raise self.fault
        full = list(self.initial)
        for i, value in zip(self.free, vector, strict=True):
            full[i] = float(value)
        self.used += 1
        try:
            point = self.evaluate(tuple(full))
        except InvalidTrial:
            return None
        except Exception as exc:
            # DE's population mapper can turn callback TypeError and ValueError
            # into a map-signature error. Keep the original exception object.
            self.fault = exc
            raise
        return self.record(point)

    def record(self, point):
        base, amplitude, phase = point.components
        lower = self.direction*base - abs(amplitude)
        if not point.feasible or not all(map(math.isfinite, (lower, amplitude, phase, point.objective))):
            raise Diagnostic("E056", detail="oscillatory")
        # A flat envelope supplies no location information. Else keep the first
        # minimum, avoiding jitter between rounded ties near a smooth optimum.
        self.highest = max(self.highest, lower)
        if (lower < self.lower or
                (lower == self.lower == self.highest
                 and self.direction*point.objective < self.direction*self.anchor.objective)):
            self.lower, self.anchor = lower, point
        if self.best is None or self.direction*point.objective < self.direction*self.best.objective:
            self.best = point
        return point

    def seeds(self, vertices):
        from ..model import Evaluation
        import numpy as np
        costs = []
        if not hasattr(self.evaluate, "waves"):
            costs = [self.envelope(v) for v in vertices]
        else:
            for start in range(0, len(vertices), 128):
                group = vertices[start:start+128]
                if self.used+len(group) > self.max_fe:
                    raise RunStopped("limit")
                self.used += len(group)
                try:
                    values, base, amplitude, phase = self.evaluate.waves(np.asarray(group))
                except InvalidTrial:
                    costs.extend([math.inf] * len(group))
                    continue
                for x, y, b, a, p in zip(group, values, base, amplitude, phase, strict=True):
                    if not all(math.isfinite(float(v)) for v in (y, b, a, p)):
                        costs.append(math.inf)
                        continue
                    point = Evaluation(x, float(y), components=(float(b), float(a), float(p)))
                    self.record(point)
                    costs.append(self.direction*float(b) - abs(float(a)))
        order = np.argsort(costs, kind="stable")
        return tuple(vertices[j] for j in order[:3] if math.isfinite(float(costs[j])))

    def envelope(self, vector):
        point = self.sample(vector)
        if point is None:
            return math.inf
        base, amplitude, _ = point.components
        return self.direction*base - abs(amplitude)

    def objective(self, vector):
        point = self.sample(vector)
        return math.inf if point is None else self.direction*point.objective


def _targets(wave, direction, amplitude, phase):
    """Extrema of the carrier minimizing the signed term, ordered by phase distance."""
    if amplitude == 0 or math.ulp(phase) >= math.pi:
        return ()
    positive = direction*amplitude < 0
    if wave == "sin":
        offset = math.pi/2 if positive else -math.pi/2
    else:
        offset = 0. if positive else math.pi
    nearest = offset + round((phase-offset)/math.tau)*math.tau
    return tuple(sorted((nearest, nearest-math.tau, nearest+math.tau), key=lambda y: abs(y-phase)))


def _search(samples, spec, seed, vertices=()):
    import numpy as np
    from scipy.optimize import differential_evolution, direct, minimize

    bounds, limit = samples.bounds, samples.max_fe
    samples.sample([samples.initial[i] for i in samples.free])
    starts = ()
    if vertices and 3*len(vertices) < limit and limit >= 2048:
        # A coercive envelope may have many comparable wells. Search both
        # signs of every wave and both boundaries, then refine distinct wells.
        starts = samples.seeds(vertices)
        log.debug("axis grid points=%d starts=%d", len(vertices), len(starts))
    if not starts:
        # DIRECT covers separated smooth basins. Its maxfun is only a target; the
        # host callback enforces the exact FE ceiling, even inside a subdivision.
        if limit >= 256:
            direct(samples.envelope, bounds, maxfun=min(limit//5, 1024), locally_biased=False)
        width = len(bounds)
        population = max(6, (64 if limit >= 1024 else 16) // width)
        size = 1 << (population*width-1).bit_length()  # SciPy's Sobol population rounding.
        iterations = min(60, limit//(2*size) - 1)
        if iterations >= 1:
            differential_evolution(
                samples.envelope, bounds,
                x0=samples.coordinates(samples.anchor) if samples.anchor is not None else None,
                init="sobol",
                popsize=population, maxiter=iterations, tol=1e-9, atol=0, polish=False,
                workers=1, rng=np.random.Generator(np.random.PCG64(seed)),
            )
        if samples.anchor is not None:
            starts = (samples.coordinates(samples.anchor),)
    local = None
    for x0 in starts:
        local = minimize(samples.envelope, x0, method="L-BFGS-B",
                         jac="3-point", bounds=bounds,
                         options=dict(maxiter=60, ftol=1e-15, gtol=1e-10))

    anchor = samples.anchor
    if anchor is None or samples.best is None:
        log.debug("oscillatory envelope stage calls=%d status=no_valid_start projections=0",
                  samples.used)
        return _NoPolish(nfev=samples.used)
    _, amplitude, phase = anchor.components
    targets = _targets(spec.wave, samples.direction, amplitude, phase)
    log.debug("oscillatory envelope stage calls=%d status=%s projections=%d",
              samples.used, local.status if local is not None else "seeded", len(targets))
    for target in targets:
        # Once the measured envelope is attained to rounding precision,
        # skip redundant nearby projections and polish the original objective.
        magnitude = max(abs(samples.anchor.components[0]), abs(samples.anchor.components[1]))
        if abs(samples.direction*samples.best.objective - samples.lower) <= 8*math.ulp(magnitude):
            break
        scale = max(1., abs(phase))

        def distance(vector):
            point = samples.sample(vector)
            return math.inf if point is None else (point.components[2] - target) / scale

        projected = minimize(samples.envelope, samples.coordinates(anchor),
                             constraints=({"type": "eq", "fun": distance},),
                             bounds=bounds, method="SLSQP", jac="3-point",
                             options=dict(ftol=1e-12, maxiter=32, workers=1))
        log.debug("oscillatory projection calls=%d status=%s", samples.used, projected.status)
    # Polish the best original value. A lower envelope alone is not a result.
    return minimize(samples.objective, samples.coordinates(samples.best),
                    method="Nelder-Mead", bounds=bounds,
                    options=dict(fatol=1e-12, xatol=1e-10, maxiter=300, adaptive=True))


def solve_oscillatory(model, spec, evaluate, *, max_fe, seed, initial=None):
    """The host counts each call and produces Evaluation.components in the original direction."""
    from .scipy_adapter import Outcome
    if not isinstance(spec, Oscillation) or spec != prepare_oscillatory(model):
        raise Diagnostic("E050", detail="oscillatory_structure")
    if initial is None:
        from .planning import prepare
        initial = prepare(model).initial
    started = perf_counter()
    samples = _Samples(model, initial, evaluate, max_fe)
    if spec.enclosure:
        samples.bounds = [spec.enclosure[i] for i in samples.free]
    log.info("oscillatory start dimensions=%d budget=%d", len(samples.free), max_fe)
    try:
        polished = _search(samples, spec, seed, _axis_grid(model, spec))
        if samples.fault is not None:
            raise samples.fault
    except Exception as exc:
        fault = exc if samples.fault is None else samples.fault
        if isinstance(fault, (Diagnostic, RunStopped)):
            log.info("oscillatory stopped code=%s calls=%d elapsed=%.6fs",
                     fault.code, samples.used, perf_counter()-started)
        else:
            log.exception("oscillatory failed calls=%d elapsed=%.6fs", samples.used, perf_counter()-started)
        if fault is not exc:
            raise fault from None
        raise
    log.info("oscillatory end calls=%d status=%s elapsed=%.6fs",
             samples.used, polished.status, perf_counter()-started)
    finite = getattr(polished, "fun", math.inf)
    converged = bool(polished.success and samples.best is not None
                     and finite is not None and math.isfinite(float(finite)))
    return Outcome(samples.best, converged,
                   "converged" if converged else "not_converged",
                   nfev=int(polished.nfev), scipy_status=int(polished.status))
