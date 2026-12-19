"""Multi-start continuous solves using metered SciPy callbacks and reproducible exploration.

This is a mathParam-composed strategy, not a port of one named multistart
algorithm. Components are SciPy ``brentq`` [Brent 1971,
doi:10.1093/comjnl/14.4.422], Sobol exploration [Joe & Kuo 2008,
doi:10.1137/070709359], differential evolution [Storn & Price 1997,
doi:10.1023/A:1008202821328], and local TRF/SLSQP refinement. See
``resources/ALGORITHM-SOURCES.md``.
"""
from collections import OrderedDict
from dataclasses import replace
import math
from time import perf_counter

from ..model import Diagnostic, RunStopped
from ..logging_api import get_logger
from .planning import SLSQP, bounds

SCOUT = "scipy.multistart"
log = get_logger(__name__)


def validate_scout(model, method):
    if (model.task not in ("fit", "solve", "minimize", "maximize") or not method.free or method.grid
            or model.dynamics or any(p.kind != "real" for p in model.parameters)
            or any(c.op in (">","<") for c in model.constraints)):
        raise Diagnostic("E050", detail="continuous_only")
    if len(method.free) > 64:
        raise Diagnostic("E053", detail="population")


class _LocalLimit(Exception):
    pass


def _triangular_axes(model, free):
    """Eliminate one univariate equation at a time after following named definitions."""
    if model.task != "solve" or model.constraints or len(model.equations) != len(free):
        return ()
    from ..language._expression import identifiers
    deps = {model.expanded_parameters[i].name: {i} for i in free}

    def variables(expr):
        return {col for item in identifiers(expr) for col in deps.get(item.value, ())}

    for name, expr in model.definitions:
        deps[name] = variables(expr)
    remaining = {row: variables(rel.left) | variables(rel.right)
                 for row, rel in enumerate(model.equations)}
    axes = []
    while remaining:
        pair = next(((row, next(iter(used))) for row, used in remaining.items() if len(used) == 1), None)
        if pair is None:
            return ()
        row, index = pair
        axes.append(pair)
        del remaining[row]
        for used in remaining.values():
            used.discard(index)
    return tuple(axes)


def _bracket(model, initial, axes, measured):
    """Use sequential Brent solves, with a full residual check at the final point."""
    from scipy.optimize import brentq

    current = list(initial)
    for row, index in axes:
        lo, hi = bounds(model.expanded_parameters[index])
        center = current[index]

        def residual(x):
            current[index] = float(x)
            return measured(tuple(current)).residuals[row]

        at_start = residual(center)
        if at_start == 0:
            continue
        ends = [center, center]
        values = [at_start, at_start]
        radius = max(1., abs(center)) * .25
        root = None
        for _ in range(32):
            for side in (1, 0):
                x = min(hi, center + radius) if side else max(lo, center - radius)
                if x == ends[side] or not math.isfinite(x):
                    continue
                # An open function domain can end at a closed variable bound
                # (e.g. a logarithm at zero). Never use an invalid endpoint.
                for _attempt in range(6):
                    try:
                        value = residual(x)
                        break
                    except Diagnostic as issue:
                        if issue.code not in ("E051", "E056"):
                            raise
                        x = ends[side] * .5 + x * .5
                else:
                    continue
                if value == 0:
                    root = x
                elif (value < 0) != (values[side] < 0):
                    a, b = sorted((ends[side], x))
                    root, report = brentq(residual, a, b, xtol=1e-14, rtol=1e-15,
                                           full_output=True, disp=False)
                    if not report.converged:
                        return None
                if root is not None:
                    break
                ends[side], values[side] = x, value
            if root is not None or ends == [lo, hi]:
                break
            radius *= 2
        if root is None:
            return None
        current[index] = root
    return measured(tuple(current))


