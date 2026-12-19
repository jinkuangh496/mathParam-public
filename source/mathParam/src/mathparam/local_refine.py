"""Polish a measured incumbent under the original objective, constraints and grid.

Continuous solvers reuse the application's SciPy adapters. The mesh search
uses exploratory and pattern moves (Hooke & Jeeves, 1961, doi:10.1145/321062.321069)
with a discrete neighbourhood and a feasibility-first comparison.
"""
from dataclasses import replace
from itertools import combinations, product
from math import isfinite, ulp

from . import generation_history, solvers
from .logging_api import get_logger
from .model import InvalidTrial
from .solvers.planning import SLSQP, TRF, TRF_SCALED

log = get_logger(__name__)
PATTERN = "mathparam.local_pattern"


def select(model, method, evaluator=None):
    active = model.expanded_parameters
    # A population solver can admit a fit far larger than a dense Jacobian.
    width = len(method.free)
    height = max(len(evaluator.observed) if evaluator else 0, len(model.equations),
                 len(model.constraints) + len(model.parameter_constraints), 1)
    if width > 1024 or width * height > 4_000_000:
        return PATTERN
    if method.grid or any(active[i].kind != "real" or active[i].decimals is not None
                          for i in method.free):
        return PATTERN
    if (model.task in ("minimize", "maximize") or model.constraints
            or model.parameter_constraints or model.loss in ("python", "mae")):
        return SLSQP
    return TRF_SCALED if method.algorithm == TRF_SCALED else TRF


def _step(p, value):
    if p.kind != "real":
        return 1.
    if p.decimals is not None:
        return max(10.**(-p.decimals), ulp(value))
    scale = abs(value) or 1.
    if p.lower is not None and p.upper is not None:
        scale = min(scale, p.upper-p.lower) if value else p.upper-p.lower
    return max(scale / 16, ulp(value))


def _offset(p, value, step, sign):
    if p.kind == "choice":
        at = p.choices.index(value) + sign
        return p.choices[at] if 0 <= at < len(p.choices) else value
    moved = value + sign * step
    if p.kind == "binary":
        return max(0., min(1., moved))
    if p.lower is not None:
        moved = max(moved, p.lower)
    if p.upper is not None:
        moved = min(moved, p.upper)
    return moved if isfinite(moved) else value


def reached(model, point):
    if point is None or not point.feasible:
        return False
    target = model.strategy.target
    if model.task == "solve":
        return point.is_root
    if model.task == "fit":
        return point.objective <= (target or 0.)
    if target is None:
        return False
    return point.objective >= target if model.task == "maximize" else point.objective <= target


def _rank(point, maximize):
    if point is None:
        return (2, 0.)
    return (0, -point.objective if maximize else point.objective) if point.feasible else (1, sum(point.violations))


def _grid_directions(jac, rhs):
    """Rank a small beam of joint integer steps on the local residual model.

    Put the most sensitive columns last for back substitution. A rounded
    component may force several compensating moves along less sensitive axes.
    The beam is bounded regardless of the number of possible combinations.
    """
    import numpy as np

    width = jac.shape[1]
    if not 2 <= width <= 16 or jac.shape[0] < width:
        return
    order = np.argsort(np.linalg.norm(jac, axis=0), kind="stable")
    try:
        q, triangular = np.linalg.qr(jac[:, order], mode="reduced")
    except np.linalg.LinAlgError:
        return
    target = q.T @ rhs
    ticks = np.arange(-10, 11)
    beam = np.zeros((1, width))
    score = np.zeros(1)
    for i in reversed(range(width)):
        residual = target[i] - beam @ triangular[i]
        costs = score[:, None] + (residual[:, None] - triangular[i, i] * ticks)**2
        selected = np.argsort(costs, axis=None, kind="stable")[:32]
        parents, which = np.unravel_index(selected, costs.shape)
        beam = beam[parents]
        beam[:, i] = ticks[which]
        score = costs.flat[selected]
    inverse = np.argsort(order)
    for step in beam[:12]:
        yield step[inverse]


def _coupled(center, changes, steps, attempt, joint=False):
    """Propose correlated grid moves from the local residual linearization.

    Discrete rounding can strand several strongly correlated parameters. Fit a
    direction in tick units from the measured neighbours, then score projected
    proposals with the original objective, including any custom loss.
    """
    import numpy as np

    if len(changes) < 2:
        return
    with np.errstate(all="ignore"):
        residual = np.asarray(center.residuals)
        matrix = np.stack(list(changes.values()), axis=1)
        if center.weighted:
            scale = np.sqrt(center.weights)
        else:
            magnitude = np.abs(center.observed)
            nz = magnitude[magnitude > 0]
            if not len(nz):
                return
            scale = 1. / np.maximum(magnitude, np.median(nz)*1.e-6)
        jac = matrix * scale[:, None]
        rhs = -residual * scale
        if not (np.isfinite(jac).all() and np.isfinite(rhs).all()):
            return
        try:
            move = np.linalg.lstsq(jac, rhs, rcond=1.e-6)[0]
        except np.linalg.LinAlgError:
            return
        if not np.isfinite(move).all():
            return
        move = move * min(1., 8./max(1., float(np.max(np.abs(move)))))
        proposals = [np.rint(factor*move) for factor in (1., .75, .5, .25)]
        if joint:
            proposals.extend(_grid_directions(jac, rhs))
        for ticks in proposals:
            trial = list(center.parameters)
            for i, delta in zip(changes, ticks, strict=True):
                trial[i] += steps[i] * delta
            if all(map(isfinite, trial)):
                attempt(trial)


