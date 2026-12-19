"""Metered bridge to the reviewed mpde implementation.

The optimizer proposes vectors in physical coordinates. The host verifies
domains, records every real model evaluation, and keeps feasibility,
residuals, weights, cancellation and target handling unchanged.

Source note: the numerical kernel lives unchanged in
``adaptive_domain_core/`` and is the user-delivered implementation whose
provenance and RDEx/RDE26 MIT notices are recorded in
``docs/mathParam/spec/adaptive-notices.txt``. This adapter and the surrounding
FE ledger are project-local. Full classification is in
``resources/ALGORITHM-SOURCES.md``.
"""
import sys
from math import ceil, floor, isfinite
from time import perf_counter

import numpy as np

from ..generation_history import capturing, record_generation
from ..logging_api import get_logger
from ..model import Diagnostic, RunStopped
from .planning import MPDE, Method, from_lower_bound

log = get_logger(__name__)
_LIMIT = 4_000_000
_DIMENSIONS = 4096
_ENUMERATE = 4096
_BATCH = 128
_TOLERANCE = 1.0e-12
_HISTORY_CHECKPOINTS = frozenset({
    "check", "subspace", "agreement", "equalities", "neighborhood",
    "fixed_bounds", "enumerate",
})
_HISTORY_LOCAL_MARKERS = (
    "polish", "local", "block", "agreement", "subspace", "check", "resolve",
    "weak", "tangent", "project", "powell", "newton", "rotated",
    "coordinate", "slice", "section", "line", "neighborhood", "equalit",
)


def _event_text(value):
    if value is None or isinstance(value, (bool, int)):
        return ""
    return str(value).strip()


def _history_checkpoint(event):
    stage = _event_text(event.get("stage")).casefold()
    phase = _event_text(event.get("phase")).casefold()
    return stage in _HISTORY_CHECKPOINTS or phase in _HISTORY_CHECKPOINTS


def _history_stage(event, *, restart):
    stage = _event_text(event.get("stage")) or "generation"
    phase = _event_text(event.get("phase"))
    selected = _event_text(event.get("selected"))
    words = " ".join((stage, phase, selected)).casefold().replace("-", "_").replace(":", "_")
    restart = bool(restart or "restart" in words)
    local = any(marker in words for marker in _HISTORY_LOCAL_MARKERS)
    category = ":".join(
        item for item in ("restart" if restart else "", "local" if local else "") if item
    )
    prefixes = {stage.casefold(), *(category.split(":") if category else ())}
    labels = [stage]
    if phase and phase.casefold() not in prefixes:
        labels.append(phase)
    if selected and selected.casefold() not in {label.casefold() for label in labels} | prefixes:
        labels.append(selected)
    body = ":".join(labels)
    if category and body.casefold() != category and not body.casefold().startswith(category + ":"):
        body = f"{category}:{body}"
    return body


def _final_stage(reason):
    text = str(reason or "completed").strip() or "completed"
    return f"final:{text}"


def _is_integer(parameter):
    return parameter.kind in ("whole", "integer", "binary")


def _adjusted_bounds(parameter):
    if parameter.kind == "binary":
        return 0.0, 1.0
    lower, upper = parameter.lower, parameter.upper
    if _is_integer(parameter):
        if lower is not None:
            lower = float(ceil(lower))
        if upper is not None:
            upper = float(floor(upper))
    return lower, upper


def _default_initial(parameter, lower, upper):
    if parameter.start is not None:
        return float(parameter.start)
    if lower is not None and upper is not None:
        if lower == upper:
            value = lower
        elif lower < 0 < upper:
            value = 0.0
        else:
            value = 0.5 * lower + 0.5 * upper
    elif lower is not None:
        value = from_lower_bound(lower)
    elif upper is not None:
        value = -from_lower_bound(-upper)
    else:
        value = 0.0
    return float(round(value)) if _is_integer(parameter) else float(value)


