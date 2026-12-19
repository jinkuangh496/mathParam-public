"""Bounded mixed-domain extrema through SciPy differential evolution.

Differential evolution follows Storn & Price 1997
(doi:10.1023/A:1008202821328); constrained feasibility uses Lampinen's rule
(doi:10.1109/CEC.2002.1004459). The normalized real axes, integer decoding,
batch accounting and original-model checks are project-local. See
``resources/ALGORITHM-SOURCES.md``.
"""
import math
from time import perf_counter

import numpy as np
from scipy.optimize import NonlinearConstraint, differential_evolution

from ..logging_api import get_logger
from ..model import Diagnostic, InvalidTrial, Model, RunStopped
from .planning import MAX_GRID, MIXED_DE, Method, bounds

log = get_logger(__name__)
_POPULATION = 12


def validate_mixed_extrema(model: Model, method: Method) -> None:
    """Reject unsupported domains and excessive vectorized batches before allocating a population."""
    if (model.task not in ("minimize", "maximize") or model.dynamics is not None
            or method.algorithm != MIXED_DE or not method.free or not method.grid
            or len(method.initial) != len(model.expanded_parameters)):
        raise Diagnostic("E050", detail="mixed_domains")
    dimension = len(method.free) + len(method.grid)
    if dimension > 32:
        raise Diagnostic("E053", detail="global_dimensions")
    if any(c.op in ("<", ">") for c in model.constraints):
        raise Diagnostic("E050", detail="open_constraint_unsupported")
    if any(c.op not in ("<=", ">=") for c in model.constraints):
        raise Diagnostic("E050", detail="mixed_equality_unsupported")
    population = 1 << (_POPULATION*dimension-1).bit_length()  # Sobol rounds up to a power of two.
    if (2*population + 2) * (dimension + len(model.constraints) + 1) > 1_000_000:
        raise Diagnostic("E053", detail="population")
    sizes = dict(method.grid)
    for index, p in enumerate(model.expanded_parameters):
        if p.kind == "real":
            lo, hi = bounds(p)
            if not (math.isfinite(lo) and math.isfinite(hi)):
                raise Diagnostic("E050", p.span, "finite_bounds")
            if (index in method.free) != (hi > lo):
                raise Diagnostic("E050", p.span, "mixed_domains")
        elif p.kind in ("whole", "integer", "binary", "choice"):
            if p.kind == "choice":
                size = len(p.choices)
            else:
                lo, hi = bounds(p)
                if max(abs(lo), abs(hi)) >= 2**53:
                    raise Diagnostic("E026", p.span, "integer_precision")
                size = int(hi-lo)+1
            if not 1 <= size <= MAX_GRID or sizes.get(index, 1) != size:
                raise Diagnostic("E050", p.span, "mixed_domains")
        else:
            raise Diagnostic("E050", p.span, "mixed_domains")


def _unit(start, lo, hi):
    if start == lo:
        return 0.
    if start == hi:
        return 1.
    if not math.isfinite(hi-lo):
        return (start/2 - lo/2) / (hi/2 - lo/2)
    return (start-lo)/(hi-lo)


def _real(value, lo, hi):
    if not 0 <= value <= 1:
        raise Diagnostic("E056", detail="mixed_candidate")
    if value == 0:
        return lo
    if value == 1:
        return hi
    if lo < 0 < hi:
        return (1-value)*lo + value*hi
    return lo + value*(hi-lo) if value <= .5 else hi - (1-value)*(hi-lo)


