"""Metered multistart refinement for continuous residuals on open domains.

The callback owns the incumbent and the evaluation count. Linearized scores
only order starts. They can never replace an observed residual or satisfy a
target. This module has no access to a model, formula or observation table.
"""
from __future__ import annotations

from collections import OrderedDict
from typing import NamedTuple

import numpy as np

if __package__:
    from .residual_polish import polish_residual
    from .search_domain.initialize import _halton_uniform
else:
    from residual_polish import polish_residual
    from search_domain.initialize import _halton_uniform


class _Forecast(NamedTuple):
    score: float
    point: dict
    adjusted: np.ndarray
    residual: np.ndarray


def _distinct_first(candidates):
    """Defer equivalent residual forecasts, without merging physical points."""
    distinct, deferred = [], []
    tolerance = np.sqrt(np.finfo(float).eps)
    score_gap = 2 * np.sqrt(tolerance)
    for item in candidates:
        for other in distinct:
            # The reverse triangle inequality cheaply excludes different norms.
            if abs(item.score - other.score) > score_gap * item.score:
                continue
            difference = item.residual - other.residual
            with np.errstate(over="ignore"):
                distance = float(difference @ difference)
            if distance <= tolerance * item.score:
                deferred.append(item)
                break
        else:
            distinct.append(item)
    return distinct + deferred


class _Sensitivity:
    """Measure shape changes of other residual columns along one scan axis."""

    def __init__(self, dimension):
        self.reference = {}
        self.turn = np.zeros(dimension)
        self.count = np.zeros(dimension)

    def add(self, k, delta, residual_norm):
        length = np.linalg.norm(delta)
        if not np.isfinite(length) or length <= np.sqrt(np.finfo(float).eps) * residual_norm:
            return
        unit = delta / length
        if k not in self.reference:
            self.reference[k] = unit
            return
        # Mean squared sine ignores sign reversals and rescaling. A large
        # component orthogonal to the reference makes a single tangent risky.
        cosine = float(unit @ self.reference[k])
        self.turn[k] += max(0., 1. - cosine * cosine)
        self.count[k] += 1

    def variation(self):
        return self.turn / np.maximum(self.count, 1)