def _dimension(parameter):
    if parameter.kind == "choice":
        if len(parameter.choices) > 100_000:
            raise Diagnostic("E050", parameter.span, "discrete_axis_limit")
        if (not parameter.choices or len(set(parameter.choices)) != len(parameter.choices)
                or not all(map(isfinite, parameter.choices))):
            raise Diagnostic("E026", parameter.span, parameter.name)
        value = parameter.choices[0] if parameter.start is None else parameter.start
        if value not in parameter.choices:
            raise Diagnostic("E026", parameter.span, parameter.name)
        return float(value), len(parameter.choices)
    if parameter.kind not in ("real", "whole", "integer", "binary"):
        raise Diagnostic("E050", parameter.span, "unsupported_domain")
    lower, upper = _adjusted_bounds(parameter)
    if lower is not None and upper is not None and lower > upper:
        raise Diagnostic("E026", parameter.span, parameter.name)
    value = _default_initial(parameter, lower, upper)
    if not isfinite(value) or (lower is not None and value < lower) or (upper is not None and value > upper):
        raise Diagnostic("E026", parameter.span, parameter.name)
    if parameter.kind == "real":
        return value, 1 if lower is not None and lower == upper else None
    if not value.is_integer():
        raise Diagnostic("E026", parameter.span, parameter.name)
    if lower is not None and upper is not None:
        if max(abs(lower), abs(upper)) >= 2**52:
            raise Diagnostic("E050", parameter.span, "integer_precision")
        size = int(upper - lower) + 1
    else:
        if any(bound is not None and abs(bound) >= 2**52 for bound in (lower, upper)):
            raise Diagnostic("E050", parameter.span, "integer_precision")
        size = None
    return value, size


def prepare_mpde(model):
    """Accept open real bounds and finite typed coordinates without probing."""
    if model.task not in {"fit", "solve", "feasible", "minimize", "maximize"}:
        raise Diagnostic("E050", detail="unsupported_task")
    if model.strategy.stages:
        raise Diagnostic("E050", detail="chain")
    patience, target = model.strategy.patience, model.strategy.target
    if patience is not None and (type(patience) is not int or not 1 <= patience <= 100_000):
        raise Diagnostic("E052", detail="patience")
    delta = model.strategy.min_delta
    if delta is not None and (not isfinite(delta) or delta < 0):
        raise Diagnostic("E052", detail="min_delta")
    if target is not None:
        if model.task not in {"minimize", "maximize", "fit"}:
            raise Diagnostic("E050", detail="adaptive_target")
        if (type(target) not in (float, int) or not isfinite(target)
                or (model.task == "fit" and target < 0)):
            raise Diagnostic("E052", detail="target")
    combined_constraints = model.constraints + model.parameter_constraints
    if any(relation.op not in ("=", "<=", ">=") for relation in combined_constraints):
        raise Diagnostic("E050", detail="open_constraint_unsupported")
    initial, explicit, free, grid = [], [], [], []
    count = 1
    for i, parameter in enumerate(model.expanded_parameters):
        value, size = _dimension(parameter)
        initial.append(value)
        explicit.append(parameter.start is not None)
        if size is None:
            free.append(i)
        elif size > 1:
            count = min(2**53, count * size)
            grid.append((i, size))
        if len(free) + len(grid) > _DIMENSIONS:
            raise Diagnostic("E053", detail="global_dimensions")
    return Method(MPDE, tuple(initial), tuple(free), tuple(grid),
                  count if grid and count < 2**53 else None, explicit=tuple(explicit))


def settings(model, method, *, batch):
    """Choose the public entry and callback contract without evaluating the model."""
    from .adaptive_domain_core.adaptive_wid_domain_4m import DEFAULT_PATIENCE
    constraints = model.constraints + model.parameter_constraints
    real_box = (model.task in {"minimize", "maximize"} and not method.grid
                and not constraints and bool(method.free)
                and all(model.expanded_parameters[i].kind == "real" for i in method.free))
    payload = "constraints" if constraints else "scalar"
    if not constraints and model.task in {"fit", "solve"} and model.loss not in ("mae", "rmse", "python"):
        if method.grid:
            live = _LIMIT if method.free else min(_LIMIT, method.candidates or _LIMIT)
        else:
            live = 3 * max(18, 6 * len(method.free))
        if live * max(model.response_cells, len(model.equations)) <= 4_000_000:
            payload = "residual"
    vectorized = real_box and batch
    active = tuple(sorted((*method.free, *(i for i, _ in method.grid))))
    flags = [method.explicit[i] if i < len(method.explicit) else False for i in active]
    initial_mode = ("exact" if active and all(flags) else
                    "missing" if not any(flags) else "partial_not_promoted")
    return dict(
        entry="minimize" if real_box else "minimize_typed",
        payload=payload,
        policy="adaptive",
        patience=DEFAULT_PATIENCE if model.strategy.patience is None else model.strategy.patience,
        target=model.strategy.target,
        min_delta=model.strategy.min_delta or 0.,
        batch=vectorized,
        max_batch=_BATCH if vectorized else 1,
        enumeration_threshold=None if real_box else _ENUMERATE,
        constraint_tolerance=_TOLERANCE if constraints else None,
        initial_mode=initial_mode,
        initial_supplied=initial_mode == "exact",
    )


