"""Dispatch registered solvers using the host's full, counted evaluation callback.

The dispatched SciPy methods are calls into the pinned SciPy 1.18.1 backend,
not copied implementations. Original papers, wrapper responsibilities and
project-composed strategies are listed in ``resources/ALGORITHM-SOURCES.md``.
"""
from collections import OrderedDict
from dataclasses import dataclass
import math
from time import perf_counter

from ..logging_api import get_logger
from ..model import Diagnostic, Evaluation, InvalidTrial, Model, RunStopped
from .planning import (MPDE, BRUTE, MIXED, MIXED_DE, OSCILLATORY, POPULATION, PROFILE, ROOTS, ROOT_ONCE,
                       SLSQP, TRF, TRF_SCALED, Method, bounds)
from .extrema import GLOBAL, LOCAL, solve_extremum
from .advanced import ADVANCED, ALGORITHM_NAMES, DISPLAY_NAMES, minimize_named


log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Outcome:
    point: Evaluation | None
    converged: bool
    reason: str
    roots: tuple[Evaluation, ...] = ()
    proven: bool = False
    nfev: int | None = None
    njev: int | None = None
    scipy_status: int | None = None
    feasible_count: int | None = None
    cache_hits: int = 0
    backend: dict | None = None


def _cost(model, point):
    return -point.objective if model.task == "maximize" else point.objective


def _direct(model, method, evaluate):
    point = evaluate(method.initial)
    is_equation = model.task == "solve"
    found = point.feasible and (not is_equation or point.is_root)
    reason = "converged" if found else ("no_root" if is_equation else "no_feasible")
    return Outcome(point, found, reason, (point,) if found and is_equation else (),
                   proven=True, feasible_count=int(point.feasible))