class ResidualSearch:
    """Single-run search with a bounded cache of exact physical coordinates."""

    def __init__(self, spec, seed):
        self.d = d = spec.dimension
        self.lower, self.upper = spec.lower, spec.upper
        self.unit = spec.scales
        self.used = self.hits = self.starts = self.profiles = 0
        self.cache = OrderedDict()
        self.pilot = None
        self.alternatives = []
        self.incumbent = None

        # A compact design independent of x0. Different coordinate fractions
        # break exact symmetries which can make the initial Jacobian singular.
        # Bound the number of full vectors retained even for high-dimensional fits.
        u = _halton_uniform(min(3 * d + 6, 96), d + 1, np.random.default_rng(seed))
        scale = 2.0 ** (6 * u[:, -1:] - 4)
        fractions = (np.arange(d) + 0.5) / d
        offsets = np.vstack((fractions, -fractions, (2 * u[:, :-1] - 1) * scale))
        design = offsets * self.unit
        for j, item in enumerate(spec.parameters):
            if item.bounded:
                q = np.clip(0.5 + offsets[:, j] * 0.5, 0, 1)
                design[:, j] = (1 - q) * item.lower + q * item.upper
            elif item.has_lower and item.lower >= 0:
                design[:, j] = item.lower + abs(design[:, j])
            elif item.has_upper and item.upper <= 0:
                design[:, j] = item.upper - abs(design[:, j])
        design = np.clip(design, self.lower, self.upper)
        # One-sided projections can map opposite starts to the same vector.
        _, indices = np.unique(design, axis=0, return_index=True)
        self.design = design[np.sort(indices)]

    def remember(self, row, candidate, *, compact=False):
        key = tuple(row)
        if compact and candidate is not None:
            if len(self.alternatives) < 2:
                self.alternatives.append(candidate)
            if self.pilot is None or candidate["fun"] < self.pilot["fun"]:
                self.pilot = candidate
        self.cache[key] = candidate
        if len(self.cache) > min(4 * (self.d + 1), 128):
            self.cache.popitem(last=False)

    def _sample(self, row, stage):
        self.poll()
        if self.used >= self.limit or not np.isfinite(row).all():
            return None
        key = tuple(row)
        if key in self.cache:
            self.hits += 1
            candidate = self.cache[key]
        else:
            self.used += 1
            candidate = self.observe(row, stage)
            self.remember(row, candidate)
        if candidate is not None and candidate["fun"] < self.incumbent["fun"]:
            self.incumbent = candidate
        return candidate

    def _polish(self, start, quota):
        # A useful step may reach a temporary window face, particularly on
        # poorly scaled models. Recenter only after a measured improvement.
        end = min(self.limit, self.used + quota)
        hit_window = False
        while end - self.used > self.d:
            previous = self.incumbent
            bounds = self._window(start, end - self.used)
            if previous is self.incumbent or bounds is None:
                return False
            start = self.incumbent
            lo, hi = bounds
            x = start["x"]
            if not (np.any((x <= lo) & (lo > self.lower)) or np.any((x >= hi) & (hi < self.upper))):
                return False
            hit_window = True
        return hit_window

    def _window(self, start, quota):
        x = start["x"]
        scales = np.maximum(abs(x), self.unit)
        with np.errstate(over="ignore", invalid="ignore"):
            lo = np.maximum(self.lower, x - 4 * scales)
            hi = np.minimum(self.upper, x + 4 * scales)
            width = hi - lo
        if not np.isfinite(width).all() or np.any(width <= 0):
            return
        z = np.clip((x - lo) / width, 0, 1)

        def residual(proposal):
            # Preserve the exact values of unperturbed coordinates.
            trial = np.clip(x + (proposal - z) * width, lo, hi)
            point = self._sample(trial, "residual_local")
            return None if point is None else point["residual"]

        self.starts += 1
        polish_residual(residual, z, start["residual"], np.arange(self.d), quota)
        return lo, hi

    def _profile(self, x, axis, step, sensitivity=None):
        """Change one coordinate, then estimate how the others can compensate."""
        trial = x.copy()
        trial[axis] = np.clip(x[axis] + step, self.lower[axis], self.upper[axis])
        if trial[axis] == x[axis]:
            return None
        point = self._sample(trial, "residual_profile")
        if point is None:
            return None
        self.profiles += 1
        r = point["residual"]
        norm = np.sqrt(point["fun"])
        columns, axes, steps = [], [], []
        for k in range(self.d):
            if k == axis:
                continue
            h = 1e-6 * max(self.unit[k], abs(x[k]))
            p = trial.copy()
            p[k] = min(x[k] + h, self.upper[k])
            if p[k] == x[k]:
                p[k] = max(x[k] - h, self.lower[k])
            shifted = self._sample(p, "residual_profile")
            if shifted is not None:
                delta = shifted["residual"] - r
                if np.any(delta):
                    if sensitivity is not None:
                        sensitivity.add(k, delta, norm)
                    columns.append(delta)
                    axes.append(k)
                    steps.append(p[k] - x[k])
        if not columns:
            return _Forecast(point["fun"], point, trial, r)
        jac = np.column_stack(columns)
        try:
            correction = np.linalg.lstsq(jac, -r, rcond=1e-9)[0]
        except np.linalg.LinAlgError:
            return _Forecast(point["fun"], point, trial, r)
        with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
            adjusted = trial.copy()
            # Near-flat columns can demand enormous compensating moves.
            # Limit these to the physical window used for local refinement.
            radius = 4 * np.maximum(abs(x[axes]), self.unit[axes])
            adjusted[axes] += np.clip(correction * steps, -radius, radius)
            adjusted = np.clip(adjusted, self.lower, self.upper)
            forecast = r + jac @ ((adjusted[axes] - x[axes]) / steps)
            score = float(forecast @ forecast)
        if not np.isfinite(score) or score >= point["fun"]:
            return _Forecast(point["fun"], point, trial, r)
        return _Forecast(score, point, adjusted, forecast)

    def _corrected(self, forecast):
        candidate, adjusted = forecast.point, forecast.adjusted
        # Dampen overshooting forecasts before releasing the fixed coordinate.
        for _ in range(3):
            if np.array_equal(adjusted, candidate["x"]):
                break
            corrected = self._sample(adjusted, "residual_local")
            if corrected is not None and corrected["fun"] <= candidate["fun"]:
                return corrected
            adjusted = 0.5 * candidate["x"] + 0.5 * adjusted
        return candidate

    def _measure_axes(self, x, explore):
        """Reuse the paid finite differences from the coarse profiles."""
        count = min(16, self.limit // (8 * self.d * self.d))
        if not count:
            return []
        scales = np.maximum(self.unit, abs(x))
        varying = []
        radii = list(np.geomspace(0.25, 128, count))
        if count >= 4:
            radii.append(1024)
        for j in range(self.d):
            sensitivity = _Sensitivity(self.d)
            for radius in radii:
                for sign in (-1, 1):
                    explore(j, sign * radius * scales[j], sensitivity)
            change = sensitivity.variation()
            # Affected columns contain more energy across the reference
            # direction than along it. Do not count a scale or sign change.
            affected = set(np.flatnonzero(change > 0.5))
            if affected:
                varying.append((max(change), j, affected | {j}))
        return varying

    def _select_axes(self, anchor, candidate, scores, varying):
        """Prioritize separate groups of changing columns within one mesh budget."""
        x = anchor["x"]
        quota = min(24 * (self.d + 1), self.limit // 8)
        improving = scores.min() < anchor["fun"]
        # Linearization can miss a basin on a singular face. A changing
        # column warrants another pivot unless SSE is already at roundoff.
        if not improving and (not varying or anchor["fun"] <= self.resolution):
            return [], x
        axis = int(np.argmin(scores))
        # Share the mesh across groups with disjoint sensitivity columns.
        axes, covered = [], set()
        for _, j, group in sorted(varying, key=lambda item: -item[0]):
            if covered.isdisjoint(group):
                axes.append(j)
                covered.update(group)
        if improving and any(j == axis for _, j, _ in varying):
            trial = self._corrected(candidate)
            if trial["fun"] < anchor["fun"] and axis not in axes:
                axes.append(axis)
            if trial["fun"] >= anchor["fun"] or len(axes) > 1:
                self._polish(trial, quota)
            if self.incumbent["fun"] < anchor["fun"] and axis in axes:
                axes.remove(axis)
                axes.append(axis)
        elif axes and (min(scores[j] for j in axes) < anchor["fun"]
                       or self._corrected(candidate)["fun"] >= anchor["fun"]):
            # If the tangent and the variation favor unrelated directions,
            # build a second tangent without losing the original best.
            alternate = next((p for p in self.alternatives if p is not self.pilot), None)
            if alternate is not None:
                previous = self.incumbent
                self.incumbent = alternate
                self._polish(alternate, quota)
                x = self.incumbent["x"]
                self.incumbent = min(previous, self.incumbent, key=lambda p: p["fun"])
        return axes or [axis], x

    def _mesh_steps(self, axis, x, steps):
        origin = np.clip(0, self.lower[axis], self.upper[axis])
        if np.isfinite(self.lower[axis]) and np.isfinite(self.upper[axis]):
            for value in np.linspace(self.lower[axis], self.upper[axis], 2 * steps):
                yield value - x[axis]
        else:
            for k in range(1, 1 + steps):
                for sign in (-1, 1):
                    yield origin + sign * k * self.unit[axis] - x[axis]

    def _starts(self, anchor):
        size = self.d + 1
        x = anchor["x"]
        candidates = []
        scores = np.full(self.d, np.inf)

        def explore(axis, step, sensitivity=None):
            result = self._profile(x, axis, step, sensitivity)
            if result is not None:
                scores[axis] = min(scores[axis], result.score)
                candidates.append(result)
                candidates.sort(key=lambda entry: entry.score)
                del candidates[2 * size:]

        varying = self._measure_axes(x, explore)
        axes, x = self._select_axes(anchor, candidates[0], scores, varying) if candidates else ([], x)
        coarse = None
        steps = min(64, self.limit // (8 * self.d)) // max(1, len(axes))
        for index, axis in enumerate(axes):
            if self.incumbent["fun"] < anchor["fun"]:
                # Recalculate the remaining profiles at the measured winner.
                if candidates and candidates[0].score < self.incumbent["fun"]:
                    coarse = candidates[0]
                anchor = self.incumbent
                x = self.incumbent["x"]
                candidates.clear()
            for offset in self._mesh_steps(axis, x, steps):
                explore(axis, offset)
            if candidates and index + 1 < len(axes):
                self._polish(self._corrected(candidates[0]), min(24 * size, self.limit // 8))

        tested = [self._corrected(item) for item in _distinct_first(candidates)]
        if coarse is not None and coarse.score < self.incumbent["fun"]:
            # A stale prediction must never displace a measured better start.
            self._corrected(coarse)
        if scores.min() >= anchor["fun"]:
            # A saturated region may have no useful difference columns.
            tested[:0] = [p for p in self.alternatives if p is not self.pilot]
        if self.incumbent is not anchor and self.incumbent["fun"] < anchor["fun"]:
            tested.insert(1, self.incumbent)
        return tested

    def run(self, observe, poll, best, remaining):
        self.incumbent = self.pilot or best
        self.observe, self.poll = observe, poll
        self.resolution = np.finfo(float).eps * self.incumbent["fun"]
        size = self.d + 1
        # Keep at least one third for the original adaptive windows. A large
        # global cap must not turn a local stencil into a million-call sweep.
        self.limit = min(2 * remaining // 3, 512 * size)
        self._polish(self.incumbent, min(32 * size, self.limit // 5))
        tested = self._starts(self.incumbent)
        reserve = min(16 * size, self.limit // 8)
        if best["fun"] < self.incumbent["fun"]:
            tested.insert(1, best)
        visited = set()
        for candidate in tested:
            if self.limit - self.used <= reserve + self.d:
                break
            key = tuple(candidate["x"])
            if key in visited:
                continue
            visited.add(key)
            hit_window = self._polish(candidate, min(24 * size, self.limit - self.used - reserve))
            if hit_window:
                # Continue a descent truncated by our temporary box before
                # investing more observations in less promising starts.
                break
        self._polish(min(self.incumbent, best, key=lambda p: p["fun"]), self.limit - self.used)
        self.cache.clear()
        self.alternatives.clear()
        self.pilot = self.incumbent = None

    def report(self):
        return dict(nfev=self.used, starts=self.starts, profiles=self.profiles,
                    cache_hits=self.hits, design=len(self.design))