class _Plateau(Exception):
    pass


class _Satisfied(Exception):
    """The host verified an original equation root, feasible point or zero loss."""


class _Ledger:
    """Bridge both public optimizer entries to one host evaluation ledger."""

    def __init__(self, model, method, evaluate, limit):
        self.model, self.initial = model, method.initial
        self.evaluate, self.limit = evaluate, limit
        self.cancelled = getattr(evaluate, "cancelled", None)
        self.info = getattr(evaluate, "backend", None)
        if self.info is None:
            self.info = dict(settings(model, method, batch=False), generations=0, cache_hits=0,
                             complete_finite_check=False, batches=0)
            self.info["cache_hits_complete"] = False
        self.info.update(mode="mpde", cache_hits_complete=False,
                         all_points_visited=False, max_evaluations=limit)
        self.sign = -1 if model.task == "maximize" else 1
        self.target = self.sign * self.info["target"] if self.info["target"] is not None else None
        from .stagnation import Stagnation
        self.monitor = Stagnation(self.info["patience"], model.strategy.min_delta or 0.)
        self.last_round = -1
        self.used = self.invalid = 0
        self.best = self.verified = self.fault = None
        self.history_enabled = capturing()
        self.history_zero = False
        self.history_generation = 0
        self.history_last_raw = None
        self.history_epoch_base = 0
        self.history_last_best = None
        self.active = tuple(sorted((*method.free, *(i for i, _ in method.grid))))
        params = model.expanded_parameters
        self.choices = {i: params[i].choices for i in self.active if params[i].kind == "choice"}
        self.box = [(0, len(self.choices[i]) - 1) if i in self.choices else _adjusted_bounds(params[i])
                    for i in self.active]
        self.start = [self.choices[i].index(self.initial[i]) if i in self.choices else self.initial[i]
                      for i in self.active]
        flags = [method.explicit[i] if i < len(method.explicit) else False for i in self.active]
        self.x0 = list(self.start) if self.active and all(flags) else None
        self.info.update(
            initial_supplied=self.x0 is not None,
            initial_mode=("exact" if self.x0 is not None else
                          "missing" if not any(flags) else "partial_not_promoted"),
            initial_zero=([] if self.x0 is None else [float(v) == 0.0 for v in self.x0]),
            search_hint_count=sum(
                params[i].search is not None
                for i in self.active
            ),
        )
        self.integral = [params[i].kind in ("whole", "integer", "choice", "binary")
                         for i in self.active]
        self.binary = [params[i].kind == "binary" for i in self.active]
        self.explicit_equality = model.strategy.eq_atol is not None or model.strategy.eq_rtol is not None
        self.constraints = model.constraints + model.parameter_constraints
        self.eq = [i for i, r in enumerate(self.constraints) if r.op == "="]
        self.ineq = [i for i, r in enumerate(self.constraints) if r.op != "="]

    def check(self):
        if self.cancelled is not None and self.cancelled():
            raise RunStopped("cancelled")
        if self.used >= self.limit:
            raise RunStopped("limit")

    def poll(self):
        self.check()
        return False

    def _history_snapshot(self):
        point = self.best
        if point is None or not getattr(point, "feasible", False):
            return None
        objective = getattr(point, "objective", None)
        if objective is None:
            return None
        objective = float(objective)
        if not isfinite(objective):
            return None
        return objective, [float(value) for value in point.parameters]

    def _history_record(self, generation, stage, *, replace_last=False, final=False):
        if not self.history_enabled:
            return False
        # Read the host-verified feasible incumbent, never the core's local score.
        snapshot = self._history_snapshot()
        if snapshot is None:
            return False
        objective, parameters = snapshot
        signed = self.sign * objective
        improved = self.history_last_best is None or signed < self.history_last_best
        written = record_generation(
            generation=generation,
            fe=self.used,
            objective=objective,
            parameters=parameters,
            stage=stage,
            improved=improved,
            replace_last=replace_last,
            final=final,
        )
        if written:
            self.history_zero = True
            self.history_last_best = signed
        return written

    def _history_initial(self):
        if not self.history_enabled or self.history_zero:
            return False
        return self._history_record(0, "initial")

    def _note_generation(self, event):
        if not self.history_enabled:
            return
        raw = event.get("generation")
        if isinstance(raw, bool):
            raw = None
        try:
            raw = int(raw) if raw is not None else None
        except (TypeError, ValueError, OverflowError):
            raw = None
        if raw is not None and raw < 0:
            raw = None
        previous_raw = self.history_last_raw
        if raw is None:
            raw = 0 if previous_raw is None else previous_raw + 1
        restart = False
        # Domain windows reuse native generation numbers; keep host generations
        # monotonic and mark each reset window in the stage label.
        if previous_raw is None:
            self.history_epoch_base = 0
            host = raw
        else:
            checkpoint = _history_checkpoint(event)
            if raw < previous_raw or (raw == previous_raw and raw > 0 and not checkpoint):
                restart = True
                self.history_epoch_base = self.history_generation
                host = self.history_epoch_base + raw
            else:
                host = self.history_epoch_base + raw
        if host < self.history_generation:
            host = self.history_generation
        replace = self.history_zero and host == self.history_generation
        self.history_generation = host
        self.history_last_raw = raw
        self._history_record(
            host,
            _history_stage(event, restart=restart),
            replace_last=replace,
        )

    def finalize_history(self, reason):
        if not self.history_enabled:
            return False
        generation = self.history_generation if self.history_zero else 0
        return self._history_record(generation, _final_stage(reason), final=True)

    def record(self, event):
        self.info["generations"] = int(event.get("generation", self.info.get("generations", 0)))
        if "stale" in event:
            self.info["final_stale"] = int(event["stale"])
        self._note_generation(event)
        # Leave the native default and its restart logic untouched. Never
        # turn an incomplete finite enumeration into proof of exhaustion.
        if (self.monitor.delta and self.verified is not None and "generation" in event
                and self.last_round != self.used and event.get("stage") != "enumerate"):
            self.last_round = self.used
            if self.monitor.advance(self.sign * self.verified.objective):
                raise _Plateau
        self.check()

    def decode(self, x):
        vector = list(self.initial)
        params = self.model.expanded_parameters
        for i, item in zip(self.active, x, strict=True):
            value = float(item)
            if not isfinite(value):
                raise Diagnostic("E026")
            parameter = params[i]
            if i in self.choices:
                if not value.is_integer() or not 0 <= value < len(self.choices[i]):
                    raise Diagnostic("E026")
                value = self.choices[i][int(value)]
            elif parameter.kind == "real":
                if parameter.lower is not None and value < parameter.lower:
                    raise Diagnostic("E026")
                if parameter.upper is not None and value > parameter.upper:
                    raise Diagnostic("E026")
            else:
                if not value.is_integer():
                    raise Diagnostic("E026")
                lo, hi = _adjusted_bounds(parameter)
                if (lo is not None and value < lo) or (hi is not None and value > hi):
                    raise Diagnostic("E026")
            vector[i] = value
        return tuple(vector)

    def _accept(self, point, vector):
        if point.feasible:
            value = self.sign * point.objective
            if self.best is None or value < self.sign * self.best.objective:
                self.best = point
            if self.history_enabled and not self.history_zero:
                self._history_initial()
            if (self.model.task == "feasible"
                    or (self.model.task == "solve" and point.is_root)
                    or (self.model.task == "fit" and value == 0 and not any(point.weighted))):
                self.verified = point
                raise _Satisfied
            if ((self.explicit_equality or all(abs(point.margins[i]) <= _TOLERANCE for i in self.eq))
                    and all(point.margins[i] >= -_TOLERANCE for i in self.ineq)
                    and (self.verified is None
                         or value < self.sign * self.verified.objective)):
                self.verified = point

    def score(self, x):
        self.check()
        vector = self.decode(x)
        self.used += 1
        try:
            point = self.evaluate(vector)
        except Diagnostic as issue:
            precision = issue.code == "E026" and issue.detail == "integer_precision"
            if issue.code not in ("E051", "E056") and not precision:
                raise
            self.invalid += 1
            if self.fault is None:
                self.fault = Diagnostic(issue.code, issue.span, issue.detail, related=issue.related)
            self.check()
            raise ArithmeticError from None
        self.check()
        value = self.sign * point.objective
        if not isfinite(value) or len(point.margins) != len(self.constraints):
            raise Diagnostic("E057")
        self._accept(point, vector)
        if self.info["payload"] == "residual":
            return point.weighted
        if self.constraints:
            equalities = tuple(point.margins[i] for i in self.eq)
            if self.explicit_equality and equalities:
                # The host has checked relative scales and integer exactness.
                # Do not let the native fixed tolerance overturn its verdict.
                if point.feasible:
                    equalities = (0.,) * len(equalities)
                elif all(abs(v) <= _TOLERANCE for v in equalities) and all(
                        point.margins[i] >= -_TOLERANCE for i in self.ineq):
                    equalities = (2 * _TOLERANCE, *equalities[1:])
            return value, tuple(-point.margins[i] for i in self.ineq), equalities
        return value

    def batch(self, x):
        """Split the last population at the exact remaining FE, even mid-batch."""
        values = np.empty(len(x), dtype=float)
        start = 0
        while start < len(x):
            self.check()
            remaining = self.limit - self.used
            if self.target is not None and remaining > 1:
                remaining -= 1
            count = min(len(x) - start, remaining, _BATCH if self.used else 1)
            stop = start + count
            samples = np.asarray(x[start:stop], dtype=float)
            if len(self.active) != len(self.initial):
                full = np.tile(self.initial, (count, 1))
                full[:, self.active] = samples
                samples = full
            self.used += count
            self.info["batches"] += 1
            scores = self.evaluate.screen(samples)
            self.invalid += int(np.count_nonzero(~np.isfinite(scores)))
            self.best = self.verified = self.evaluate.best()
            if self.history_enabled and not self.history_zero:
                self._history_initial()
            self.check()
            if (self.target is not None and self.best is not None
                    and self.sign * self.best.objective <= self.target and stop < len(x)):
                raise _Satisfied
            values[start:stop] = self.sign * scores
            start = stop
        return values

    def finish(self, result):
        """Expose bounded, JSON-native evidence from the actual backend."""
        if result.nfev != self.used or result.invalid != self.invalid:
            raise Diagnostic("E057")
        if (self.verified is not None
                and (result.x is None or not getattr(result, "feasible", True)
                     or result.fun != self.sign * self.verified.objective)):
            raise Diagnostic("E057")
        details = result.details
        fees = {key: int(value) for key, value in details["fe_by_stage"].items()}
        if sum(fees.values()) != self.used:
            raise Diagnostic("E057")
        self.info.update(
            termination=result.termination,
            nfev=self.used,
            invalid=self.invalid,
            final_stale=int(details.get("final_stale", 0)),
            generations=int(getattr(result, "generations", 0)),
            local_evaluations=int(getattr(result, "local_evaluations", 0)),
            cache_hits=int(getattr(result, "cache_hits", 0)),
            cache_hits_complete=True,
            restarts=int(getattr(result, "restarts", details.get("restart_count", 0))),
            all_points_visited=bool(details.get("all_points_visited")),
            complete_finite_check=bool(details.get("complete_finite_check")),
            fe_by_stage=fees,
            finite_passthrough=bool(details.get("finite_passthrough", False)),
            domain=details.get("domain"),
            domain_stages=details.get("domain_stages", ()),
            adaptive_scale=details.get("adaptive_scale"),
            restart_count=int(details.get("restart_count", 0)),
            local_polish=details.get("local_polish", ()),
        )
        if "residual_search" in details:
            self.info["residual_search"] = details["residual_search"]