def _pattern(model, method, evaluate, quantize, joint):
    """Poll a shrinking continuous mesh and legal single-tick moves on grids."""
    params = model.expanded_parameters
    axes = method.free + tuple(i for i, _ in method.grid)
    continuous = [i for i in axes if params[i].kind == "real" and params[i].decimals is None]
    grid = [i for i in axes if i not in continuous]
    steps = {i: _step(params[i], method.initial[i]) for i in axes}
    floors = {i: steps[i]*1e-8 for i in continuous}
    best = None
    maximize = model.task == "maximize"
    gradients = {}
    seen = set()
    capacity = max(2*len(axes)+1, min(8192, 500_000//len(params)))
    calls = hits = 0

    def attempt(vector):
        nonlocal calls, hits, best
        key = tuple(quantize(vector))
        if key in seen:
            hits += 1
            return
        if len(seen) >= capacity:
            seen.clear()
        seen.add(key)
        calls += 1
        try:
            point = evaluate(vector)
        except InvalidTrial:
            return
        if _rank(point, maximize) < _rank(best, maximize):
            best = point
        return point

    def poll(origin, indices):
        for signs in product((-1, 1), repeat=len(indices)):
            trial = list(origin)
            for i, sign in zip(indices, signs):
                trial[i] = _offset(params[i], origin[i], steps[i], sign)
            point = attempt(trial)
            if point is not None and point.feasible and len(indices) == 1 and changes is not None:
                i = indices[0]
                if i in grid and params[i].kind == "real":
                    distance = (point.parameters[i]-center[i])/steps[i]
                    if distance:
                        import numpy as np
                        delta = (np.asarray(point.residuals) - before.residuals)/distance
                        changes[i] = (changes[i]+delta)*.5 if i in changes else delta

    attempt(method.initial)
    while True:
        if reached(model, best):
            break
        before = best
        center = best.parameters if best is not None else method.initial
        changes = ({} if before is not None and before.feasible and before.residuals and 2 <= len(grid) <= 32
                   and len(grid)*len(before.residuals) <= 250_000 else None)
        for i in axes:
            poll(center, (i,))
        if changes:
            if joint:
                # A previously visited neighbour is not evaluated twice. Retain
                # only the last measured slope per axis to fill those gaps.
                gradients.update(changes)
                changes = gradients
            _coupled(before, changes, steps, attempt, joint)
        if best is before:
            # Coupled grid variables may have no feasible single-coordinate move.
            # Limit pair polling to linear work for high-dimensional fits.
            pairs = combinations(grid, 2) if len(grid) <= 12 else zip(grid, grid[1:])
            for pair in pairs:
                poll(center, pair)
        if best is not before:
            # Extrapolate along the successful direction, without relaxing a grid.
            direction = [v - u for v, u in zip(best.parameters, center)]
            if all(params[i].kind != "choice" or not direction[i] for i in grid):
                trial = [v + d for v, d in zip(best.parameters, direction)]
                if all(map(isfinite, trial)):
                    attempt(trial)
            continue
        if not any(steps[i] > floors[i] for i in continuous):
            break
        for i in continuous:
            steps[i] *= .25
    ok = best is not None and best.feasible
    return solvers.Outcome(best, ok, "converged" if ok else "no_feasible", nfev=calls, cache_hits=hits)


def _recorded(evaluate, offset, algorithm, start=0, maximize=False):
    """Record improvements with the full objective only. Count from the shared FE ledger."""
    best, index, calls = None, start, 0

    def measured(vector):
        nonlocal best, index, calls
        calls += 1
        point = evaluate(vector)
        if point.feasible and (best is None or (point.objective > best if maximize else point.objective < best)):
            generation_history.record_generation(
                generation=index, fe=offset + calls, objective=point.objective,
                parameters=point.parameters, stage="local:" + algorithm, improved=index > 0)
            index += 1
            best = point.objective
        return point
    return measured


def solve(prepared, evaluate, limit):
    """Start with an independent full-data evaluation, keeping the host ledger."""
    method, model = prepared.method, prepared.model
    log.info("local fit start algorithm=%s max_fe=%d", method.algorithm, limit)
    maximize = model.task == "maximize"
    if generation_history.capturing() and not prepared.plan.get("_keep_generation"):
        evaluate = _recorded(evaluate, prepared.plan["_sample_fe"], method.algorithm,
                             prepared.plan.get("_generation_offset", 0), maximize)
    if method.algorithm == PATTERN:
        return _pattern(model, method, evaluate, prepared.evaluator.quantize, prepared.plan["_joint_grid"])

    # TRF can shift a starting point slightly inside a bound. Preserve the exact
    # transferred point as a candidate, and reuse its evaluation on the first call.
    try:
        anchor = evaluate(method.initial)
    except InvalidTrial:
        anchor = None
    if reached(model, anchor):
        return solvers.Outcome(anchor, True, "converged", nfev=1)
    hit = False

    def measured(vector):
        nonlocal hit
        if not hit and anchor is not None and tuple(vector) == method.initial:
            hit = True
            return anchor
        return evaluate(vector)

    outcome = solvers.solve(model, method, measured, max_fe=limit, seed=prepared.plan["seed"])
    if anchor is not None and anchor.feasible and _rank(anchor, maximize) < _rank(outcome.point, maximize):
        outcome = replace(outcome, point=anchor)
    return replace(outcome, cache_hits=outcome.cache_hits + int(hit))
