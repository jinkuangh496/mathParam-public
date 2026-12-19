"""Explicit numeric selection and staging. No dynamic module or algorithm loading."""
from dataclasses import replace

from .logging_api import get_logger
from .model import Diagnostic
from .solvers.planning import (MPDE, TRF, TRF_SCALED, SLSQP, ROOTS, ROOT_ONCE,
                               BRUTE, MIXED, MIXED_DE, PROFILE, OSCILLATORY)
from .solvers.extrema import GLOBAL, LOCAL
from .solvers.advanced import ADVANCED
from .solvers.oscillatory import prepare_oscillatory
from .solvers.scout import SCOUT, validate_scout

log = get_logger(__name__)
METHODS = {"trf": TRF, "slsqp": SLSQP, "roots": ROOTS, "grid": BRUTE,
           "mixed": MIXED, "profile": PROFILE, "oscillatory": OSCILLATORY, "mixed_de": MIXED_DE,
           "milp": "scipy.milp", "lattice": "scipy.lattice", **GLOBAL, **LOCAL, **ADVANCED}
METHODS["root_once"] = ROOT_ONCE
METHODS["scout"] = SCOUT
METHODS["trf_scaled"] = TRF_SCALED
METHODS["mpde"] = MPDE


def _select(name, default):
    selected = METHODS.get(name)
    if default == ROOTS and selected == ROOT_ONCE:
        return selected
    if selected is None or not (selected == default or (default == TRF and selected in (SLSQP, TRF_SCALED))):
        raise Diagnostic("E050", detail="algorithm")
    return selected


def _continuous(model, method, name):
    allow_absolute_system = model.loss == "mae" and model.task == "fit" and name == "nelder_mead"
    if (model.task not in ("minimize", "maximize", "fit") or model.constraints
            or (model.dynamics and not allow_absolute_system)
            or not method.free or method.grid or any(p.kind != "real" for p in model.parameters)):
        raise Diagnostic("E050", detail="continuous_only")
    if name in GLOBAL:
        if len(method.free) > 32:
            raise Diagnostic("E053", detail="global_dimensions")
        if any(p.lower is None or p.upper is None for p in model.expanded_parameters):
            raise Diagnostic("E050", detail="finite_bounds")
    return METHODS[name]


def _stage(model, method, name):
    if name == "mpde":
        raise Diagnostic("E050", detail="chain")
    if model.loss in ("mae", "python") and name in ("scout", "trf", "trf_scaled", "profile", "mixed"):
        raise Diagnostic("E050", detail=model.loss+"_method")
    if name == "scout":
        validate_scout(model, method)
        return SCOUT
    if name in GLOBAL or name in LOCAL or name in ADVANCED:
        return _continuous(model, method, name)
    if name == "oscillatory":
        if prepare_oscillatory(model) is None:
            raise Diagnostic("E050", detail="oscillatory_structure")
        return OSCILLATORY
    return _select(name, method.algorithm)


def compatible_methods(model):
    """Check registered selectors against the original domains. Never probe a value."""
    from .solvers.planning import prepare
    if model.strategy.stages or model.task in ("calculate", "simulation"):
        return ()
    if any(v is not None for v in (model.strategy.patience, model.strategy.target, model.strategy.min_delta)):
        try:
            prepare(model, "mpde")
        except Diagnostic:
            return ()
        return ("mpde", *ADVANCED)
    try:
        base = prepare(model, "auto")
        if model.loss in ("mae", "python") and base.algorithm == TRF:
            base = replace(base, algorithm=SLSQP)
    except Diagnostic:
        base = None
    names = []
    for name in METHODS:
        try:
            if name in ("milp", "lattice", "mpde", *ADVANCED):
                prepare(model, name)
            elif base is not None:
                _stage(model, base, name)
            else:
                continue
        except Diagnostic as issue:
            if issue.code not in ("E050", "E053"):
                raise
        else:
            names.append(name)
    return tuple(names)