def solve_scout(model, method, evaluate, *, max_fe, seed):
    import numpy as np
    from scipy import optimize
    from .scipy_adapter import Outcome, _continuous, _cost

    validate_scout(model,method)
    begin = perf_counter()
    free = list(method.free)
    first = np.asarray([method.initial[i] for i in free])
    boxes = [bounds(model.expanded_parameters[i]) for i in free]
    lower, upper = np.asarray(boxes).T
    # Finite windows are only for generating starts. Local refinement always
    # uses the mathematical domain, including truly open ends.
    windows = []
    for i,x,(lo,hi) in zip(free,first,boxes,strict=True):
        supplied = model.expanded_parameters[i].search
        size = 4*max(1.,abs(float(x)))
        a,b = supplied or (lo if math.isfinite(lo) else x-size, hi if math.isfinite(hi) else x+size)
        if not math.isfinite(b-a) or not math.isfinite(b+a) or a>b:
            raise Diagnostic("E026", detail="start_window")
        windows.append((float(a),float(b)))
    rng = np.random.Generator(np.random.PCG64(seed))
    calls = invalid = 0
    stop = max_fe
    candidate = verified = None
    best_cost = math.inf
    best_valid = math.inf
    top = []
    faults = []
    n = len(first)
    least = model.task in ("solve","fit") and not model.constraints
    local_steps = 0

    def full(x):
        values = list(method.initial)
        for i,v in zip(free,x,strict=True):
            values[i] = float(v)
        return tuple(values)

    def measured(values):
        nonlocal calls,invalid,candidate,best_cost
        if calls>=max_fe:
            raise RunStopped("limit")
        if calls>=stop:
            raise _LocalLimit()
        calls += 1
        try:
            point = evaluate(values)
        except Diagnostic as issue:
            if issue.code not in ("E051","E056"):
                raise
            invalid += 1
            if not faults:
                faults.append(issue)
            raise
        if point.feasible and _cost(model,point)<best_cost:
            candidate,best_cost = point,_cost(model,point)
        return point

    def retain(point):
        key = (not point.feasible, 0. if point.feasible else sum(point.violations), _cost(model,point))
        if len(top)<32 or key<top[-1][0]:
            top.append((key,point.parameters))
            top.sort(key=lambda item:item[0])
            del top[32:]

    def score(x):
        try:
            point = measured(full(x))
        except Diagnostic as issue:
            if issue.code not in ("E051","E056"):
                raise
            return math.inf
        retain(point)
        return _cost(model,point) if point.feasible else math.inf

    def accept(point):
        nonlocal verified,best_valid
        if (point is not None and point.feasible and (model.task != "solve" or point.is_root)
                and _cost(model,point)<best_valid):
            verified,best_valid = point,_cost(model,point)

    def refine(start, allowance):
        nonlocal stop, local_steps
        stop = min(max_fe, calls+allowance)
        initial = [start[i] for i in free]
        local_steps += 1
        try:
            if least:
                active = OrderedDict()
                accepted = {}
                length = 0
                def remember(x):
                    key = full(x)
                    if key in active:
                        accepted.clear()
                        accepted[key] = active[key]

                def residual(x):
                    nonlocal length
                    key = full(x)
                    try:
                        point = measured(key)
                    except Diagnostic as exc:
                        if exc.code in ("E051","E056") and length:
                            # TRF contracts its trust region for a nonfinite
                            # trial. This is never a reported or cached point.
                            return np.full(length,np.inf)
                        raise
                    length = len(point.weighted)
                    active[key] = point
                    active.move_to_end(key)
                    if not accepted:
                        accepted[key] = point
                    if len(active)>n+3:
                        active.popitem(last=False)
                    return point.weighted
                with np.errstate(over="raise", invalid="raise", divide="raise"):
                    result = optimize.least_squares(residual,initial,bounds=(lower,upper),method="trf",
                                                    x_scale="jac",max_nfev=max(1,allowance),callback=remember,
                                                    ftol=1e-12,xtol=1e-12,gtol=1e-12)
                if result.success:
                    key = full(result.x)
                    point = active.get(key) or accepted.get(key)
                    if point is None:
                        raise RuntimeError("TRF returned an unobserved point")
                    accept(point)
            else:
                local = replace(method,algorithm=SLSQP,initial=tuple(start))
                outcome = _continuous(model,local,tuple(start),measured,allowance)
                if outcome.converged:
                    accept(outcome.point)
        except _LocalLimit:
            pass
        except Diagnostic as exc:
            if exc.code not in ("E051","E056"):
                raise
        except (ValueError, FloatingPointError, OverflowError, np.linalg.LinAlgError):
            if not invalid:
                raise
            log.debug("invalid local Jacobian, trying another recorded start")
        finally:
            stop = max_fe

    def satisfied():
        return verified is not None and (model.task=="solve" or
               (model.task=="fit" and verified.objective<=1e-22 and
                all(abs(v)<1e-10 for v in verified.residuals)))

    log.info("multistart begin task=%s dimension=%d limit=%d",model.task,n,max_fe)
    first_value = score(first)
    reserve = max(12, 3 * (n + 1))
    if model.task == "solve" and math.isfinite(first_value):
        accept(candidate)
        axes = _triangular_axes(model, free)
        if axes and not satisfied() and max_fe-calls > 2 * reserve:
            stop = min(max_fe - reserve, calls + max(max_fe//3, 24*n))
            try:
                accept(_bracket(model, method.initial, axes, measured))
            except _LocalLimit:
                pass
            except Diagnostic as exc:
                if exc.code not in ("E051", "E056"):
                    raise
            finally:
                stop = max_fe
    if least and not satisfied():
        refine(method.initial, min(max(2*reserve, max_fe//5), max_fe-calls))
    if not satisfied() and max_fe-calls > reserve:
        from scipy.stats import qmc

        eq = any(c.op == "=" for c in model.constraints)
        screen = getattr(evaluate, "screen", None)
        batch = screen is not None and n <= 4 and max_fe-calls >= 192
        if batch:
            # The search window only selects starts. Nested designs give a
            # useful density around the initial scale without bounding refinement.
            a, b = np.asarray(windows).T
            amount = min(32768, int((max_fe-calls)*.64))
            design = qmc.Sobol(n, scramble=True, rng=rng)
            draws = design.random_base2(int(math.log2(amount)))
            target = np.clip(first, a, b)
            xs = a + (b-a)*draws
            if n > 1:
                half = len(xs)//2
                # Preserve each Sobol sub-design as a contiguous power-of-two prefix.
                xs[half:] = target + (xs[half:]-target)*.25
                xs[half+half//2:] = target + (xs[half+half//2:]-target)*.25
            xs = np.clip(xs, a, b)
            values = np.tile(np.array(method.initial, dtype=float), (len(xs), 1))
            values[:, free] = xs
            costs = []
            for offset in range(0, len(xs), 128):
                group = values[offset:offset+128]
                calls += len(group)
                raw = screen(group)
                invalid += int(np.count_nonzero(~np.isfinite(raw)))
                costs.extend(-raw if model.task == "maximize" else raw)
            # Independent starts stay spatially distinct even if the best
            # few dozen samples all came from the same narrow basin.
            scale = np.maximum(b-a, 1e-12)
            origins = []
            for j in np.argsort(costs, kind="stable"):
                if not math.isfinite(costs[j]) or len(origins) >= 24:
                    break
                if any(np.max(np.abs((xs[j]-other)/scale)) < .002 for other in origins):
                    continue
                origins.append(xs[j])
                top.append(((False, 0., float(costs[j])), tuple(values[j].tolist())))
            top.sort(key=lambda item: item[0])
        if not batch and not eq and model.task in ("minimize", "maximize") and all(b>a for a,b in windows):
            popsize = max(6, 48//n)
            size = 1 << (n*popsize-1).bit_length()
            count = min(160, int((max_fe-calls)*.64)//size-1)
            if count >= 1:
                de = optimize.differential_evolution(score, windows, init="sobol", rng=rng,
                    popsize=popsize, maxiter=count, tol=1e-10, atol=0,
                    workers=1, polish=False)
                if de.success and candidate is not None and math.isfinite(de.fun) and de.fun == best_cost:
                    accept(candidate)
        exploration = 0 if batch else min(512, (max_fe-calls)//6)
        if exploration > 0:
            draws = qmc.Sobol(n, scramble=True, rng=rng).random_base2(int(math.log2(exploration)))
            a, b = np.asarray(windows).T
            free_scale = np.logical_or(~np.isfinite(lower), ~np.isfinite(upper))
            for i, unit in enumerate(draws):
                x = a + (b-a)*unit
                if i%3 and free_scale.any() and model.task in ("fit", "solve"):
                    # Explore unequal parameter scales as well as both signs.
                    scaled = x*np.power(10.,rng.uniform(-3.,2.,size=n))
                    x = np.where(free_scale, np.clip(scaled, lower, upper), x)
                score(x)
    choices = []
    choices.extend(v for _, v in top)
    if candidate is not None:
        choices.append(candidate.parameters)
    if not least:
        choices.append(method.initial)
    scales = np.array([max(hi-lo,1e-12) for lo,hi in windows])
    seen = []
    for start in choices:
        if satisfied() or len(seen)>=16 or (verified is not None and max_fe-calls<reserve):
            break
        xx = np.asarray([start[i] for i in free])
        if any(np.max(np.abs((xx-other)/scales)) < 1.e-4 for other in seen):
            continue
        seen.append(xx)
        # Do not let a speculative restart consume the last evaluation and
        # discard a previously converged, independently verified iterate.
        remain = max_fe-calls-int(verified is not None)
        if remain <= 0:
            break
        refine(start, min(remain, max(reserve, max_fe//4)))
    if candidate is None and faults and calls==invalid:
        raise faults[0]
    if verified is None and calls>=max_fe:
        raise RunStopped("limit")
    roots = (verified,) if model.task=="solve" and verified is not None else ()
    success = verified is not None
    log.info("multistart end starts=%d fe=%d invalid=%d success=%s elapsed=%.4f",
             local_steps,calls,invalid,success,perf_counter()-begin)
    return Outcome(verified if success else candidate,success,
                   "converged" if success else ("no_root" if model.task=="solve" else "not_converged"),
                   roots=roots,nfev=calls)