class _Batch:
    """Share a measured objective and margins within a population, never across generations."""

    def __init__(self, model, method, evaluate, limit):
        self.direction = -1 if model.task == "maximize" else 1
        self.initial = method.initial
        self.evaluate = evaluate
        self.limit = limit
        self.parameters = model.expanded_parameters
        self.constraint_count = len(model.constraints)
        self.axes, self.limits, self.integral, self.x0 = [], [], [], []
        sizes = dict(method.grid)
        for i, p in enumerate(model.expanded_parameters):
            if i in method.free:
                self.axes.append((i, None))
                # Keep normalization inside [0,1]. An inverse transform based on
                # a rounded box midpoint can reject a valid endpoint in SciPy.
                self.limits.append((0., 1.))
                self.integral.append(False)
                self.x0.append(_unit(method.initial[i], p.lower, p.upper))
            elif i in sizes:
                if p.kind == "choice":
                    levels = p.choices
                    start = levels.index(method.initial[i])
                else:
                    lo, hi = bounds(p)
                    levels = range(int(lo), int(hi)+1)
                    start = int(method.initial[i])-levels.start
                self.axes.append((i, levels))
                self.limits.append((0, sizes[i]-1))
                self.integral.append(True)
                self.x0.append(start)
        self.active = {}
        self.previous = {}
        self.incumbent = None
        self.started = False
        self.best = self.fault = None
        self.requests = self.hits = 0

    def decode(self, vector):
        key = []
        for (index, levels), value in zip(self.axes, vector, strict=True):
            if levels is None:
                parameter = self.parameters[index]
                key.append(_real(float(value), parameter.lower, parameter.upper))
            else:
                if not float(value).is_integer() or not 0 <= value < len(levels):
                    raise Diagnostic("E056", detail="mixed_candidate")
                key.append(float(levels[int(value)]))
        return tuple(key)

    def measure(self, key):
        if self.fault is not None:
            raise self.fault
        if key in self.active:
            self.hits += 1
            return self.active[key]
        if self.requests >= self.limit:
            self.fault = RunStopped("limit")
            raise self.fault
        full = list(self.initial)
        for (index, _), value in zip(self.axes, key, strict=True):
            full[index] = value
        self.requests += 1
        try:
            point = self.evaluate(tuple(full))
        except InvalidTrial:
            # The host has already charged this invalid trial. Keep the
            # rejection local to the search and never retain it as a solution.
            self.active[key] = (math.inf, (-1.,) * self.constraint_count)
            return self.active[key]
        except Exception as exc:
            # Preserve the actual callback error even if SciPy translates a map error.
            self.fault = exc
            raise
        score = self.direction * point.objective
        if (not math.isfinite(score) or len(point.margins) != self.constraint_count
                or not all(map(math.isfinite, point.margins))):
            raise Diagnostic("E056", detail="mixed_candidate")
        if point.feasible and all(m >= 0 for m in point.margins):
            if self.best is None or score < self.direction*self.best.objective:
                self.best = point
        else:
            score = math.inf
        self.active[key] = (score, point.margins)
        return self.active[key]

    def begin(self):
        # Every new batch must make a real counted call, even for a collapsed
        # population. A cancelled run cannot spin on cached candidates.
        if self.started:
            self.previous, self.active = self.active, {}
        self.started = True

    def margins(self, vectors):
        if vectors.ndim == 1:
            # SciPy asks for the shape before the first batch, then rechecks
            # the incumbent when constructing intermediate and final results.
            key = self.decode(vectors)
            if not self.started:
                return np.asarray(self.measure(key)[1])
            record = self.active.get(key) or self.previous.get(key)
            if record is None and self.incumbent is not None and self.incumbent[0] == key:
                record = self.incumbent[1]
            if record is None:
                raise RuntimeError("unmeasured mixed constraint report")
            self.incumbent = (key, record)
            self.hits += 1
            return np.asarray(record[1])
        self.begin()
        return np.asarray([self.measure(self.decode(p))[1] for p in vectors.T]).T

    def objective(self, vectors):
        if not self.constraint_count:
            self.begin()
        return np.asarray([self.measure(self.decode(p))[0] for p in vectors.T])

    def finish_generation(self, x, convergence):
        # The per-generation result has now pinned the incumbent margins.
        self.previous = {}
        return False


def solve_mixed_extrema(model, method, evaluate, *, max_fe, seed):
    """Only the sign of the search score changes for maxima. Return a real evaluation."""
    from .scipy_adapter import Outcome
    validate_mixed_extrema(model, method)
    started = perf_counter()
    trial = _Batch(model, method, evaluate, max_fe)
    log.info("mixed DE start dimensions=%d constraints=%d budget=%d",
             len(trial.axes), trial.constraint_count, max_fe)
    try:
        # SciPy normalizes x0 internally. Preserve the exact requested start
        # even when inverse scaling would differ by one or more binary64 ulps.
        trial.measure(tuple(method.initial[i] for i, _ in trial.axes))
        constraints = (NonlinearConstraint(trial.margins, 0., np.inf),) if trial.constraint_count else ()
        result = differential_evolution(
            trial.objective, trial.limits, x0=trial.x0, integrality=trial.integral, constraints=constraints,
            rng=np.random.Generator(np.random.PCG64(seed)), init="sobol", popsize=_POPULATION,
            workers=1, vectorized=True, updating="deferred", callback=trial.finish_generation,
            polish=False, tol=0., atol=1e-12, maxiter=min(max_fe, 1000),
        )
        if trial.fault is not None:
            raise trial.fault
        if not result.success and trial.requests >= max_fe:
            raise RunStopped("limit")
    except Exception as exc:
        fault = exc if trial.fault is None else trial.fault
        if isinstance(fault, (Diagnostic, RunStopped)):
            log.info("mixed DE stopped code=%s requests=%d elapsed=%.6f",
                     fault.code, trial.requests, perf_counter()-started)
        else:
            log.exception("mixed DE failed requests=%d elapsed=%.6f", trial.requests, perf_counter()-started)
        if fault is not exc:
            raise fault from None
        raise
    success = bool(result.success and trial.best is not None and math.isfinite(result.fun))
    reason = "converged" if success else ("no_feasible" if trial.best is None else "not_converged")
    log.info("mixed DE end reason=%s requests=%d batches=%d hits=%d elapsed=%.6f",
             reason, trial.requests, result.nfev, trial.hits, perf_counter()-started)
    return Outcome(trial.best, success, reason, nfev=int(result.nfev), cache_hits=trial.hits)