def resolve(model, method, seed, *, requested=None):
    policy = model.strategy
    if policy.method and policy.method not in METHODS:
        raise Diagnostic("E050", detail="algorithm")
    if requested and policy.stages:
        raise Diagnostic("E050", detail="chain")
    name = requested or policy.method
    if name in ADVANCED:
        return method, ()
    if name != "mpde" and any(v is not None for v in
                                               (policy.patience, policy.target, policy.min_delta)):
        raise Diagnostic("E050", detail="adaptive_options")
    if model.loss in ("mae", "python"):
        if method.algorithm in (MIXED, PROFILE) or name in ("scout", "trf", "trf_scaled", "profile", "mixed"):
            raise Diagnostic("E050", detail=model.loss+"_method")
        if method.algorithm == TRF:
            # Absolute residuals have kinks. Use the registered derivative-free
            # method when the user has not selected a specific strategy.
            if not name and not policy.stages:
                return replace(method, algorithm=LOCAL["nelder_mead"]), ()
            method = replace(method, algorithm=SLSQP)
    if name == "scout":
        validate_scout(model, method)
        return replace(method, algorithm=SCOUT), ()
    if name in GLOBAL or name in LOCAL:
        return replace(method, algorithm=_continuous(model, method, name)), ()
    if name == "oscillatory" or (not name and not policy.stages and method.algorithm == SLSQP):
        modulation = prepare_oscillatory(model)
        if modulation is not None:
            return replace(method, algorithm=OSCILLATORY, oscillation=modulation), ()
        if name:
            raise Diagnostic("E050", detail="oscillatory_structure")
    if name:
        method = replace(method, algorithm=_select(name, method.algorithm))
        if method.algorithm == ROOT_ONCE:
            method = replace(method, starts=(method.initial,))
    if not policy.stages:
        return method, ()
    if (model.task not in ("fit", "minimize", "maximize") or not method.free or method.grid
            or model.constraints or model.dynamics or any(p.kind != "real" for p in model.parameters)):
        raise Diagnostic("E050", detail="continuous_only")
    stages = tuple(dict(algorithm=_stage(model, method, name), max_fe=limit,
                        seed=seed if stage_seed is None else stage_seed)
                   for name, limit, stage_seed in policy.stages)
    log.debug("validated stages task=%s stages=%d", model.task, len(stages))
    return method, stages


def run_chain(prepared, budget, on_progress, trace, run_stage):
    """Continue through a *stage* limit only when a measured first point exists."""
    start = budget.used
    remaining = min(prepared.plan["max_fe"], budget.remaining)
    initial = prepared.method.initial
    direction = -1 if prepared.model.task == "maximize" else 1
    best, result = None, None
    rows, whole_trace = [], []
    valid = hits = invalid = 0
    rejected, first_error = 0, None
    first_analysis = budget.analysis.used
    first_note = len(budget.analysis.notes)
    for index, spec in enumerate(prepared.plan["stages"], 1):
        offset = budget.used - start
        cap = min(spec["max_fe"], remaining - offset)
        if cap <= 0 and result is not None:
            result.update(status="limit", reason="limit", point=None)
            break
        stage_plan = {**prepared.plan, **spec, "max_fe": max(1, cap), "initial": initial}
        del stage_plan["stages"]
        method = replace(prepared.method, algorithm=spec["algorithm"], initial=initial)
        evaluator = prepared.evaluator
        if spec["algorithm"] == OSCILLATORY:
            from .evaluation import Evaluator
            method = replace(method, oscillation=prepare_oscillatory(prepared.model))
            evaluator = Evaluator(prepared.model, oscillation=method.oscillation)
        stage = replace(prepared, method=method, evaluator=evaluator, plan=stage_plan)
        log.info("stage start number=%d algorithm=%s remaining=%d", index, spec["algorithm"], cap)
        hook = None if on_progress is None else lambda used, point: on_progress(offset+used, point)
        result = run_stage(stage, budget, hook, trace=trace)
        hits += result["cache_hits"]
        invalid += result.get("invalid_evaluations", 0)
        rejected += result.get("numeric_rejections", 0)
        first_error = first_error or result.get("first_numeric_error")
        valid += result["feasible_evaluations"]
        row = dict(index=index, initial=initial, **spec, effective_max_fe=cap,
                   status=result["status"], reason=result["reason"], fe=result["fe"],
                   scipy_status=result["scipy_status"], nfev=result["nfev"], njev=result["njev"])
        rows.append(row)
        if trace:
            whole_trace.extend(result["trace"])
        candidate = result["best_feasible"]
        if candidate and (best is None or direction*candidate["objective"] < direction*best["objective"]):
            best = candidate
        row["objective"] = candidate["objective"] if candidate else None
        if best:
            initial = best["parameters"]
            row["next_point"] = initial
            row["best_objective"] = best["objective"]
        log.info("stage finished number=%d status=%s fe=%d", index, result["status"], result["fe"])
        if result["status"] not in ("completed", "limit") or best is None:
            break

    result["stages"] = rows
    result["analysis_count"] = budget.analysis.used - first_analysis
    result["analysis"] = budget.analysis.notes[first_note:]
    if invalid:
        result["invalid_evaluations"] = invalid
    if rejected:
        result.update(numeric_rejections=rejected, first_numeric_error=first_error)
    if trace:
        result["trace"] = whole_trace
    result.update(best_candidate=best, best_feasible=best, fe=budget.used-start,
                  cache_hits=hits, feasible_evaluations=valid, nfev=None, njev=None, scipy_status=None)
    if prepared.model.fits and best and result["status"] != "completed" and not prepared.plan.get("_sampling"):
        from .fit_metrics import report
        from .model import Evaluation
        candidate = Evaluation(tuple(best["parameters"]), best["objective"],
                               residuals=tuple(best["residuals"]), predictions=tuple(best["predictions"]))
        result.update(report(prepared.evaluator, candidate, basis="best_feasible"))
    # The final solver owns convergence. A different point retained from a
    # limited stage is a measured candidate, never a substitute for that result.
    return result
