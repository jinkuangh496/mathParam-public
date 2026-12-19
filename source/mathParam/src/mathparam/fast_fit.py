"""Schedule sampled and full-data fits with one total evaluation budget.

Only parameters and optimizer state cross the sampling boundary. Full-data
population continuation and local refinement may share a measured point.
"""
from contextlib import nullcontext
from dataclasses import dataclass, replace
from time import perf_counter

import numpy as np

from . import generation_history
from .evaluation import Evaluator
from .fit_population import Population
from .logging_api import get_logger
from .local_refine import select
from .solvers.advanced import ADVANCED
from .solvers.planning import MPDE
from .model import Diagnostic, Evaluation

log = get_logger(__name__)


def _indices(evaluator, response, step):
    selected = np.arange(0, len(response.local_rows), step)
    # A channel with only zero weights cannot be optimized. If necessary
    # substitute the first positive-weight point, without changing the sample size.
    if not any(evaluator.weights[response.destinations[i]] > 0 for i in selected):
        selected[0] = next(i for i, k in enumerate(response.destinations) if evaluator.weights[k] > 0)
        selected.sort()
    return response.local_rows[selected]


def _sample_limit(limit, method):
    # Keep at least two thirds of FE for the real objective. An unconstrained
    # coarse search can exhaust population diversity long before the switch.
    cap = max(1, limit//3)
    if method.algorithm in (MPDE, *ADVANCED.values()):
        dimensions = len(method.free) + len(method.grid)
        cap = min(cap, max(1024, 192 * dimensions))
    return cap


def describe(model, evaluator, method, limit):
    step = model.strategy.fast_fit
    if model.task != "fit" or not model.fits:
        raise Diagnostic("E050", detail="fast_fit")
    if type(step) is not int or not 2 <= step <= 100_000:
        raise Diagnostic("E052", detail="fast_fit")
    full = len(evaluator.observed)
    sampled = sum((len(r.local_rows)+step-1)//step for r in evaluator._responses)
    enabled = sampled < full and bool(method.free or method.grid) and limit >= 2
    mode = model.strategy.fast_refine
    if mode is None:
        supported = method.algorithm in (MPDE, *ADVANCED.values()) and not model.strategy.stages
        mode = ("population" if model.strategy.polish is False else "hybrid") if supported else "local"
    return dict(step=step, sampled=sampled, full=full, enabled=enabled,
                mode=mode, local_algorithm=select(model, method, evaluator) if enabled else None,
                sample_max_fe=_sample_limit(limit, method) if enabled else 0)


def _sample(prepared, step):
    responses = iter(prepared.evaluator._responses)
    tables = []
    for table in prepared.model.data_blocks:
        masks = []
        for _ in table.fits:
            mask = np.zeros(len(table.rows), dtype=bool)
            mask[_indices(prepared.evaluator, next(responses), step)] = True
            masks.append(tuple(mask.tolist()))
        tables.append(replace(table, fit_masks=tuple(masks)))
    # Keep all source rows, including intermediate time steps and the table metadata.
    model = replace(prepared.model, tables=tuple(tables))
    return replace(prepared, model=model, evaluator=Evaluator(model, oscillation=prepared.method.oscillation))


def _stage(prepared, cap, *, start=None, sampling=False, refine=False):
    plan = dict(prepared.plan, max_fe=cap)
    spec = plan.pop("fast_fit", None) or plan.pop("polish")
    method = prepared.method
    if sampling:
        plan["_sampling"] = True
    if refine:
        algorithm = spec["local_algorithm"]
        initial = tuple(start) if start is not None else method.initial
        method = replace(method, algorithm=algorithm, initial=initial, explicit=(True,)*len(initial),
                         oscillation=None, starts=())
        for key in ("stages", "adaptive", "stopping", "search_enclosure"):
            plan.pop(key, None)
        plan.update(algorithm=algorithm, initial=initial, starts=(), _refining=True,
                    _joint_grid=spec.get("mode", "hybrid") == "hybrid")
    return replace(prepared, plan=plan, method=method)


def _record(stage, result):
    winner = result.get("best_feasible")
    return dict(algorithm=stage.plan["algorithm"], active=len(getattr(stage.evaluator, 'observed', ())),
                max_fe=stage.plan["max_fe"],
                initial=stage.method.initial, fe=result["fe"], status=result["status"],
                reason=result["reason"], objective=winner["objective"] if winner else None,
                parameters=winner["parameters"] if winner else None)


def _combine_prediction_stats(first, result):
    """Add worker counters, leaving input dimensions and timeouts as configured."""
    sample = first.get("prediction_stats")
    if not sample:
        return
    stats = result.setdefault("prediction_stats", {})
    for key in ("evaluations", "sampling_s", "elapsed_s"):
        stats[key] = stats.get(key, 0) + sample[key]
    counts = stats.setdefault("counts", {})
    for key, value in sample["counts"].items():
        counts[key] = counts.get(key, 0) + value
    if "runtime" not in sample:
        return
    if "runtime" not in stats:
        stats["runtime"] = sample["runtime"]
        return
    runtime = stats["runtime"]
    for key, value in sample["runtime"].items():
        if ((key.endswith("_seconds") and not key.endswith("_timeout_seconds") and key != "last_seconds")
                or key.endswith("_requests") or key.startswith("output_")
                or key in ("timeouts", "requests", "candidates", "debug_stops", "debug_pages", "input_bytes")):
            runtime[key] = runtime.get(key, 0) + value


def _global_budget(left, size, dimensions, has_anchor):
    """Allow at least a rescore and a trial, reserving up to a third for local work."""
    minimum = size + int(has_anchor) + 1
    if not size or left <= minimum:
        return 0
    reserve = min(left//3, max(64, 64 * dimensions))
    return min(left-1, max(minimum, min(left-reserve, max(1024, 192*dimensions, 2*size+1))))


@dataclass
class _Continuation:
    """Holds one measured full-data point, including its prediction trajectories."""
    sample_winner: tuple | None
    best: Evaluation | None = None
    strict_margins: bool = False


def _sum_work(first, result):
    for key in ("fe", "feasible_evaluations", "cache_hits", "invalid_evaluations",
                "numeric_rejections", "analysis_count", "rhs_count"):
        if key in first:
            result[key] = first[key] + result.get(key, 0)
    if first.get("first_numeric_error"):
        result["first_numeric_error"] = first["first_numeric_error"]
    if first.get("analysis"):
        result["analysis"] = first["analysis"] + result.get("analysis", [])


def _publish_history(records, offset, maximize=False):
    # Both full-data phases use the same vertical scale. Sampling has a
    # different objective and is reported separately.
    for i, record in enumerate(records):
        generation_history.record_generation(
            **dict(record, fe=offset+record["fe"]), improved=i == 0 or (
                record["objective"] > records[i-1]["objective"] if maximize else
                record["objective"] < records[i-1]["objective"]), final=i == len(records)-1)


def _hybrid(prepared, budget, progress, trace, execute_stage, population, info, used, left, limit):
    state = _Continuation(info["sampled"]["parameters"])
    full = _stage(prepared, limit)
    history = generation_history.capture() if generation_history.capturing() else nullcontext([])
    hook = (lambda n, best: progress(used+n, best)) if progress else None
    log.info("hybrid population members=%d cap=%d remaining=%d", population.size, limit, left)
    with population.bind("full"), history as records:
        result = execute_stage(full, budget, hook, trace=trace, _continuation=state)
    # The adapter counts its own trials, after the optional anchor evaluation.
    _publish_history(records, used + int(state.sample_winner is not None))
    info["inherited"] = population.restored
    info["full"] = dict(_record(full, result), initial=None,
                        population_size=population.size if population.restored else 0)
    target = prepared.model.strategy.target or 0.
    remaining = left-result["fe"]
    if (state.best is None or state.best.objective <= target or remaining <= 0
            or result["status"] == "cancelled" or result.get("diagnostic") or result.get("proven")):
        return result
    return polish_after(prepared, budget, progress, trace, execute_stage, state, result,
                        remaining, used, records, info, "polish")


def polish_after(prepared, budget, progress, trace, execute_stage, state, result,
                 remaining, used, records, info, key):
    """Refine the actual measured full-data winner. Both modes share this ledger."""
    # The previous solver may have stopped at its stage budget. Its measured
    # best, including an incumbent from an incomplete generation, remains valid.
    offset = used + result["fe"]
    refine = _stage(prepared, remaining, start=state.best.parameters, refine=True)
    refine.plan.update(_sample_fe=offset, _generation_offset=records[-1]["generation"]+1 if records else 0,
                       _prior_success=result["status"] == "completed",
                       _keep_generation=key == "local" and bool(records))
    hook = (lambda n, best: progress(offset+n, best)) if progress else None
    log.info("full-data local method=%s remaining=%d", refine.method.algorithm, remaining)
    initial = state.best.objective
    polished = execute_stage(refine, budget, hook, trace=trace, _continuation=state)
    info[key] = _record(refine, polished)
    info[key]["initial_objective"] = initial
    if status := polished.pop("_local_stop", None):
        info[key].update(status="failed", reason=status)
    polished.pop("_initial_objective", None)
    # The full predictor stays authorized across these passes and its runtime
    # counters are already cumulative. Only solver-local work needs adding.
    _sum_work(result, polished)
    if trace:
        polished["trace"] = result.get("trace", []) + [
            dict(row, fit_stage="polish") for row in polished.get("trace", ())]
    return polished


def run(prepared, budget, progress, trace, execute_stage):
    spec = prepared.plan["fast_fit"]
    cap = min(budget.remaining, prepared.plan["max_fe"])
    info = dict(step=spec["step"], mode=spec["mode"], sampled=None, full=None, inherited=False)
    if cap < 2 or not spec["enabled"]:
        full = _stage(prepared, cap)
        result = execute_stage(full, budget, progress, trace=trace)
        info["full"] = _record(full, result)
        result["fast_fit"] = info
        return result

    started = perf_counter()
    initial_fe = budget.used
    sample = _stage(_sample(prepared, spec["step"]), _sample_limit(cap, prepared.method), sampling=True)
    log.info("fast fit sampling step=%d observations=%d/%d cap=%d", spec["step"],
             len(sample.evaluator.observed), spec["full"], sample.plan["max_fe"])
    predictor = sample.evaluator.predictor
    if predictor and not getattr(prepared.evaluator.predictor, "_authorized", False):
        raise Diagnostic("E040", detail="trust_python")
    # The sampled worker receives its own read-only masks and custom-loss context.
    # Keep the sampled and full convergence histories on separate scales.
    auth = predictor.authorized(budget.cancel) if predictor else nullcontext()
    history = generation_history.capture() if generation_history.capturing() else nullcontext()
    tick = (lambda used, best: progress(used, None)) if progress else None
    hybrid = spec["mode"] == "hybrid"
    population = Population() if spec["mode"] in ("population", "hybrid") else None
    sampling = population.bind("sampled") if population else nullcontext()
    with auth, history, sampling:
        first = execute_stage(sample, budget, tick, trace=trace)
        if predictor:
            predictor.report(first, None)
    info["sampled"] = _record(sample, first)
    used = budget.used-initial_fe
    if first["status"] == "cancelled" or (
            first.get("diagnostic") and first["diagnostic"] != first.get("first_numeric_error")):
        # Do not publish a sampled solution as a full-data answer.
        first.update(point=None, best_candidate=None, best_feasible=None, proven=False, fast_fit=info)
        if trace:
            first["trace"] = [dict(r, fit_stage="sampled") for r in first.get("trace", ())]
        return first

    start = info["sampled"]["parameters"]
    remaining = cap - used
    dimensions = len(prepared.method.free) + len(prepared.method.grid)
    continuation = (_global_budget(remaining, population.size, dimensions, start is not None)
                    if hybrid else 0)
    if continuation:
        result = _hybrid(prepared, budget, progress, trace, execute_stage, population,
                         info, used, remaining, continuation)
    else:
        resume = not hybrid and population is not None and 0 < population.size < remaining
        if resume:
            full = _stage(prepared, remaining)
            handoff = population.bind("full")
        else:
            if population is not None:
                info["fallback"] = "budget" if population.size else "no_population"
            full = _stage(prepared, remaining, start=start, refine=True)
            full.plan["_sample_fe"] = used
            handoff = nullcontext()
        log.info("fast fit refine method=%s observations=%d population=%d remaining=%d",
                 full.method.algorithm, spec["full"], population.size if resume else 0, remaining)
        hook = (lambda n, best: progress(used+n, best)) if progress else None
        with handoff:
            result = execute_stage(full, budget, hook, trace=trace)
        info["full"] = _record(full, result)
        if resume:
            info["inherited"] = population.restored
            info["full"].update(initial=None, population_size=population.size if population.restored else 0)
        else:
            info["inherited"] = start is not None
            info["full"]["initial_objective"] = result.pop("_initial_objective", None)
    _combine_prediction_stats(first, result)
    result["fast_fit"] = info
    _sum_work(first, result)
    if trace:
        result["trace"] = ([dict(row, fit_stage="sampled") for row in first.get("trace", ())]
                           + [dict(row, fit_stage=row.get("fit_stage", "full")) for row in result.get("trace", ())])
    log.info("fast fit end status=%s fe=%d elapsed=%.6f", result["status"], result["fe"],
             perf_counter()-started)
    return result
