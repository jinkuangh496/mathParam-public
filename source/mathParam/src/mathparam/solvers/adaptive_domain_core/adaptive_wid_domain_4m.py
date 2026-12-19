"""Domain-aware Adaptive Wid with a strict four-million-evaluation ceiling.

Finite problems keep the frozen adaptive_wid_4m trajectory. Problems with
missing bounds use the search_domain package: stratified multi-scale
initialization, explicit-zero handling, adaptive finite windows, reflection,
benefit-based stage budgets, and stagnation restarts.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
import heapq
import math
import operator

import numpy as np

if __package__:
    from . import adaptive_wid_4m as base
    from .search_domain import (
        AdaptiveScale,
        DomainSpec,
        RestartController,
        bfgs_polish,
        repair_population,
        sample_domain,
    )
else:
    import adaptive_wid_4m as base
    from search_domain import (
        AdaptiveScale,
        DomainSpec,
        RestartController,
        bfgs_polish,
        repair_population,
        sample_domain,
    )


NAME = "adaptive_wid_domain_4m"
LIMIT = 4_000_000
DEFAULT_PATIENCE = 100
BatchStop = base.BatchStop


class _Hit(Exception):
    def __init__(self, reason: str):
        self.reason = reason


def _check_budget(value) -> int:
    if isinstance(value, (bool, np.bool_)):
        raise TypeError("max_evaluations must be an integer")
    limit = operator.index(value)
    if not 1 <= limit <= LIMIT:
        raise ValueError("max_evaluations must be in 1..4000000")
    return limit


def _parse(bounds, x0, integrality, binary, scale):
    return DomainSpec.from_bounds(
        bounds,
        x0=x0,
        integrality=integrality,
        binary=binary,
        scale=scale,
    )


@dataclass
class _ContinuousTracker:
    objective: object
    batch: object
    limit: int
    cancel: object
    target: float | None

    def __post_init__(self):
        self.n = 0
        self.invalid = 0
        self.best = math.inf
        self.best_x = None
        self.best_at = 0
        self.initialized = False
        self._heap = []
        self._serial = 0
        self.recent = deque(maxlen=512)

    def _check(self):
        if self.n >= self.limit:
            raise _Hit("evaluation_limit")
        if self.cancel is not None and self.cancel():
            raise _Hit("cancelled")

    def _record(self, points: np.ndarray, scores: np.ndarray):
        self.n += len(points)
        finite = np.isfinite(scores)
        self.invalid += int((~finite).sum())
        if len(points) >= self.recent.maxlen:
            self.recent.clear()
            self.recent.extend(points[-self.recent.maxlen :].copy())
        else:
            self.recent.extend(points.copy())
        if finite.any():
            k = int(np.argmin(np.where(finite, scores, np.inf)))
            score = float(scores[k])
            if score < self.best:
                self.best = score
                self.best_x = np.array(points[k], copy=True)
                self.best_at = self.n - len(points) + k + 1
            # Keep only a small elite reservoir for physical-scale estimates.
            for local in np.argsort(np.where(finite, scores, np.inf))[: min(8, len(points))]:
                if not finite[local]:
                    break
                value = float(scores[local])
                self._serial += 1
                item = (-value, self._serial, np.array(points[local], copy=True))
                if len(self._heap) < 64:
                    heapq.heappush(self._heap, item)
                elif value < -self._heap[0][0]:
                    heapq.heapreplace(self._heap, item)
        if (
            self.target is not None
            and self.best_x is not None
            and self.best <= self.target
        ):
            raise _Hit("target_reached")

    def objective_proxy(self, x):
        self._check()
        point = np.array(x, dtype=float, copy=True)
        try:
            raw = self.objective(point.copy())
            if not isinstance(raw, (int, float, np.integer, np.floating)):
                raise TypeError("objective must return one real scalar")
            value = float(raw)
        except ArithmeticError:
            value = math.inf
        self._record(point[None, :], np.array([value], dtype=float))
        return value

    def batch_proxy(self, points):
        array = np.asarray(points, dtype=float)
        if array.ndim != 2 or len(array) == 0:
            raise ValueError("batch points must be a nonempty matrix")
        self._check()
        if self.n + len(array) > self.limit:
            raise RuntimeError("solver attempted to exceed the global ceiling")
        copy = array.copy()
        raw = np.asarray(self.batch(copy))
        if raw.shape != (len(array),) or np.iscomplexobj(raw):
            raise ValueError("batch must return one real scalar per row")
        scores = raw.astype(float, copy=True)
        self._record(array, scores)
        return scores

    def evaluate_initial(self, points):
        array = np.asarray(points, dtype=float)
        if self.batch is not None:
            return self.batch_proxy(array)
        scores = np.empty(len(array), dtype=float)
        for i, row in enumerate(array):
            self._check()
            scores[i] = self.objective_proxy(row)
        return scores

    def elites(self):
        return [row for _, _, row in sorted(self._heap, key=lambda item: item[0], reverse=True)]


def _robust_scales(
    spec: DomainSpec,
    population: np.ndarray,
    incumbent: np.ndarray | None,
    *,
    pool: bool = False,
):
    scales = spec.scales.copy()
    pop = np.asarray(population, dtype=float)
    if pop.ndim == 2 and len(pop) >= 2:
        q25, q75 = np.nanpercentile(pop, (25.0, 75.0), axis=0)
        spread = np.maximum(0.0, (q75 - q25) / 1.349)
        good = np.isfinite(spread) & (spread > 0.0)
        scales[good] = np.maximum(scales[good], spread[good])
        if not spec.has_initial:
            q95 = np.nanpercentile(np.abs(pop), 95.0, axis=0)
            missing = np.array(
                [not item.bounded for item in spec.parameters], dtype=bool
            )
            good = missing & np.isfinite(q95) & (q95 > 0.0)
            scales[good] = np.maximum(scales[good], q95[good])
            if pool and np.ptp(spec.scales) == 0.0 and good.any():
                pooled = float(np.median(scales[good]))
                scales[good] = np.maximum(spec.scales[good], pooled)
            elif not pool:
                fully_unbounded = np.array(
                    [item.unbounded for item in spec.parameters], dtype=bool
                )
                active = fully_unbounded
                if active.any():
                    support = float(np.nanmax(np.abs(pop[:, active])))
                    if math.isfinite(support) and support > 0.0:
                        scales[active] = np.maximum(scales[active], 0.1 * support)
    if incumbent is not None:
        center = np.asarray(incumbent, dtype=float)
        for j, item in enumerate(spec.parameters):
            if not item.bounded and not spec.has_initial:
                scales[j] = max(scales[j], abs(center[j]))
            if item.fixed:
                scales[j] = max(1.0, abs(center[j]))
    return np.maximum(scales, 1.0e-14)


def _finite_box(
    spec: DomainSpec,
    incumbent: np.ndarray,
    scale: np.ndarray,
    *,
    radius: float = 6.0,
    expansion: float = 1.0,
    center: np.ndarray | None = None,
):
    best = np.asarray(incumbent, dtype=float)
    origin = best if center is None else np.asarray(center, dtype=float)
    bounds = []
    for j, item in enumerate(spec.parameters):
        if item.fixed:
            lo = hi = float(item.lower)
        elif item.bounded:
            lo, hi = float(item.lower), float(item.upper)
        else:
            half = radius * expansion * float(scale[j])
            half = max(half, np.spacing(max(1.0, abs(origin[j]))) * 32.0)
            lo, hi = float(origin[j] - half), float(origin[j] + half)
            lo, hi = min(lo, float(best[j])), max(hi, float(best[j]))
            if item.has_lower:
                lo = float(item.lower)
                hi = max(hi, lo + max(half, float(scale[j])), float(best[j]))
            if item.has_upper:
                hi = float(item.upper)
                lo = min(lo, hi - max(half, float(scale[j])), float(best[j]))
            if item.integer:
                lo = math.ceil(lo)
                hi = math.floor(hi)
                if hi < lo:
                    value = float(round(best[j]))
                    lo = hi = value
        if lo > hi:
            raise RuntimeError("adaptive window became empty")
        bounds.append((lo, hi))
    return bounds


def _stage_budgets(remaining: int, iteration: int, success_streak: int) -> int:
    if remaining <= 0:
        return 0
    if iteration == 0:
        share = 0.08
        budget = max(1, int(remaining * share))
    elif success_streak > 0:
        share = min(0.55, 0.18 + 0.08 * min(success_streak, 5))
        budget = max(1, int(remaining * share))
    else:
        share = 0.12
        budget = max(1, int(remaining * share))
    minimum = 20_000
    if remaining >= minimum:
        budget = max(budget, min(minimum, remaining // 2))
    # Leave a useful refinement tranche unless this is already tiny.
    if remaining > 4096 and budget > remaining - 1024:
        budget = remaining - 1024
    return max(1, min(remaining, budget))


def _aggregate_details(
    *,
    name: str,
    limit: int,
    phases: list,
    charges: dict,
    best_at: int,
    scale: AdaptiveScale,
    restart: RestartController,
    domain_spec: DomainSpec,
    stage_summaries: list,
    native_details: dict | None,
):
    result = {
        "mode": name,
        "max_evaluations": limit,
        "phases": phases,
        "fe_by_stage": charges,
        "best_at": best_at,
        "adaptive_scale": scale.report(),
        "restart_count": restart.restart_count,
        "domain": {
            "lower_present": domain_spec.lower_present.tolist(),
            "upper_present": domain_spec.upper_present.tolist(),
            "has_initial": domain_spec.has_initial,
            "initial_zero": (
                []
                if domain_spec.initial is None
                else [float(v) == 0.0 for v in domain_spec.initial]
            ),
        },
        "domain_stages": stage_summaries,
    }
    if native_details:
        for key, value in native_details.items():
            result.setdefault(key, value)
        result["mode"] = name
    return result


def _delegate_finite(objective, spec, *, max_evaluations, **options):
    bounds = spec.finite_bounds_list()
    r = base.minimize(objective, bounds, max_evaluations=max_evaluations, **options)
    details = dict(r.details)
    details.update(
        mode=NAME,
        domain={
            "lower_present": spec.lower_present.tolist(),
            "upper_present": spec.upper_present.tolist(),
            "has_initial": spec.has_initial,
            "initial_zero": (
                []
                if spec.initial is None
                else [float(v) == 0.0 for v in spec.initial]
            ),
        },
        finite_passthrough=True,
        adaptive_scale={"values": spec.scales.tolist(), "success_rate": 0.0, "attempts": 0.0},
    )
    return replace(r, details=details)


def minimize(
    objective,
    bounds,
    *,
    max_evaluations=LIMIT,
    seed=None,
    x0=None,
    batch=None,
    patience=DEFAULT_PATIENCE,
    policy="adaptive",
    exploration=None,
    discount=0.90,
    beta=6.0,
    cost_exponent=0.0,
    integrality=None,
    binary=None,
    scale=None,
    constraint_tolerance=1.0e-7,
    enumeration_threshold=4096,
    least_squares=False,
    residual_search=False,
    on_decision=None,
    on_generation=None,
    cancel=None,
    target=None,
):
    """Minimize over finite, one-sided, or truly unbounded intervals.

    ``bounds`` contains ``None`` or an infinity for an absent side. The same
    callback accepts integer/binary/mixed/constraint models through optional
    type flags; continuous calls simply omit those flags.
    """
    limit = _check_budget(max_evaluations)
    if not callable(objective) or any(
        value is not None and not callable(value)
        for value in (batch, cancel, on_decision, on_generation)
    ):
        raise TypeError("objective and optional callbacks must be callable")
    patience = operator.index(patience)
    if patience < 1:
        raise ValueError("patience must be a positive integer")
    if policy not in ("adaptive", "uniform"):
        raise ValueError("policy must be adaptive or uniform")
    spec = _parse(bounds, x0, integrality, binary, scale)
    typed = integrality is not None or binary is not None or least_squares
    if exploration is None:
        exploration = 0.24 if typed else 0.30
    if not (
        1.0e-8 <= exploration <= 1.0
        and 0.0 < discount <= 1.0
        and 0.0 <= beta <= 80.0
        and 0.0 <= cost_exponent <= 1.0
    ):
        raise ValueError("invalid selection settings")
    if not spec.has_missing_bound:
        options = dict(
            seed=seed,
            x0=x0,
            batch=batch,
            patience=patience,
            policy=policy,
            exploration=exploration,
            discount=discount,
            beta=beta,
            cost_exponent=cost_exponent,
            on_decision=on_decision,
            on_generation=on_generation,
            cancel=cancel,
            target=target,
        )
        if typed:
            options.pop("cost_exponent", None)
            options.pop("batch", None)
            options.update(
                integrality=integrality,
                binary=binary,
                constraint_tolerance=constraint_tolerance,
                enumeration_threshold=enumeration_threshold,
                least_squares=least_squares,
            )
            r = base.minimize_typed(
                objective,
                spec.finite_bounds_list(),
                max_evaluations=limit,
                **options,
            )
            details = dict(r.details)
            details.update(
                mode=NAME,
                finite_passthrough=True,
                domain={
                    "lower_present": spec.lower_present.tolist(),
                    "upper_present": spec.upper_present.tolist(),
                    "has_initial": spec.has_initial,
                    "initial_zero": (
                        []
                        if spec.initial is None
                        else [float(v) == 0.0 for v in spec.initial]
                    ),
                },
            )
            return replace(r, details=details)
        return _delegate_finite(
            objective, spec, max_evaluations=limit, **options
        )
    if typed:
        return _minimize_typed_domain(
            objective,
            spec,
            max_evaluations=limit,
            seed=seed,
            patience=patience,
            policy=policy,
            exploration=exploration,
            discount=discount,
            beta=beta,
            integrality=integrality,
            binary=binary,
            constraint_tolerance=constraint_tolerance,
            enumeration_threshold=enumeration_threshold,
            least_squares=least_squares,
            residual_search=residual_search,
            on_decision=on_decision,
            on_generation=on_generation,
            cancel=cancel,
            target=target,
        )
    return _minimize_continuous_domain(
        objective,
        spec,
        max_evaluations=limit,
        seed=seed,
        batch=batch,
        patience=patience,
        policy=policy,
        exploration=exploration,
        discount=discount,
        beta=beta,
        cost_exponent=cost_exponent,
        on_decision=on_decision,
        on_generation=on_generation,
        cancel=cancel,
        target=target,
    )


def _minimize_continuous_domain(
    objective,
    spec: DomainSpec,
    *,
    max_evaluations,
    seed,
    batch,
    patience,
    policy,
    exploration,
    discount,
    beta,
    cost_exponent,
    on_decision,
    on_generation,
    cancel,
    target,
):
    seed_rng = np.random.default_rng(seed)
    stage_seeds = seed_rng.integers(0, 2**62, size=12)
    rng = np.random.default_rng(seed)
    controller_rng = np.random.default_rng(int(stage_seeds[-1]))
    tracker = _ContinuousTracker(
        objective=objective,
        batch=batch,
        limit=max_evaluations,
        cancel=cancel,
        target=target,
    )
    d = spec.dimension
    n0 = min(
        max(192, 32 * d),
        max(1, max_evaluations // 50),
    )
    initial = sample_domain(spec, n0, rng, profile="balanced")
    initial_parts = [initial]
    phases = []
    charges = {}
    stage_summaries = []
    termination = "schedule_complete"
    try:
        score_parts = [tracker.evaluate_initial(initial)]
        while tracker.best_x is None and tracker.n < max_evaluations:
            more = min(
                max_evaluations - tracker.n,
                max(64, min(4 * d, max_evaluations - tracker.n)),
            )
            extra = sample_domain(spec, more, rng, profile="balanced")
            initial_parts.append(extra)
            score_parts.append(tracker.evaluate_initial(extra))
        initial = np.vstack(initial_parts)
        scores = np.concatenate(score_parts)
        phases.append(
            {
                "name": "initial_domain",
                "fe": tracker.n,
                "total": tracker.n,
                "complete": True,
                "fun": None if tracker.best_x is None else tracker.best,
            }
        )
        charges["initial_domain"] = tracker.n
        if tracker.n >= max_evaluations:
            termination = "evaluation_limit"
        elif tracker.best_x is None:
            termination = "no_finite_value"
        else:
            initial_ranges = _robust_scales(
                spec,
                initial[: charges["initial_domain"]],
                tracker.best_x,
            )
            # A few cheap physical-coordinate BFGS attempts close the gap on
            # smooth problems while leaving global exploration to later stages.
            local_total = min(
                max(0, max_evaluations - tracker.n) // 8,
                max(4000, 1000 * d),
            )
            ranking = np.argsort(
                np.where(np.isfinite(scores), scores, np.inf), kind="stable"
            )
            starts = []
            for index in ranking:
                if not np.isfinite(scores[index]):
                    break
                if all(
                    np.linalg.norm(
                        (initial[index] - initial[other])
                        / np.maximum(initial_ranges, 1.0e-300)
                    )
                    > 0.25
                    for other in starts
                ):
                    starts.append(int(index))
                if len(starts) >= 3:
                    break
            local_results = []
            before_local = tracker.n
            local_complete = False
            try:
                share = local_total // max(1, len(starts))
                for index in starts:
                    if share <= 0 or tracker.n >= max_evaluations:
                        break
                    outcome = bfgs_polish(
                        tracker.evaluate_initial,
                        initial[index],
                        float(scores[index]),
                        spec,
                        budget=share,
                        rng=controller_rng,
                    )
                    local_results.append(
                        {
                            "fun": outcome["fun"],
                            "used": outcome["used"],
                            "iterations": outcome["iterations"],
                            "status": outcome["status"],
                        }
                    )
                local_complete = True
            finally:
                local_used = tracker.n - before_local
                if local_used:
                    phases.append(
                        {
                            "name": "physical_bfgs",
                            "fe": local_used,
                            "total": tracker.n,
                            "complete": local_complete,
                            "fun": None if tracker.best_x is None else tracker.best,
                        }
                    )
                    charges["physical_bfgs"] = local_used
            adaptive = AdaptiveScale(initial_ranges)
            restart = RestartController(adaptive, patience=patience)
            success_streak = 0
            iteration = 0
            last_stage_result = None
            generations = 0
            radius_multiplier = 12.0
            same_window_retries = 0
            initial_origin = (
                spec.initial_vector.copy()
                if spec.has_initial
                else np.zeros(d, dtype=float)
            )
            while tracker.n < max_evaluations and iteration < 8:
                remaining = max_evaluations - tracker.n
                stage_budget = _stage_budgets(remaining, iteration, success_streak)
                if stage_budget <= 0:
                    break
                before_value = tracker.best
                before_x = tracker.best_x.copy()
                before_n = tracker.n
                expansion = 1.0 if iteration == 0 else restart.expansion
                bounds = _finite_box(
                    spec,
                    tracker.best_x,
                    adaptive.values,
                    radius=radius_multiplier,
                    expansion=expansion,
                    center=initial_origin if iteration == 0 else None,
                )
                stage_seed = int(stage_seeds[iteration])
                callback_offset = tracker.n

                def shifted(callback):
                    if callback is None:
                        return None

                    def forward(event):
                        message = dict(event)
                        if "fe" in message:
                            message["fe"] += callback_offset
                        if "total" in message:
                            message["total"] += callback_offset
                        callback(message)

                    return forward

                def stage_cancel():
                    if cancel is not None and cancel():
                        return True
                    return tracker.n >= max_evaluations

                result = base.minimize(
                    tracker.objective_proxy,
                    bounds,
                    max_evaluations=stage_budget,
                    seed=stage_seed,
                    x0=np.clip(tracker.best_x, np.array(bounds)[:, 0], np.array(bounds)[:, 1]),
                    batch=tracker.batch_proxy if batch is not None else None,
                    patience=patience,
                    policy=policy,
                    exploration=exploration,
                    discount=discount,
                    beta=beta,
                    cost_exponent=cost_exponent,
                    on_decision=shifted(on_decision),
                    on_generation=shifted(on_generation),
                    cancel=stage_cancel,
                    target=target,
                )
                used = tracker.n - before_n
                if used != result.nfev:
                    raise RuntimeError("stage callback count disagrees with core result")
                last_stage_result = result
                generations += result.generations
                stage_summaries.append(
                    {
                        "index": iteration,
                        "fe": used,
                        "fun": result.fun,
                        "termination": result.termination,
                        "bounds": [(float(a), float(b)) for a, b in bounds],
                    }
                )
                name = f"domain_stage_{iteration + 1}"
                for inner in result.details.get("phases", ()):
                    item = dict(inner)
                    item["name"] = f"{name}:{item.get('name', 'phase')}"
                    if "total" in item:
                        item["total"] = before_n + int(item["total"])
                    phases.append(item)
                stage_charges = result.details.get("fe_by_stage", {})
                for key, count in stage_charges.items():
                    label = f"{name}:{key}"
                    charges[label] = charges.get(label, 0) + int(count)
                improved = tracker.best < before_value
                displacement = (
                    np.abs(tracker.best_x - before_x)
                    if tracker.best_x is not None
                    else np.zeros(d)
                )
                recent = np.asarray(tracker.recent, dtype=float)
                box_low = np.asarray([pair[0] for pair in bounds], dtype=float)
                box_high = np.asarray([pair[1] for pair in bounds], dtype=float)
                box_width = box_high - box_low
                at_low = tracker.best_x - box_low <= 0.02 * np.maximum(
                    box_width, np.spacing(np.abs(box_low))
                )
                at_high = box_high - tracker.best_x <= 0.02 * np.maximum(
                    box_width, np.spacing(np.abs(box_high))
                )
                missing_edges = []
                for j, item in enumerate(spec.parameters):
                    if item.bounded or item.fixed:
                        missing_edges.append(False)
                        continue
                    missing_edge = (
                        (at_low[j] or at_high[j])
                        if item.unbounded
                        else (at_high[j] if item.has_lower else at_low[j])
                    )
                    missing_edges.append(bool(missing_edge))
                truncated_stage = (
                    result.termination == "evaluation_limit"
                    and tracker.n < max_evaluations
                )
                retry_same_window = truncated_stage or (
                    improved
                    and result.termination == "schedule_complete"
                    and not any(missing_edges)
                    and same_window_retries < 1
                )
                if retry_same_window:
                    if not truncated_stage:
                        same_window_retries += 1
                    adaptive.update(
                        None,
                        incumbent=tracker.best_x,
                        displacement=displacement,
                        success=improved,
                    )
                    restart.note(improved)
                    radius_multiplier = 12.0
                    boundary_factor = 32.0 if truncated_stage else 1.0
                    for j, missing_edge in enumerate(missing_edges):
                        if missing_edge:
                            magnitude = max(1.0, abs(float(tracker.best_x[j])))
                            adaptive.values[j] = min(
                                adaptive.ceiling * magnitude,
                                adaptive.values[j] * boundary_factor,
                            )
                else:
                    same_window_retries = 0
                    adaptive.update(
                        recent if len(recent) >= 2 else None,
                        incumbent=tracker.best_x,
                        displacement=displacement if improved else None,
                        success=improved,
                        recalibrate=improved,
                    )
                    restart.note(improved)
                    radius_multiplier = 6.0
                    for j, missing_edge in enumerate(missing_edges):
                        if missing_edge:
                            magnitude = max(1.0, abs(float(tracker.best_x[j])))
                            adaptive.values[j] = min(
                                adaptive.ceiling * magnitude,
                                adaptive.values[j] * 32.0,
                            )
                success_streak = success_streak + 1 if improved else 0
                iteration += 1
                if result.termination == "target_reached":
                    termination = "target_reached"
                    break
                if result.termination == "cancelled":
                    termination = "cancelled"
                    break
                if (
                    not retry_same_window
                    and (not improved or result.termination == "schedule_complete")
                    and tracker.n < max_evaluations
                    and iteration < 8
                ):
                    restart.expand_for_stall()
                    probe_budget = min(
                        max_evaluations - tracker.n,
                        max(16, min(4 * d, (max_evaluations - tracker.n) // 12)),
                    )
                    if probe_budget > 0:
                        probe_points = restart.restart(
                            spec,
                            tracker.best_x,
                            probe_budget,
                            controller_rng,
                            global_fraction=min(0.70, 0.35 + 0.1 * (iteration - 1)),
                        )
                        before_probe = tracker.best
                        before_probe_x = tracker.best_x.copy()
                        try:
                            probe_scores = tracker.evaluate_initial(probe_points)
                            finite = np.isfinite(probe_scores)
                            if finite.any():
                                k = int(np.argmin(np.where(finite, probe_scores, np.inf)))
                                good_population = probe_points[np.argsort(np.where(
                                    finite, probe_scores, np.inf
                                ), kind="stable")[: min(len(probe_points), max(8, 4 * d))]]
                                adaptive.update(
                                    good_population if len(good_population) >= 2 else None,
                                    incumbent=tracker.best_x,
                                    displacement=(
                                        np.abs(tracker.best_x - before_probe_x)
                                        if before_probe < tracker.best
                                        else None
                                    ),
                                    success=tracker.best < before_probe,
                                    recalibrate=tracker.best < before_probe,
                                )
                        except _Hit as stop:
                            termination = stop.reason
                            break
                        finally:
                            probe_used = tracker.n - before_n - used
                            if probe_used:
                                phases.append(
                                    {
                                        "name": f"restart_probe_{iteration}",
                                        "fe": probe_used,
                                        "total": tracker.n,
                                        "complete": True,
                                        "fun": (
                                            None
                                            if tracker.best_x is None
                                            else tracker.best
                                        ),
                                    }
                                )
                                charges[f"restart_probe_{iteration}"] = probe_used
                        restart.note(tracker.best < before_probe)
                if result.termination == "schedule_complete":
                    termination = "schedule_complete"
                elif tracker.n >= max_evaluations:
                    termination = "evaluation_limit"
            if tracker.n >= max_evaluations:
                termination = "evaluation_limit"
            elif target is not None and tracker.best_x is not None and tracker.best <= target:
                termination = "target_reached"
            elif cancel is not None and cancel():
                termination = "cancelled"
            elif last_stage_result is not None and last_stage_result.termination == "stagnation":
                termination = "stagnation"
    except _Hit as stop:
        termination = stop.reason
        missing = tracker.n - sum(charges.values())
        if missing:
            phases.append(
                {
                    "name": "interrupted",
                    "fe": missing,
                    "total": tracker.n,
                    "complete": False,
                    "fun": None if tracker.best_x is None else tracker.best,
                }
            )
            charges["interrupted"] = missing
    if tracker.best_x is None and termination != "cancelled":
        termination = "no_finite_value"
    base_result = (
        last_stage_result
        if "last_stage_result" in locals() and last_stage_result is not None
        else None
    )
    details = _aggregate_details(
        name=NAME,
        limit=max_evaluations,
        phases=phases,
        charges=charges,
        best_at=tracker.best_at,
        scale=locals().get("adaptive", AdaptiveScale(spec.scales)),
        restart=locals().get("restart", RestartController(AdaptiveScale(spec.scales), patience=patience)),
        domain_spec=spec,
        stage_summaries=stage_summaries,
        native_details=base_result.details if base_result is not None else None,
    )
    details["local_polish"] = locals().get("local_results", [])
    details.update(
        invalid=tracker.invalid,
        best_at=tracker.best_at,
        final_stale=(base_result.details.get("final_stale", 0) if base_result else 0),
        de_generations=(base_result.details.get("de_generations", 0) if base_result else 0),
    )
    if tracker.n != sum(charges.values()) or tracker.n != sum(p["fe"] for p in phases):
        raise RuntimeError("inconsistent domain evaluation accounting")
    template = base.w.Result(
        x=None,
        fun=math.inf,
        nfev=0,
        local_evaluations=0,
        generations=locals().get("generations", 0),
        termination=termination,
        invalid=0,
        details={},
    )
    if base_result is not None:
        template = replace(
            template,
            local_evaluations=base_result.local_evaluations,
            generations=locals().get("generations", base_result.generations),
        )
    return replace(
        template,
        x=None if tracker.best_x is None else tracker.best_x.copy(),
        fun=tracker.best,
        nfev=tracker.n,
        local_evaluations=(base_result.local_evaluations if base_result else 0),
        generations=locals().get("generations", template.generations),
        termination=termination,
        invalid=tracker.invalid,
        details=details,
    )


def _typed_candidate(raw, least_squares, tol, shape):
    residual = None
    if least_squares:
        residual = np.asarray(raw, dtype=float)
        if residual.ndim != 1 or not len(residual) or np.iscomplexobj(residual):
            raise ValueError("residual model must return a nonempty real vector")
        g = np.empty(0, dtype=float)
        h = np.empty(0, dtype=float)
        fun = float(residual @ residual)
    elif isinstance(raw, tuple):
        fun, g, h = raw
        fun = float(fun)
        g = np.asarray(g, dtype=float).reshape(-1)
        h = np.asarray(h, dtype=float).reshape(-1)
    else:
        fun, g, h = float(raw), np.empty(0), np.empty(0)
    current = (len(g), len(h), 0 if residual is None else len(residual))
    if shape[0] is None:
        shape[0] = current
    elif shape[0] != current:
        raise ValueError("callback dimensions changed")
    if not (math.isfinite(fun) and np.isfinite(g).all() and np.isfinite(h).all()):
        raise ArithmeticError
    if len(g) or len(h):
        violation = max(0.0, float(g.max(initial=0.0)), float(np.abs(h).max(initial=0.0)))
        excess = float(
            np.maximum(0.0, g - tol).sum()
            + np.maximum(0.0, np.abs(h) - tol).sum()
        )
    else:
        violation = excess = 0.0
    return fun, g, h, residual, float(violation), excess


def _minimize_typed_domain(
    objective,
    spec: DomainSpec,
    *,
    max_evaluations,
    seed,
    patience,
    policy,
    exploration,
    discount,
    beta,
    integrality,
    binary,
    constraint_tolerance,
    enumeration_threshold,
    least_squares,
    residual_search,
    on_decision,
    on_generation,
    cancel,
    target,
):
    seed_rng = np.random.default_rng(seed)
    stage_seeds = seed_rng.integers(0, 2**62, size=12)
    rng = np.random.default_rng(seed)
    d = spec.dimension
    n0 = min(
        max(192, 32 * d),
        max(1, max_evaluations // 50),
    )
    search = None
    # A resumed typed portfolio already has a physical search window.
    # Use it once, then allow the normal missing-bound expansion to continue.
    resumed = None
    if __package__ == "mathparam.solvers.adaptive_domain_core":
        from ...fit_population import current
        transfer = current()
        if transfer is not None and transfer.pending("mpde"):
            resumed = transfer.payload
    if resumed is not None:
        initial = resumed["population"][:1].copy()
    elif (residual_search and least_squares and not spec.integer.any()
            and not spec.fixed.any() and max_evaluations >= 64 * (d + 1)):
        if __package__:
            from .residual_search import ResidualSearch
        else:
            from residual_search import ResidualSearch
        search = ResidualSearch(spec, seed)
        neutral = DomainSpec.from_bounds(spec.bounds_list(), scale=spec.scales)
        initial = sample_domain(neutral, n0, rng, profile="balanced")
        if spec.has_initial:
            initial[0] = spec.initial_vector
        initial = np.vstack((initial, search.design))
    else:
        initial = sample_domain(spec, n0, rng, profile="balanced")
    used = invalid = 0
    shape = [None]
    best = None
    best_at = 0
    history = []
    phases = []
    windows = []
    charges = {"initial_domain": 0}

    def observe(point, stage):
        nonlocal used, invalid, best, best_at
        used += 1
        charges[stage] = charges.get(stage, 0) + 1
        try:
            raw = objective(point.copy())
            fun, g, h, residual, violation, excess = _typed_candidate(
                raw, least_squares, constraint_tolerance, shape
            )
        except ArithmeticError:
            invalid += 1
            return None
        candidate = dict(
            x=np.array(point, dtype=float, copy=True),
            fun=fun,
            g=g,
            h=h,
            residual=residual,
            violation=violation,
            excess=excess,
        )
        key = (excess, fun)
        if best is None or key < (best["excess"], best["fun"]):
            best = candidate
            best_at = used
            history.append((used, fun, violation))
        return candidate

    termination = "schedule_complete"
    try:
        initial_parts = [initial]
        while True:
            for index, row in enumerate(initial_parts[-1]):
                if used >= max_evaluations:
                    termination = "evaluation_limit"
                    break
                if cancel is not None and cancel():
                    termination = "cancelled"
                    break
                candidate = observe(row, "initial_domain")
                if search is not None and initial_parts[-1] is initial:
                    search.remember(row, candidate, compact=index >= n0)
                if (
                    candidate is not None
                    and candidate["excess"] == 0.0
                    and target is not None
                    and candidate["fun"] <= target
                ):
                    termination = "target_reached"
                    break
            if (
                termination != "schedule_complete"
                or best is not None
                or used >= max_evaluations
            ):
                break
            more = min(
                max_evaluations - used,
                max(64, min(4 * d, max_evaluations - used)),
            )
            initial_parts.append(sample_domain(neutral if search is not None else spec,
                                               more, rng, profile="balanced"))
        initial = np.vstack(initial_parts)
        phases.append(
            {
                "stage": "initial_domain",
                "nfev": charges["initial_domain"],
                "generation": 0,
                "termination": "initial",
                "fun": None if best is None else best["fun"],
                "feasible": bool(best is not None and best["excess"] == 0.0),
            }
        )
        if termination == "schedule_complete" and best is not None and used < max_evaluations:
            initial_vectors = initial[: charges["initial_domain"]]
            generations = local_evaluations = cache_hits = restarts_total = 0
            if search is not None:
                def poll():
                    if cancel is not None and cancel():
                        raise _Hit("cancelled")
                    if used >= max_evaluations:
                        raise _Hit("evaluation_limit")

                def probe(point, stage):
                    candidate = observe(point, stage)
                    if candidate is not None and target is not None and candidate["fun"] <= target:
                        raise _Hit("target_reached")
                    return candidate

                search_reason = "schedule_complete"
                try:
                    search.run(probe, poll, best, max_evaluations - used)
                except _Hit as stop:
                    search_reason = stop.reason
                    raise
                finally:
                    local_evaluations = charges.get("residual_local", 0)
                    cache_hits = search.hits
                    # Direction probes and local solves alternate. Keep their
                    # separate charges and a single chronological phase.
                    phases.append(dict(stage="residual_search", nfev=search.used, generation=0,
                                       termination=search_reason, fun=best["fun"], feasible=True))
                initial_vectors = search.design
            scales = _robust_scales(spec, initial_vectors, best["x"], pool=True)
            adaptive = AdaptiveScale(scales)
            restart = RestartController(adaptive, patience=patience)
            streak = iteration = 0
            last_result = None
            initial_origin = (
                best["x"].copy() if search is not None else
                spec.initial_vector.copy() if spec.has_initial else np.zeros(d, dtype=float)
            )
            previous_improved = False
            while used < max_evaluations and iteration < 8:
                stage_budget = _stage_budgets(
                    max_evaluations - used, iteration, streak
                )
                if stage_budget <= 0:
                    break
                before_key = (best["excess"], best["fun"]) if best else (math.inf, math.inf)
                before_x = best["x"].copy()
                bounds = _finite_box(
                    spec,
                    best["x"],
                    adaptive.values,
                    radius=12.0 if iteration == 0 else 6.0,
                    expansion=1.0 if iteration == 0 else restart.expansion,
                    center=initial_origin if iteration == 0 else None,
                )
                stage_seed = int(stage_seeds[iteration])
                if resumed is not None and iteration == 0:
                    bounds = resumed["bounds"]
                    stage_budget = min(max_evaluations - used, max(stage_budget, len(resumed["population"])))
                stage_x0 = (
                    np.clip(best["x"], np.array(bounds)[:, 0], np.array(bounds)[:, 1])
                    if (
                        iteration > 0
                        and previous_improved
                        and best["excess"] == 0.0
                    )
                    else None
                )
                typed_kwargs = dict(
                    integrality=integrality,
                    binary=binary,
                    x0=stage_x0,
                    constraint_tolerance=constraint_tolerance,
                    patience=patience,
                    seed=stage_seed,
                    population_size=None,
                    policy=policy,
                    exploration=exploration,
                    discount=discount,
                    beta=beta,
                    enumeration_threshold=enumeration_threshold,
                    target=target,
                    cancel=cancel,
                    history=False,
                    least_squares=least_squares,
                    on_generation=on_generation,
                    on_decision=on_decision,
                )
                result = base.minimize_typed(
                    objective,
                    bounds,
                    max_evaluations=stage_budget,
                    **typed_kwargs,
                )
                last_result = result
                windows.append(dict(
                    index=iteration, fe=int(result.nfev), generations=int(result.generations),
                    final_stale=int(result.details.get("final_stale", 0)),
                    termination=result.termination,
                    fun=float(result.fun) if math.isfinite(result.fun) else None,
                ))
                used += result.nfev
                invalid += result.invalid
                generations += result.generations
                local_evaluations += result.local_evaluations
                cache_hits += result.cache_hits
                restarts_total += result.restarts
                stage_key = (
                    (0.0 if result.feasible else math.inf),
                    result.fun,
                )
                # Compare with the raw excess computed from returned residuals.
                g = np.asarray(result.inequalities, dtype=float)
                h = np.asarray(result.equalities, dtype=float)
                excess = float(
                    np.maximum(0.0, g - constraint_tolerance).sum()
                    + np.maximum(0.0, np.abs(h) - constraint_tolerance).sum()
                )
                stage_key = (excess, result.fun if math.isfinite(result.fun) else math.inf)
                improved = stage_key < before_key
                if result.x is not None and improved:
                    best = dict(
                        x=np.array(result.x, copy=True),
                        fun=result.fun,
                        g=g.copy(),
                        h=h.copy(),
                        residual=(
                            None
                            if result.residual is None
                            else np.array(result.residual, copy=True)
                        ),
                        violation=result.max_violation,
                        excess=excess,
                    )
                    best_at = used - result.nfev + result.details.get("best_at", result.nfev)
                    history.append((best_at, result.fun, result.max_violation))
                phases.extend(result.details.get("phases", ()))
                for key, count in result.details.get("fe_by_stage", {}).items():
                    charges[key] = charges.get(key, 0) + int(count)
                displacement = (
                    np.abs(best["x"] - before_x) if improved else None
                )
                adaptive.update(
                    None,
                    incumbent=best["x"],
                    displacement=displacement,
                    success=improved,
                    recalibrate=improved,
                )
                restart.note(improved)
                low = np.asarray([pair[0] for pair in bounds], dtype=float)
                high = np.asarray([pair[1] for pair in bounds], dtype=float)
                width = high - low
                at_low = best["x"] - low <= 0.02 * np.maximum(
                    width, np.spacing(np.abs(low))
                )
                at_high = high - best["x"] <= 0.02 * np.maximum(
                    width, np.spacing(np.abs(high))
                )
                for j, item in enumerate(spec.parameters):
                    if item.bounded or item.fixed:
                        continue
                    missing_edge = (
                        (at_low[j] or at_high[j])
                        if item.unbounded
                        else (at_high[j] if item.has_lower else at_low[j])
                    )
                    if missing_edge:
                        magnitude = max(1.0, abs(float(best["x"][j])))
                        adaptive.values[j] = min(
                            adaptive.ceiling * magnitude,
                            adaptive.values[j] * 32.0,
                        )
                streak = streak + 1 if improved else 0
                previous_improved = improved
                iteration += 1
                if result.termination in ("target_reached", "cancelled"):
                    termination = result.termination
                    break
                if (
                    (not improved or result.termination == "schedule_complete")
                    and used < max_evaluations
                    and iteration < 8
                ):
                    restart.expand_for_stall()
                if used >= max_evaluations:
                    termination = "evaluation_limit"
                    break
            if used >= max_evaluations:
                termination = "evaluation_limit"
            elif (
                best is not None
                and best["excess"] == 0.0
                and target is not None
                and best["fun"] <= target
            ):
                termination = "target_reached"
            elif cancel is not None and cancel():
                termination = "cancelled"
            elif last_result is not None and last_result.termination == "stagnation":
                termination = "stagnation"
    except _Hit as stop:
        termination = stop.reason
    if best is None and termination != "cancelled":
        termination = "no_finite_value"
    if __package__:
        from .mixed_portfolio import Result as TypedResult
    else:
        from mixed_portfolio import Result as TypedResult

    feasible = bool(best is not None and best["excess"] == 0.0)
    details = dict(
        mode=NAME,
        max_evaluations=max_evaluations,
        phases=phases,
        fe_by_stage=charges,
        best_at=best_at,
        final_stale=windows[-1]["final_stale"] if windows else 0,
        domain_stages=windows,
        policy=policy,
        branch="domain_adaptive_wid",
        policy_runs=iteration if best is not None and "iteration" in locals() else 0,
        operators={},
        finite_domain_size=None,
        all_points_visited=False,
        complete_finite_check=False,
        budget_interrupted=(termination == "evaluation_limit"),
        domain={
            "lower_present": spec.lower_present.tolist(),
            "upper_present": spec.upper_present.tolist(),
            "has_initial": spec.has_initial,
            "initial_zero": (
                []
                if spec.initial is None
                else [float(v) == 0.0 for v in spec.initial]
            ),
        },
        adaptive_scale=(
            adaptive.report()
            if "adaptive" in locals()
            else {"values": spec.scales.tolist(), "success_rate": 0.0, "attempts": 0.0}
        ),
    )
    if search is not None:
        details["residual_search"] = search.report()
    if used != sum(charges.values()) or used != sum(p["nfev"] for p in phases):
        raise RuntimeError("inconsistent typed domain evaluation accounting")
    return TypedResult(
        x=None if best is None else best["x"],
        fun=math.inf if best is None else best["fun"],
        feasible=feasible,
        max_violation=math.inf if best is None else best["violation"],
        inequalities=() if best is None else tuple(map(float, best["g"])),
        equalities=() if best is None else tuple(map(float, best["h"])),
        termination=termination,
        nfev=used,
        generations=locals().get("generations", 0),
        local_evaluations=locals().get("local_evaluations", 0),
        restarts=(
            locals().get("restarts_total", 0)
            + (restart.restart_count if "restart" in locals() else 0)
        ),
        invalid=invalid,
        cache_hits=locals().get("cache_hits", 0),
        history=tuple(history),
        residual=None if best is None else best["residual"],
        details=details,
    )


def minimize_typed(
    objective,
    bounds,
    *,
    max_evaluations=LIMIT,
    **options,
):
    """Typed alias with the same missing-bound capabilities as ``minimize``."""
    if "integrality" not in options and "binary" not in options:
        options["integrality"] = [False] * len(bounds)
    return minimize(objective, bounds, max_evaluations=max_evaluations, **options)
