"""Append one full-data local search to global optimization within the same FE ledger."""
from contextlib import nullcontext

from . import generation_history
from .fast_fit import _Continuation, _publish_history, _record, _stage, polish_after
from .local_refine import PATTERN, reached, select
from .logging_api import get_logger
from .solvers.advanced import ADVANCED
from .solvers.extrema import GLOBAL
from .solvers.planning import MIXED, MIXED_DE, MPDE, OSCILLATORY, PROFILE
from .solvers.scout import SCOUT

log = get_logger(__name__)
_GLOBALS = frozenset((MPDE, *ADVANCED.values(), *GLOBAL.values(), SCOUT,
                      MIXED, MIXED_DE, OSCILLATORY, PROFILE, "scipy.lattice"))


def describe(model, method, evaluator):
    """Direct evaluations, exhaustive grids and standalone local solvers stay single-pass."""
    if (method.algorithm not in _GLOBALS or model.task not in ("fit", "minimize", "maximize", "solve")
            or not (method.free or method.grid)):
        return None
    return dict(enabled=model.strategy.polish is not False, local_algorithm=select(model, method, evaluator))


def _global_limit(method, cap, local):
    # Do not curtail finite enumeration or consume an entire small population
    # budget just to guarantee a local step. Early convergence leaves more time.
    dimensions = len(method.free) + len(method.grid)
    # Reserve several derivative stencils for a smooth objective. A grid
    # search also polls pairs and therefore needs a larger allowance.
    demand = 64 * dimensions if local == PATTERN else 8 * (2 * dimensions + 1)
    reserve = min(cap // 5, demand)
    if (cap < 160 or reserve < 2 * dimensions + 1
            or (not method.free and method.candidates is not None and method.candidates <= cap)):
        return cap
    return cap - reserve


def _aggregate_backend(primary, result, local):
    """Keep native stop diagnostics and account for the additional host calls separately."""
    if "backend" not in primary:
        return
    backend = dict(primary["backend"])
    backend.update(global_fe=primary["fe"], local_fe=local["fe"], nfev=result["fe"],
                   invalid=result.get("invalid_evaluations", 0), cache_hits=result["cache_hits"])
    if "population_fe" in backend:
        backend["polish_fe"] = backend.get("polish_fe", 0) + local["fe"]
    if "fe_by_stage" in backend:
        backend["fe_by_stage"] = dict(backend["fe_by_stage"], final_local=local["fe"])
    result.update(backend=backend, nfev=result["fe"])


def run(prepared, budget, progress, trace, execute_stage):
    """Pass the incumbent and full evaluator forward, retaining every measured improvement."""
    model, method = prepared.model, prepared.method
    cap = min(budget.remaining, prepared.plan["max_fe"])
    first = _stage(prepared, _global_limit(method, cap, prepared.plan["polish"]["local_algorithm"]))
    if method.algorithm == MPDE and first.plan["adaptive"]["payload"] == "residual":
        # Residual exploration sizes its whole schedule from the original
        # budget. Enforce the stage boundary in the callback, not by changing
        # the restart sequence and competing frequency probes.
        first.plan["_search_horizon"] = cap
    state = _Continuation(None, strict_margins=method.algorithm == MIXED_DE)
    history = generation_history.capture() if generation_history.capturing() else nullcontext([])
    log.info("global search method=%s global_cap=%d total=%d", method.algorithm, first.plan["max_fe"], cap)
    with history as records:
        primary = execute_stage(first, budget, progress, trace=trace, _continuation=state)
    _publish_history(records, 0, model.task == "maximize")
    info = {"global": _record(first, primary), "local": None}
    remaining = cap - primary["fe"]
    if (state.best is None or not remaining or reached(model, state.best) or primary.get("proven")
            or primary["status"] == "cancelled" or primary.get("diagnostic")
            or primary["reason"] == "residual_target"):
        primary["polish"] = info
        return primary

    result = polish_after(prepared, budget, progress, trace, execute_stage, state, primary,
                          remaining, 0, records, info, "local")
    _aggregate_backend(primary, result, info["local"])
    # A final local pass adds evaluations, not global generations.
    if records and state.best is not None:
        generation_history.record_generation(
            generation=records[-1]["generation"], fe=result["fe"], objective=state.best.objective,
            parameters=state.best.parameters, stage="final:polish", final=True)
    result["polish"] = info
    log.info("global polish end global=%d local=%d status=%s", primary["fe"], info["local"]["fe"],
             result["status"])
    return result