def _fixed_point(ledger):
    """Evaluate a model with no free coordinates exactly once.

    Returns False when the only candidate is invalid; the public solver still
    reports the paid failure through the common invalid-evaluation path.
    """
    ledger.check()
    vector = tuple(ledger.initial)
    ledger.used = 1
    try:
        point = ledger.evaluate(vector)
    except Diagnostic as issue:
        if issue.code not in ("E051", "E056"):
            raise
        ledger.invalid = 1
        ledger.fault = Diagnostic(issue.code, issue.span, issue.detail, related=issue.related)
        return False
    value = ledger.sign * point.objective
    if not isfinite(value) or len(point.margins) != len(ledger.constraints):
        raise Diagnostic("E057")
    ledger._accept(point, vector)
    return True


def solve_mpde(model, method, evaluate, *, max_fe, seed):
    """Run mpde through the same host ledger as other methods."""
    if type(max_fe) is not int or max_fe <= 0:
        raise Diagnostic("E052", detail="max_fe")
    if max_fe > _LIMIT:
        raise Diagnostic("E052", detail="max_fe")
    from .adaptive_domain_core.adaptive_wid_domain_4m import minimize, minimize_typed
    from .scipy_adapter import Outcome

    ledger = _Ledger(model, method, evaluate, max_fe)
    info = ledger.info
    raw = None
    started = perf_counter()
    log.info("domain adaptive start entry=%s payload=%s dimension=%d budget=%d batch=%s initial=%s",
             info["entry"], info["payload"], len(ledger.active), max_fe, info["batch"],
             info["initial_mode"])
    try:
        ledger.check()
        if not ledger.active:
            feasible = _fixed_point(ledger)
            info.update(termination="fixed_bounds" if feasible else "no_finite_value",
                        nfev=ledger.used, invalid=ledger.invalid,
                        generations=0, local_evaluations=0, final_stale=0,
                        fe_by_stage={"fixed": ledger.used}, cache_hits_complete=True)
        else:
            remaining = ledger.limit - ledger.used
            options = dict(
                max_evaluations=remaining,
                seed=seed,
                x0=ledger.x0,
                patience=info["patience"],
                policy="adaptive",
                on_generation=ledger.record,
                cancel=ledger.poll,
                target=ledger.target,
            )
            if info["entry"] == "minimize":
                raw = minimize(
                    ledger.score,
                    ledger.box,
                    batch=ledger.batch if info["batch"] else None,
                    **options,
                )
            else:
                # Only smooth real fits have a useful continuous residual stencil.
                # Keep equations, quantized variables and all discrete ledgers intact.
                residual_search = (
                    model.task == "fit" and info["payload"] == "residual"
                    and not any(ledger.integral) and not ledger.constraints
                    and not any(p.decimals is not None for p in model.expanded_parameters)
                )
                raw = minimize_typed(
                    ledger.score,
                    ledger.box,
                    integrality=ledger.integral,
                    binary=ledger.binary,
                    constraint_tolerance=_TOLERANCE,
                    enumeration_threshold=_ENUMERATE,
                    least_squares=info["payload"] == "residual",
                    residual_search=residual_search,
                    **options,
                )
            ledger.check()
            ledger.finish(raw)
            if "residual_search" in info:
                report = info["residual_search"]
                log.info("domain residual search fe=%d starts=%d profiles=%d cache=%d windows=%d stale=%d",
                         report["nfev"], report["starts"], report["profiles"], report["cache_hits"],
                         len(info["domain_stages"]), info["final_stale"])
    except _Plateau:
        info.update(termination="stagnation", nfev=ledger.used, invalid=ledger.invalid,
                    final_stale=ledger.monitor.stale, stop_reason="min_delta")
    except _Satisfied:
        info.update(termination="target_reached", nfev=ledger.used, invalid=ledger.invalid)
    finally:
        if not info.get("cache_hits_complete"):
            hits = 0 if raw is None else int(getattr(raw, "cache_hits", 0))
            info.update(cache_hits=hits, cache_hits_complete=raw is not None)
        if ledger.history_enabled:
            reason = info.get("termination")
            if reason is None:
                failure = sys.exc_info()[1]
                reason = getattr(failure, "code", None) or "interrupted"
            ledger.finalize_history(reason)

    if ledger.invalid and ledger.invalid == ledger.used:
        raise ledger.fault or Diagnostic("E056")
    completed_grid = (
        info["termination"] == "finite_domain_exhausted"
        and info["complete_finite_check"]
        and not method.free
        and method.candidates is not None
        and ledger.used >= method.candidates
        and not ledger.invalid
    )
    point = ledger.best if completed_grid else ledger.verified
    if model.task == "solve" and (point is None or not point.is_root):
        reason = "no_root"
    elif ledger.best is None:
        reason = "no_feasible"
    elif point is None:
        reason = "not_converged"
    elif completed_grid:
        reason = "exhaustive"
    elif info["termination"] == "target_reached" and model.task in {"fit", "solve"} and ledger.target is None:
        reason = "residual_target"
    elif info["termination"] in ("stagnation", "target_reached", "schedule_complete",
                                 "fixed_bounds", "finite_domain_exhausted"):
        reason = "converged"
    else:
        reason = "not_converged"
    success = reason in ("exhaustive", "converged", "residual_target")
    if ledger.target is not None:
        info["target_met"] = bool(success and ledger.sign * point.objective <= ledger.target)
    roots = (point,) if success and model.task == "solve" else ()
    log.info("domain adaptive end termination=%s reason=%s fe=%d invalid=%d elapsed=%.6fs",
             info["termination"], reason, ledger.used, ledger.invalid, perf_counter() - started)
    return Outcome(point if success else None, success, reason, roots=roots, proven=completed_grid,
                   nfev=ledger.used, cache_hits=info["cache_hits"], backend=info)