class _Samples:
    """Retain only the latest trial, the accepted iterate and a verified equation root."""

    def __init__(self, method, initial, evaluate, constraint_count, limits=(), direction=1):
        self.free, self.initial, self.evaluate = method.free, initial, evaluate
        self.latest = self.accepted = None
        self.root = None
        self.differencing = False
        self.hits = 0
        self.reject_invalid_trial = False
        self.bounds = limits
        self.direction = direction
        self.residual_fit = method.algorithm != SLSQP
        # SLSQP asks for margins separately at the same finite-difference stencil.
        # Keep only the margins, capped by stencil size and the scalar trace limit.
        width = len(self.free)
        self.limit = min(width + 2, max(1, 500_000 // (width + constraint_count)))
        self.margins = OrderedDict()

    def serial(self, function, vectors):
        """SciPy's map-like workers hook, used exclusively for numerical differences."""
        for vector in vectors:
            self.differencing = True
            try:
                value = function(vector)
            except InvalidTrial as failure:
                if self.latest is None:
                    raise
                value = self._inward_difference(function, vector, failure)
            finally:
                self.differencing = False
            yield value

    def _inward_difference(self, function, vector, failure):
        """Recover a missing Jacobian sample using a measured one-sided slope.

        The extrapolated ordinate belongs only to SciPy's difference stencil.
        Neither the host nor the retained iterate cache ever sees it as data.
        """
        import numpy as np
        key, point = self.latest
        base = np.asarray(key)
        axes = np.flatnonzero(vector != base)
        if len(axes) != 1:
            raise failure
        i = int(axes[0])
        h = float(vector[i] - base[i])
        lower, upper = self.bounds[i]
        for scale in (-1., .5, -.5, .125, -.125, .015625, -.015625):
            trial = base.copy()
            trial[i] += h * scale
            delta = float(trial[i] - base[i])
            if not delta or not lower <= trial[i] <= upper:
                continue
            try:
                y = np.asarray(function(trial), dtype=float)
            except InvalidTrial:
                continue
            y0 = np.asarray(point.weighted if self.residual_fit else self.direction * point.objective)
            with np.errstate(over="ignore", invalid="ignore"):
                estimate = y0 + (y-y0)*(h/delta)
            if np.isfinite(estimate).all():
                return estimate
        raise failure

    def _evaluate(self, key):
        full = list(self.initial)
        for i, value in zip(self.free, key, strict=True):
            full[i] = value
        return self.evaluate(tuple(full))

    def _retain(self, key, point):
        self.latest = (key, point)
        if self.accepted is None:
            self.accepted = self.latest

    def residual(self, vector):
        key = tuple(map(float, vector))
        try:
            point = self._evaluate(key)
        except Diagnostic as exc:
            # TRF contracts the step on a non-finite trial residual. A starting
            # point or a Jacobian column needs a separate recovery path.
            ivp = (self.reject_invalid_trial and exc.code in ("E051","E056")
                   and exc.detail in ("", "initial_solution", "ode_state", "ode_value", "implicit_rate"))
            if self.differencing or self.accepted is None or not (ivp or isinstance(exc, InvalidTrial)):
                raise
            return (math.inf,) * len(self.accepted[1].weighted)
        if not self.differencing:
            self._retain(key, point)
            if point.feasible and point.is_root and (self.root is None or point.objective < self.root.objective):
                self.root = point
        return point.weighted

    def _remember(self, key, margins):
        if margins:
            self.margins[key] = margins
            self.margins.move_to_end(key)
            if len(self.margins) > self.limit:
                self.margins.popitem(last=False)

    def objective(self, vector):
        key = tuple(map(float, vector))
        if self.latest is not None and self.latest[0] == key:
            self.hits += 1
            return self.latest[1]
        point = self._evaluate(key)
        self._remember(key, point.margins)
        if not self.differencing:
            self._retain(key, point)
        return point

    def constraint(self, vector, indices):
        key = tuple(map(float, vector))
        if key in self.margins:
            self.hits += 1
            margins = self.margins[key]
        else:
            try:
                point = self._evaluate(key)
            except InvalidTrial:
                if self.accepted is None:
                    raise
                # A trial with no prediction is infeasible. No constraint or
                # objective from it can be reused as a measured point.
                return [-1.] * len(indices)
            margins = point.margins
            self._remember(key, margins)
            if self.latest is None:  # SLSQP checks the constraint shape before the objective.
                self._retain(key, point)
        return [margins[i] for i in indices]

    def accept(self, vector):
        if self.latest is not None and self.latest[0] == tuple(vector):
            self.accepted = self.latest

    def result(self, vector):
        key = tuple(vector)
        for record in (self.latest, self.accepted):
            if record is not None and record[0] == key:
                return record[1]
        raise RuntimeError("SciPy returned an unobserved iterate")


def _local_seeds(x0, limits):
    """Small deterministic set for local methods that cannot start at an invalid value."""
    yield x0
    import numpy as np

    def probes():
        for f in (.5, .25, .75, .125, .875, .015625, .984375, 0., 1.):
            yield [f] * len(x0)
        if len(x0) > 1:
            # A diagonal search cannot reach e.g. x > 0 and y < 0 when
            # both coordinates have identical, symmetric bounds.
            rng = np.random.default_rng(0)
            for _ in range(12):
                yield rng.random(len(x0)).tolist()

    seen = {tuple(x0)}
    for fractions in probes():
        row = []
        for fraction, value, (low, high) in zip(fractions, x0, limits, strict=True):
            if math.isfinite(low) and math.isfinite(high):
                x = (1.-fraction)*low + fraction*high
            else:
                center = min(high, max(low, 0.))
                scale = max(1., abs(value-center) if math.isfinite(value-center) else 1.)
                x = center + (fraction-.5)*4*scale
            row.append(min(high, max(low, x)) if math.isfinite(x) else value)
        if tuple(row) not in seen:
            seen.add(tuple(row))
            yield row


def _continuous(model, method, initial, evaluate, max_fe):
    x0 = [initial[i] for i in method.free]
    limits = [bounds(model.expanded_parameters[i]) for i in method.free]
    for seed in _local_seeds(x0, limits):
        samples = _Samples(method, initial, evaluate, len(model.constraints)+len(model.parameter_constraints),
                           limits, -1 if model.task == "maximize" else 1)
        try:
            return _continuous_from(model, method, samples, seed, limits, max_fe)
        except InvalidTrial as exc:
            if samples.accepted is not None:
                raise
            # Every real attempt has already been charged by the host. The
            # retry changes only the start of this same local algorithm.
            failure = exc
    raise failure


def _continuous_from(model, method, samples, x0, limits, max_fe):
    from scipy.optimize import least_squares, minimize

    combined_constraints = model.constraints + model.parameter_constraints

    if method.algorithm == SLSQP:
        constraints = []
        for kind, ops in (("eq", ("=",)), ("ineq", ("<=", ">="))):
            indices = tuple(i for i, rel in enumerate(combined_constraints) if rel.op in ops)
            if indices:
                constraints.append(dict(type=kind, fun=samples.constraint, args=(indices,)))

        def objective(x):
            try:
                return _cost(model, samples.objective(x))
            except InvalidTrial:
                if samples.differencing or samples.accepted is None:
                    raise
                return math.inf

        result = minimize(objective, x0, method="SLSQP",
                          bounds=limits, constraints=constraints, callback=samples.accept,
                          options={"ftol": 1e-15 if model.task == "fit" else 1e-12,
                                   "maxiter": max_fe, "workers": samples.serial})
    else:
        lower, upper = zip(*limits)
        samples.reject_invalid_trial = (model.task == "fit" and model.dynamics is not None
                                        and not model.dynamics.boundary)
        scaled = method.algorithm == TRF_SCALED
        # Relative central differences avoid the unit-sized floor on tiny nonzero
        # coordinates. SciPy handles zero and adjusts the stencil at finite bounds.
        # Each side still goes through the ordinary, budgeted residual callback.
        tolerance = 1e-12 if scaled else 1e-10
        try:
            result = least_squares(samples.residual, x0, bounds=(lower, upper),
                                   method="trf", jac="3-point" if scaled else "2-point", loss="linear",
                                   x_scale="jac" if scaled else 1, diff_step=2.**(-17) if scaled else None,
                                   ftol=tolerance, xtol=tolerance, gtol=tolerance, max_nfev=max_fe,
                                   workers=samples.serial, callback=samples.accept)
        except RunStopped as stop:
            stop.roots = () if samples.root is None else (samples.root,)
            raise
    # The final residual evaluation often precedes a Jacobian or a rejected step.
    # Looking up result.x must never dispatch another evaluation.
    point = samples.result(result.x)
    converged = bool(result.success and point.feasible)
    reason = "converged" if converged else ("not_converged" if point.feasible else "no_feasible")
    return Outcome(point, converged, reason, nfev=int(result.nfev), njev=int(result.njev),
                   scipy_status=int(result.status), cache_hits=samples.hits)


def _same_root(a, b):
    return all(abs(x-y) <= 1e-12 + 1e-10 * max(abs(x), abs(y))
               for x, y in zip(a.parameters, b.parameters, strict=True))


def _equations(model, method, evaluate, max_fe):
    attempts, accepted = [], []
    first_failure = None
    try:
        for start in method.starts:
            try:
                result = _continuous(model, method, start, evaluate, max_fe)
            except InvalidTrial as issue:
                if first_failure is None:
                    first_failure = InvalidTrial(issue.code, issue.span, issue.detail, related=issue.related)
                continue
            attempts.append(result)
            if result.point.feasible and result.point.is_root:
                accepted.append(result.point)
    except RunStopped as stop:
        stop.roots = _distinct((*accepted, *stop.roots))
        raise
    if not attempts and first_failure:
        raise first_failure
    roots = _distinct(accepted)
    if roots:
        best = next(r for r in attempts if r.point is roots[0])
    else:
        best = min(attempts, key=lambda r: (not r.point.feasible, r.point.objective))
    return Outcome(best.point, bool(roots), "converged" if roots else "no_root", roots,
                   nfev=sum(r.nfev for r in attempts), njev=sum(r.njev for r in attempts),
                   scipy_status=best.scipy_status)


def _distinct(points):
    distinct = []
    for point in sorted(points, key=lambda p: p.objective):
        if not any(_same_root(point, other) for other in distinct):
            distinct.append(point)
    return tuple(sorted(distinct, key=lambda p: p.parameters))


class _ResidualTarget(Exception):
    """A measured solution satisfies both SSE and pointwise tolerances."""


class _MapFault(Exception):
    """Protect user exceptions from SciPy's map-call signature error translation."""


def _matches_observations(point):
    return (point.objective <= 1e-12 and bool(point.observed)
            and all(abs(a-b) <= 1e-12 + 1e-10 * max(abs(a), abs(b))
                    for a, b in zip(point.predictions, point.observed, strict=True)))


def _discrete(model, method, evaluate, max_fe, seed):
    import numpy as np
    from scipy.optimize import brute, differential_evolution

    # SciPy enumerates exact integer indices. A nonuniform candidate list is
    # addressed by position, never approximated by interpolating its endpoints.
    axes = []
    for i, _ in method.grid:
        param = model.expanded_parameters[i]
        if param.kind == "choice":
            choices = param.choices
        else:
            lo, hi = bounds(param)
            choices = range(int(lo), int(hi) + 1)
        first = (choices.index(method.initial[i]) if param.kind == "choice"
                 else int(method.initial[i]) - choices.start)
        axes.append((i, choices, first))

    profiled = method.algorithm in (PROFILE, MIXED)
    stochastic = method.algorithm == MIXED
    total = feasible_count = nfev = njev = 0
    all_converged = True
    roots = []
    best_score = math.inf
    best = None
    best_index = None

    def score(indices):
        nonlocal total, feasible_count, best_score, best, best_index, nfev, njev, all_converged
        index = tuple(map(int, np.atleast_1d(indices)))
        values = list(method.initial)
        for (i, choices, first), pos in zip(axes, index, strict=True):
            # Visit the advertised starting value first, then preserve source order.
            slot = pos
            if not stochastic and pos <= first:
                slot = first if pos == 0 else pos - 1
            values[i] = float(choices[slot])
        total += 1
        try:
            if profiled:
                candidate = _continuous(model, method, tuple(values), evaluate, max_fe)
                nfev += candidate.nfev
                njev += candidate.njev
                all_converged &= candidate.converged
            else:
                candidate = Outcome(evaluate(tuple(values)), True, "evaluated")
        except InvalidTrial:
            return math.inf
        point = candidate.point
        if not point.feasible:
            return math.inf
        feasible_count += 1
        if model.task == "solve" and point.is_root:
            width = len(values) + 4*len(model.equations) + 2*len(model.constraints) + 1
            if (len(roots) + 1) * width > 500_000:
                raise Diagnostic("E053", detail="root_storage")
            roots.append(point)
        if stochastic and candidate.converged and _matches_observations(point):
            raise _ResidualTarget(candidate)
        cost = _cost(model, point)
        # Keep only the first minimum and its actual evaluation, as brute does.
        if cost < best_score:
            best_score, best, best_index = cost, candidate, index
        return cost

    if stochastic:
        # Search only the actual finite discrete coordinates. The inner TRF keeps
        # every declared real bound, including genuinely unbounded coordinates.
        def profile(indices):
            try:
                return score(indices)
            except (TypeError, ValueError) as exc:
                raise _MapFault(exc) from exc

        try:
            outer = differential_evolution(
                profile, [(0, size-1) for _, size in method.grid], x0=[axis[2] for axis in axes],
                integrality=True, popsize=POPULATION, maxiter=max_fe, tol=1e-10,
                rng=np.random.Generator(np.random.PCG64(seed)), polish=False, workers=1,
            )
        except _MapFault as fault:
            raise fault.args[0] from None
        except _ResidualTarget as reached:
            winner = reached.args[0]
            return Outcome(winner.point, True, "residual_target", nfev=nfev, njev=njev,
                           scipy_status=winner.scipy_status)
        if best is None:
            return Outcome(None, False, "no_feasible", nfev=nfev, njev=njev)
        if best_score != outer.fun:
            raise RuntimeError("mixed selection mismatch")
        success = bool(outer.success and best.converged)
        return Outcome(best.point, success, "converged" if success else "not_converged",
                       nfev=nfev, njev=njev, scipy_status=best.scipy_status)

    ranges = tuple(slice(0, size) for _, size in method.grid)
    try:
        selected = brute(score, ranges, finish=None, workers=1)
    except RunStopped as stop:
        stop.roots = tuple(roots)
        raise
    if total != method.candidates:
        raise RuntimeError("incomplete discrete search")
    if best is None:
        return Outcome(None, False, "no_feasible", proven=not profiled, feasible_count=0)
    if tuple(map(int, np.atleast_1d(selected))) != best_index:
        raise RuntimeError("discrete selection mismatch")
    if profiled:
        return Outcome(best.point, all_converged, "converged" if all_converged else "not_converged",
                       nfev=nfev, njev=njev, scipy_status=best.scipy_status)
    found = model.task != "solve" or bool(roots)
    return Outcome(roots[0] if roots else best.point, found, "exhaustive" if found else "no_root",
                   tuple(roots), proven=True, feasible_count=feasible_count)


def _solve_advanced(model, method, evaluate, *, max_fe, seed):
    """Map mixed domains to search coordinates. Rank feasible points before violations."""
    key = next((key for key, value in ADVANCED.items() if value == method.algorithm), None)
    if key is None:
        raise Diagnostic("E050", detail="unknown_algorithm")
    from .adaptive_domain import _adjusted_bounds
    free = tuple(sorted((*method.free, *(i for i, _ in method.grid))))
    params = model.expanded_parameters
    axes = [params[i] for i in free]
    limits = [(0, len(p.choices)-1) if p.kind == "choice" else _adjusted_bounds(p) for p in axes]
    lower = [lo for lo, _ in limits]
    upper = [hi for _, hi in limits]
    open_domain = None in lower or None in upper
    hints = [p.search for p in axes] if open_domain else None
    initial = [p.choices.index(method.initial[i]) if p.kind == "choice" else method.initial[i]
               for i, p in zip(free, axes)]
    direction = -1 if model.task == "maximize" else 1
    constrained = bool(model.constraints or model.parameter_constraints)
    best, fault, invalid = None, None, None
    nearest = None
    has_equalities = any(r.op == "=" for r in model.constraints + model.parameter_constraints)
    continuous = tuple(i for i in method.free if params[i].kind == "real" and params[i].decimals is None)
    # Leave room for a measured root/constraint correction. Never allocate
    # a dense local Jacobian for a large population problem.
    polish = (model.task == "solve" or has_equalities) and 0 < len(continuous) <= 128 and max_fe >= 128
    reserve = min(max_fe // 5, 80 * (1 + len(continuous))) if polish else 0
    target = model.strategy.target
    settings = dict(patience=model.strategy.patience or 100, min_delta=model.strategy.min_delta or 0.,
                    target=None if target is None else direction * target)

    def score(vector):
        nonlocal best, fault, invalid, nearest
        if fault is not None:
            raise fault
        full = list(method.initial)
        for index, p, value in zip(free, axes, vector, strict=True):
            if p.kind == "choice":
                value = p.choices[round(float(value))]
            elif p.kind != "real":
                value = round(float(value))
            full[index] = float(value)
        try:
            item = evaluate(tuple(full))
        except Diagnostic as exc:
            if isinstance(exc, InvalidTrial) or (exc.code == "E026" and exc.detail == "integer_precision"):
                if invalid is None:
                    invalid = Diagnostic(exc.code, exc.span, exc.detail, related=exc.related)
                return math.inf
            fault = exc
            raise
        except BaseException as exc:
            fault = exc
            raise
        if not item.feasible:
            if nearest is None or sum(item.violations) < sum(nearest.violations):
                nearest = item
            # The host has already skipped unsafe parameter-domain evaluations.
            # Keep a gradient towards feasibility, including equality constraints.
            return sum(item.violations) if constrained else math.inf
        value = direction * item.objective
        if best is None or value < direction * best.objective:
            best = item
        if constrained:
            # Strictly below zero, preserving objective order for both directions.
            return -1. / (1. + value) if value >= 0 else value - 1.
        return value

    score.satisfied = lambda: best is not None and (model.task == "feasible" or
                                                    (model.task == "solve" and best.is_root))
    score.best_value = lambda: math.inf if best is None else direction * best.objective
    if not free:
        score(())
        if invalid:
            raise invalid
        ok = best is not None and (model.task != "solve" or best.is_root)
        return Outcome(best, ok, "converged" if ok else "no_root" if best else "no_feasible",
                       roots=(best,) if ok and model.task == "solve" else (), nfev=1,
                       backend=dict(settings, iterations=0, nfev=1, stop_reason="fixed_bounds"))

    if hasattr(evaluate, "population"):
        def grouped(vectors):
            nonlocal best
            import numpy as np
            full = np.tile(np.asarray(method.initial, dtype=float), (len(vectors), 1))
            full[:, list(free)] = vectors
            costs = []
            for item in evaluate.population(full):
                if item is None or not item.feasible:
                    costs.append(math.inf)
                    continue
                if best is None or direction * item.objective < direction * best.objective:
                    best = item
                costs.append(direction * item.objective)
            return costs
        score.population = grouped

    try:
        population = None if key == "cma_es_ipop" else 16
        if open_domain and key == "l_srtde":
            # On an open chart, preserve the algorithm's usual population
            # per free dimension. Leave room for evolution on small budgets.
            population = max(16, min(20 * len(free), max_fe // 20, 128))
        result = minimize_named(
            ALGORITHM_NAMES[key], score, (lower, upper), max_fev=max_fe-reserve, seed=seed,
            population=population, initial=initial, search=hints, settings=settings,
        )
    except BaseException:
        if fault is not None:
            raise fault
        raise
    if fault is not None:
        raise fault
    if best is None and nearest is None and invalid is not None:
        raise invalid
    backend = dict(result.extra)
    backend.update(algorithm=DISPLAY_NAMES[key], iterations=result.nit, nfev=result.nfev,
                   population_fe=result.nfev)
    if reserve and (best or nearest) and not score.satisfied() and not backend.get("target_met"):
        start = (best or nearest).parameters
        local = Method(SLSQP if constrained else TRF_SCALED, start, continuous)
        calls = 0

        def measured(point):
            nonlocal best, calls
            calls += 1
            item = evaluate(point)
            if item.feasible and (best is None or _cost(model, item) < _cost(model, best)):
                best = item
            return item

        try:
            correction = _continuous(model, local, start, measured, max_fe-result.nfev)
        except InvalidTrial:
            correction = None
        backend.update(polish=local.algorithm, polish_fe=calls, nfev=result.nfev+calls)
        if score.satisfied() or (correction is not None and correction.converged
                                 and model.task != "solve"):
            backend.update(budget_exhausted=False, stop_reason="polished")
        log.info("population correction method=%s local=%s fe=%d success=%s",
                 key, local.algorithm, calls, backend.get("stop_reason") == "polished")
    if target is not None:
        backend.update(target=target, target_met=score.best_value() <= settings["target"])
    if backend["nfev"] >= max_fe:
        stop = RunStopped("limit")
        stop.backend = backend
        raise stop
    if backend.get("budget_exhausted"):
        backend.update(budget_exhausted=False, stop_reason="population_limit")
    if best is None or not best.feasible:
        return Outcome(None, False, "no_feasible", nfev=backend["nfev"], backend=backend)
    if model.task == "solve" and not best.is_root:
        return Outcome(None, False, "no_root", nfev=backend["nfev"], backend=backend)
    converged = result.converged or backend.get("stop_reason") == "polished" or model.task in ("solve", "feasible")
    return Outcome(best, converged, "converged" if converged else result.reason,
                   roots=(best,) if model.task == "solve" else (), nfev=backend["nfev"], backend=backend)


def solve(model: Model, method: Method, evaluate, *, max_fe: int, seed: int) -> Outcome:
    """Host callbacks enforce the hard FE ceiling, including numerical differences."""
    started = perf_counter()
    algorithm = method.algorithm
    log.info("solver start algorithm=%s dimensions=%d budget=%d", algorithm, len(method.initial), max_fe)
    try:
        if algorithm == "direct":
            result = _direct(model, method, evaluate)
        elif algorithm == MPDE:
            from .adaptive_domain import solve_mpde
            result = solve_mpde(model, method, evaluate, max_fe=max_fe, seed=seed)
        elif algorithm == "scipy.multistart":
            from .scout import solve_scout
            result = solve_scout(model, method, evaluate, max_fe=max_fe, seed=seed)
        elif algorithm in ("scipy.milp", "scipy.lattice"):
            from .discrete_search import solve_discrete
            result = solve_discrete(model, method, evaluate, max_fe=max_fe, seed=seed)
        elif algorithm == MIXED_DE:
            from .mixed_extrema import solve_mixed_extrema
            result = solve_mixed_extrema(model, method, evaluate, max_fe=max_fe, seed=seed)
        elif algorithm == OSCILLATORY:
            from .oscillatory import solve_oscillatory
            result = solve_oscillatory(model, method.oscillation, evaluate, initial=method.initial,
                                       max_fe=max_fe, seed=seed)
        elif algorithm in GLOBAL.values() or algorithm in LOCAL.values():
            result = solve_extremum(model, method, evaluate, max_fe=max_fe, seed=seed)
        elif algorithm in ADVANCED.values():
            result = _solve_advanced(model, method, evaluate, max_fe=max_fe, seed=seed)
        elif algorithm in (TRF, TRF_SCALED, SLSQP):
            result = _continuous(model, method, method.initial, evaluate, max_fe)
        elif algorithm in (ROOTS, ROOT_ONCE):
            result = _equations(model, method, evaluate, max_fe)
        elif algorithm in (BRUTE, PROFILE, MIXED):
            result = _discrete(model, method, evaluate, max_fe, seed)
        else:
            raise Diagnostic("E050", detail="unknown_algorithm")
    except RunStopped as exc:
        log.info("solver stopped algorithm=%s code=%s elapsed=%.6fs", algorithm, exc.code, perf_counter()-started)
        raise
    except Diagnostic as exc:
        log.warning("solver rejected algorithm=%s code=%s elapsed=%.6fs", algorithm, exc.code, perf_counter()-started)
        raise
    except Exception:
        log.exception("solver failed algorithm=%s elapsed=%.6fs", algorithm, perf_counter()-started)
        raise
    log.info("solver end algorithm=%s reason=%s scipy_status=%s nfev=%s elapsed=%.6fs",
             algorithm, result.reason, result.scipy_status, result.nfev, perf_counter()-started)
    return result
