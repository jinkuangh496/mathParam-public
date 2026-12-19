"""Physical-coordinate finite-difference BFGS for smooth local refinement."""
from __future__ import annotations

import numpy as np

from .repair import repair_population
from .spec import DomainSpec


def bfgs_polish(
    evaluate,
    x0,
    f0,
    spec: DomainSpec,
    *,
    budget: int,
    rng: np.random.Generator | None = None,
    max_iterations: int = 60,
):
    """Run budgeted BFGS with diagonal curvature initialization.

    ``evaluate`` accepts a nonempty matrix and returns one score per row.
    Its caller owns global accounting and may raise to stop on budget,
    cancellation, or a user threshold.
    """
    if isinstance(budget, bool) or not isinstance(budget, (int, np.integer)) or budget < 0:
        raise ValueError("budget must be a nonnegative integer")
    if not callable(evaluate):
        raise TypeError("evaluate must be callable")
    if rng is None:
        rng = np.random.default_rng()
    x = np.array(x0, dtype=float, copy=True)
    if x.shape != (spec.dimension,) or not np.isfinite(x).all():
        raise ValueError("x0 must be a finite vector matching the domain")
    value = float(f0)
    remaining = int(budget)
    used = 0
    iterations = 0
    active = np.array(
        [not item.fixed and not item.integer for item in spec.parameters],
        dtype=bool,
    )
    indices = np.flatnonzero(active)
    if not len(indices) or remaining <= 0:
        return dict(
            x=x,
            fun=value,
            used=used,
            iterations=iterations,
            status="unavailable",
        )

    def evaluate_rows(points):
        nonlocal remaining, used
        array = np.asarray(points, dtype=float)
        if array.ndim != 2 or array.shape[1] != spec.dimension or len(array) == 0:
            raise ValueError("evaluate expects a nonempty matrix")
        if len(array) > remaining:
            array = array[:remaining]
        if len(array) == 0:
            return None
        scores = np.asarray(evaluate(array), dtype=float)
        if scores.shape != (len(array),):
            raise ValueError("evaluate must return one score per row")
        remaining -= len(array)
        used += len(array)
        return array, scores

    def derivatives(point, base_value):
        step = 2.0e-6 * np.maximum(1.0, np.abs(point))
        trials = []
        effective = []
        for j in indices:
            item = spec.parameters[j]
            delta = float(step[j])
            if item.has_upper and point[j] + delta > item.upper:
                delta = -abs(delta)
            if item.has_lower and point[j] + delta < item.lower:
                delta = abs(delta)
            plus = point.copy()
            minus = point.copy()
            plus[j] += delta
            minus[j] -= delta
            # Reflect mild bound crossings rather than shrinking both probes
            # onto the same physical point.
            pair = repair_population(
                spec, np.vstack((plus, minus)), rng, mild_fraction=0.50
            )
            trials.extend(pair)
            effective.append(0.5 * (pair[0, j] - pair[1, j]))
        result = evaluate_rows(np.asarray(trials))
        if result is None:
            return None
        pair_points, scores = result
        if not np.isfinite(scores).all():
            return None
        fp = scores[0::2]
        fm = scores[1::2]
        denom = np.asarray(effective, dtype=float)
        if np.any(denom == 0.0) or not np.isfinite(denom).all():
            return None
        gradient = (fp - fm) / (2.0 * denom)
        curvature = (fp - 2.0 * base_value + fm) / (denom * denom)
        return gradient, curvature

    # A cheap one-pass logarithmic coordinate probe discovers useful step
    # magnitudes even when the current point is near zero and objective
    # changes would be lost in floating-point cancellation for tiny h.
    x_best, f_best = x.copy(), value
    coordinate_limit = min(remaining, max(0, budget // 2))
    per_axis = max(1, min(33, coordinate_limit // max(1, 2 * len(indices))))
    if coordinate_limit >= 2 * len(indices):
        exponents = np.linspace(-8.0, 8.0, per_axis)
        for j in indices:
            base = max(1.0, abs(float(x[j])))
            steps = base * (10.0 ** exponents)
            offsets = np.concatenate((-steps, steps))
            points = np.repeat(x[None, :], len(offsets), axis=0)
            points[:, j] += offsets
            points = repair_population(spec, points, rng, mild_fraction=0.50)
            result = evaluate_rows(points)
            if result is None:
                status = "budget"
                break
            points, scores = result
            finite = np.isfinite(scores)
            if not finite.any():
                continue
            winner = int(np.argmin(np.where(finite, scores, np.inf)))
            if scores[winner] < value:
                x, value = points[winner].copy(), float(scores[winner])
                if value < f_best:
                    x_best, f_best = x.copy(), value
        else:
            status = "iteration_limit"
    else:
        status = "budget"

    H = None
    previous_x = None
    previous_gradient = None
    for _ in range(max_iterations):
        if remaining < 2 * len(indices) + 3:
            status = "budget"
            break
        iterations += 1
        derived = derivatives(x, value)
        if derived is None:
            status = "nonfinite_derivative"
            break
        gradient, curvature = derived

        if H is None:
            floor = np.maximum(np.abs(curvature), 1.0e-8) * np.maximum(
                1.0, np.abs(gradient) / np.maximum(1.0, np.abs(x[indices]))
            )
            diagonal = 1.0 / np.maximum(np.abs(curvature), floor)
            H = np.diag(diagonal)
        else:
            s = x[indices] - previous_x
            y = gradient - previous_gradient
            sy = float(s @ y)
            if sy > 1.0e-12 * max(1.0, np.linalg.norm(s) * np.linalg.norm(y)):
                rho = 1.0 / sy
                eye = np.eye(len(indices))
                H = (
                    (eye - rho * np.outer(s, y))
                    @ H
                    @ (eye - rho * np.outer(y, s))
                    + rho * np.outer(s, s)
                )

        direction_active = -(H @ gradient)
        if (
            not np.isfinite(direction_active).all()
            or float(direction_active @ gradient) >= 0.0
        ):
            safe_curvature = np.maximum(np.abs(curvature), 1.0e-8)
            direction_active = -gradient / safe_curvature
            H = np.diag(1.0 / safe_curvature)
        if not np.isfinite(direction_active).all():
            status = "nonfinite_direction"
            break
        direction = np.zeros(spec.dimension, dtype=float)
        direction[indices] = direction_active
        # Positive curvature gets a wider trust range; nonconvex directions
        # stay within a conservative relative displacement.
        caps = np.where(
            curvature > 0.0,
            100.0 * np.maximum(1.0, np.abs(x[indices])),
            0.75 * np.maximum(1.0, np.abs(x[indices])),
        )
        factors = np.ones(len(indices))
        too_large = np.abs(direction_active) > caps
        factors[too_large] = caps[too_large] / np.abs(direction_active[too_large])
        direction[indices] *= factors

        alphas = np.array(
            [1.0, 0.5, 0.25, 0.125, 0.0625, 0.02, 0.005, 1.0e-3, 1.0e-4, 1.0e-5]
        )
        candidates = repair_population(
            spec,
            x[None, :] + alphas[:, None] * direction[None, :],
            rng,
            mild_fraction=0.50,
        )
        line = evaluate_rows(candidates)
        if line is None:
            status = "budget"
            break
        line_points, line_scores = line
        finite = np.isfinite(line_scores)
        if not finite.any():
            status = "nonfinite_line"
            break
        winner = int(np.argmin(np.where(finite, line_scores, np.inf)))
        new_value = float(line_scores[winner])
        if not (new_value < value - 1.0e-14 * max(1.0, abs(value))):
            status = "no_descent"
            break
        previous_x, previous_gradient = x[indices].copy(), gradient.copy()
        x, value = line_points[winner].copy(), new_value
        if value < f_best:
            x_best, f_best = x.copy(), value
        if remaining < 2 * len(indices) + 3:
            status = "budget"
            break
    return {
        "x": x_best,
        "fun": f_best,
        "used": used,
        "iterations": iterations,
        "status": status,
    }
