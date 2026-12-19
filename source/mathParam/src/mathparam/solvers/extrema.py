"""Selectable, independently installed SciPy methods for continuous objectives.

The library sources are:
* differential evolution: Storn & Price 1997,
  doi:10.1023/A:1008202821328;
* dual annealing: Tsallis & Stariolo 1996,
  doi:10.1016/S0378-4371(96)00271-3, and Xiang et al. 1997,
  doi:10.1016/S0375-9601(97)00474-X;
* DIRECT: Jones, Perttunen & Stuckman 1993, doi:10.1007/BF00941892;
* Powell: Powell 1964, doi:10.1093/comjnl/7.2.155;
* Nelder-Mead with adaptive parameters: Nelder & Mead 1965,
  doi:10.1093/comjnl/7.4.308, and Gao & Han 2012,
  doi:10.1007/s10589-010-9329-3;
* L-BFGS-B: Byrd et al. 1995, doi:10.1137/0916069, and Zhu et al. 1997,
  doi:10.1145/279232.279236.

The bounded simplex setup and budgeted callbacks are project-local. Full
citations and SciPy documentation links are in ``resources/ALGORITHM-SOURCES.md``.
"""
from .planning import bounds
from ..model import Diagnostic, InvalidTrial, RunStopped

GLOBAL = {"de": "scipy.differential_evolution", "annealing": "scipy.dual_annealing",
          "direct_search": "scipy.direct"}
LOCAL = {"powell": "scipy.minimize.Powell", "nelder_mead": "scipy.minimize.Nelder-Mead",
         "lbfgsb": "scipy.minimize.L-BFGS-B"}


def _simplex(initial, limits):
    """Scale separate axes to their box. Avoid a near-zero simplex at a zero start."""
    import math
    simplex = [initial]
    for axis, (x, (lo, hi)) in enumerate(zip(initial, limits, strict=True)):
        vertex = list(initial)
        target = hi if hi-x >= x-lo else lo
        if math.isfinite(target):
            step = .8*x + .2*target
        else:
            step = x + math.copysign(.1*max(1., abs(x)), target)
        if not math.isfinite(step) or step == x:
            step = math.nextafter(x, target)
        if not math.isfinite(step):
            raise Diagnostic("E026", detail="simplex")
        vertex[axis] = min(hi, max(lo, step))
        simplex.append(vertex)
    return simplex


def solve_extremum(model, method, evaluate, *, max_fe, seed):
    import math
    import numpy as np
    from scipy import optimize
    from .scipy_adapter import Outcome, _local_seeds, _Samples

    key = method.algorithm
    initial = [method.initial[i] for i in method.free]
    limits = [bounds(model.expanded_parameters[i]) for i in method.free]
    direction = -1 if model.task == "maximize" else 1
    best, fault, count = None, None, 0
    rejected, first_invalid = 0, None
    differences = None
    if key == LOCAL["lbfgsb"]:
        differences = _Samples(method, method.initial, evaluate, 0, limits, direction)
        differences.residual_fit = False

    def score(vector):
        nonlocal best, fault, count, rejected, first_invalid
        if fault is not None:
            raise fault
        if count >= max_fe:
            fault = RunStopped("limit")
            raise fault
        full = list(method.initial)
        for i, value in zip(method.free, vector, strict=True):
            full[i] = float(value)
        count += 1
        try:
            item = evaluate(tuple(full))
        except InvalidTrial as issue:
            rejected += 1
            if first_invalid is None:
                first_invalid = InvalidTrial(issue.code, issue.span, issue.detail, related=issue.related)
            if key in LOCAL.values():
                if best is None or (differences is not None and differences.differencing):
                    # A whole simplex or gradient started in an invalid region
                    # cannot find a direction by subtracting infinite scores.
                    raise
                # These local methods use differences of costs for line
                # searches. Keep the rejection finite whenever possible.
                from sys import float_info
                current = max(1., abs(best.objective))
                cost = min(float_info.max, 1e6*current)
                return cost if cost > direction * best.objective else math.inf
            return math.inf
        except Exception as exc:
            # Some optimizers translate callback errors. Preserve the actual stop signal.
            fault = exc
            raise
        if differences is not None and not differences.differencing:
            differences.latest = (tuple(vector), item)
        if not item.feasible:
            return math.inf
        if best is None or direction*item.objective < direction*best.objective:
            best = item
        return direction * item.objective

    try:
        if key in GLOBAL.values():
            if any(not math.isfinite(b-a) for a,b in limits):
                raise Diagnostic("E026", detail="finite_bounds")
            rng = np.random.Generator(np.random.PCG64(seed))
            if key == GLOBAL["de"]:
                result = optimize.differential_evolution(
                    # Standalone runs use the shared, budgeted final local stage.
                    score, limits, x0=initial, rng=rng, workers=1,
                    polish=bool(model.strategy.stages) and model.strategy.polish is not False,
                    init="sobol", tol=1e-9, atol=1e-12, maxiter=max_fe, popsize=12)
            elif key == GLOBAL["annealing"]:
                try:
                    result = optimize.dual_annealing(score, limits, x0=initial, rng=rng,
                                                     maxiter=max(10, min(1000, max_fe//(4*len(limits)))))
                except ValueError:
                    # SciPy gives up reinitialising when it has only ever seen
                    # invalid scores. Preserve the model location in that case.
                    if rejected == count and first_invalid is not None:
                        raise first_invalid from None
                    raise
            else:
                score(initial)
                # A relative improvement floor would bias subdivision when the
                # user adds a constant to the cost or maximizes a positive value.
                result = optimize.direct(score, limits, locally_biased=False, eps=0., len_tol=1e-7,
                                         vol_tol=1e-14, maxfun=max_fe, maxiter=max_fe)
        elif key in LOCAL.values():
            params = {"maxiter": max_fe}
            jac = None
            if key == LOCAL["nelder_mead"]:
                params.update(xatol=1e-10, fatol=1e-12, adaptive=True)
            elif key == LOCAL["powell"]:
                params.update(xtol=1e-10, ftol=1e-12)
            else:
                jac = "3-point"
                params.update(ftol=1e-14, gtol=1e-9, maxfun=max_fe)
                if differences is not None:
                    params["workers"] = differences.serial
            for start in _local_seeds(initial, limits):
                if key == LOCAL["nelder_mead"]:
                    params["initial_simplex"] = _simplex(start, limits)
                try:
                    result = optimize.minimize(score, start, bounds=limits, jac=jac,
                                               method=key.rsplit(".", 1)[-1], options=params)
                    break
                except InvalidTrial as issue:
                    if best is not None:
                        raise
                    failure = issue
            else:
                raise failure
        else:
            raise Diagnostic("E050", detail="algorithm")
    except Exception:
        if fault is not None:
            raise fault
        raise
    if fault is not None:
        raise fault
    if not result.success and count >= max_fe:
        raise RunStopped("limit")
    code = getattr(result, "status", None)
    converged = bool(result.success and best is not None)
    return Outcome(best, converged, "converged" if converged else "not_converged",
                   nfev=int(result.nfev), scipy_status=int(code) if code is not None else None)
