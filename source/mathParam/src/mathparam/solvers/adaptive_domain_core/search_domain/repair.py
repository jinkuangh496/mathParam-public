"""Adaptive repair and optional linear feasibility projection."""
from __future__ import annotations

import math

import numpy as np

from .initialize import sample_domain
from .spec import DomainSpec


def _reflect_interval(value: float, lower: float, upper: float) -> float:
    width = upper - lower
    if width <= 0.0:
        return lower
    phase = (value - lower) % (2.0 * width)
    if phase <= width:
        return lower + phase
    return upper - (phase - width)


def _clip_float(value: float) -> float:
    if math.isfinite(value):
        return value
    return math.copysign(np.finfo(float).max, value)


def repair_population(
    spec: DomainSpec,
    points: np.ndarray,
    rng: np.random.Generator | None = None,
    *,
    mild_fraction: float = 0.15,
    resample_bias: float = 0.5,
) -> np.ndarray:
    """Repair candidates using reflection first and resampling only if needed.

    Mild violations of an existing bound are reflected; severe violations
    are resampled. Missing sides are never treated as zero. Non-finite values
    are regenerated from the same domain sampler.
    """
    if not 0.0 <= mild_fraction <= 1.0:
        raise ValueError("mild_fraction must be in [0, 1]")
    if not 0.0 <= resample_bias <= 1.0:
        raise ValueError("resample_bias must be in [0, 1]")
    array = np.array(points, dtype=float, copy=True)
    if array.ndim != 2 or array.shape[1] != spec.dimension:
        raise ValueError("points must be a two-dimensional matrix matching the domain")
    if rng is None:
        rng = np.random.default_rng()
    n, d = array.shape
    fresh = sample_domain(spec, n, rng)
    for j, item in enumerate(spec.parameters):
        if item.fixed:
            array[:, j] = float(item.lower)
            continue
        bad = ~np.isfinite(array[:, j])
        if bad.any():
            array[bad, j] = fresh[bad, j]
        column = array[:, j]
        scale = item.scale
        if item.bounded:
            lo, hi = float(item.lower), float(item.upper)
            width = hi - lo
            below = column < lo
            above = column > hi
            mild_below = below & ((lo - column) <= mild_fraction * width)
            mild_above = above & ((column - hi) <= mild_fraction * width)
            severe = (below & ~mild_below) | (above & ~mild_above)
            column[mild_below | mild_above] = [
                _reflect_interval(v, lo, hi) for v in column[mild_below | mild_above]
            ]
            if severe.any():
                column[severe] = fresh[severe, j]
            if item.integer:
                column[:] = np.clip(np.rint(column), lo, hi)
            else:
                column[:] = np.clip(column, lo, hi)
        elif item.has_lower:
            lo = float(item.lower)
            below = column < lo
            mild = below & ((lo - column) <= mild_fraction * max(scale, abs(lo)))
            severe = below & ~mild
            if mild.any():
                reflected = lo + (lo - column[mild])
                folded = reflected <= np.finfo(float).max / 4.0
                indices = np.flatnonzero(mild)
                column[indices[folded]] = reflected[folded]
                severe[indices[~folded]] = True
            if severe.any():
                column[severe] = fresh[severe, j]
            if item.integer:
                column[:] = np.maximum(np.rint(column), math.ceil(lo))
            else:
                column[:] = np.maximum(column, lo)
        elif item.has_upper:
            hi = float(item.upper)
            above = column > hi
            mild = above & ((column - hi) <= mild_fraction * max(scale, abs(hi)))
            severe = above & ~mild
            if mild.any():
                reflected = hi - (column[mild] - hi)
                folded = reflected >= -np.finfo(float).max / 4.0
                indices = np.flatnonzero(mild)
                column[indices[folded]] = reflected[folded]
                severe[indices[~folded]] = True
            if severe.any():
                column[severe] = fresh[severe, j]
            if item.integer:
                column[:] = np.minimum(np.rint(column), math.floor(hi))
            else:
                column[:] = np.minimum(column, hi)
        else:
            # Truly unbounded coordinates are only guarded against overflow.
            column[:] = np.array([_clip_float(float(v)) for v in column])
            if item.integer:
                column[:] = np.rint(column)
        array[:, j] = column
    return array


def _project_box(
    array: np.ndarray, lower: np.ndarray | None, upper: np.ndarray | None
) -> np.ndarray:
    result = np.array(array, dtype=float, copy=True)
    if lower is not None:
        result = np.maximum(result, lower)
    if upper is not None:
        result = np.minimum(result, upper)
    return result


def project_linear(
    points: np.ndarray,
    *,
    lower: np.ndarray | None = None,
    upper: np.ndarray | None = None,
    inequalities: np.ndarray | None = None,
    inequality_bounds: np.ndarray | None = None,
    equalities: np.ndarray | None = None,
    equality_values: np.ndarray | None = None,
    iterations: int = 40,
) -> np.ndarray:
    """Dykstra projection onto a box plus linear equalities/inequalities.

    The utility is intentionally independent from any optimizer controller.
    It returns the nearest point found under alternating projections; callers
    must still verify feasibility with their original model.
    """
    x = np.array(points, dtype=float, copy=True)
    if x.ndim == 1:
        x = x[None, :]
        squeeze = True
    elif x.ndim == 2:
        squeeze = False
    else:
        raise ValueError("points must be one- or two-dimensional")
    n, d = x.shape
    lo = None if lower is None else np.broadcast_to(np.asarray(lower, float), (d,))
    hi = None if upper is None else np.broadcast_to(np.asarray(upper, float), (d,))
    if lo is not None and np.isinf(lo).any():
        lo = np.where(np.isneginf(lo), -np.finfo(float).max, lo)
    if hi is not None and np.isinf(hi).any():
        hi = np.where(np.isposinf(hi), np.finfo(float).max, hi)

    A = None
    b = None
    if inequalities is not None:
        A = np.asarray(inequalities, dtype=float)
        if A.ndim != 2 or A.shape[1] != d:
            raise ValueError("inequalities must have shape (m, d)")
        b = np.asarray(inequality_bounds, dtype=float)
        if b.shape != (len(A),):
            raise ValueError("inequality_bounds length mismatch")
    E = None
    f = None
    if equalities is not None:
        E = np.asarray(equalities, dtype=float)
        if E.ndim != 2 or E.shape[1] != d:
            raise ValueError("equalities must have shape (m, d)")
        f = np.asarray(equality_values, dtype=float)
        if f.shape != (len(E),):
            raise ValueError("equality_values length mismatch")
    if iterations < 1:
        raise ValueError("iterations must be positive")

    residuals = []
    if A is not None:
        residuals.extend(np.zeros_like(x) for _ in range(len(A)))
    residuals.append(np.zeros_like(x))
    if E is not None:
        residuals.extend(np.zeros_like(x) for _ in range(len(E)))

    for _ in range(iterations):
        cursor = 0
        if A is not None and len(A):
            for row, bound in zip(A, b, strict=True):
                corr = residuals[cursor]
                cursor += 1
                y = x + corr
                violation = np.maximum(0.0, y @ row - bound)
                norm = float(row @ row)
                if norm > 0.0:
                    y = y - violation[:, None] * row[None, :] / norm
                corr[:] = x - y
                x = y
        corr = residuals[cursor]
        cursor += 1
        y = x + corr
        y = _project_box(y, lo, hi)
        corr[:] = x - y
        x = y
        if E is not None and len(E):
            for row, value in zip(E, f, strict=True):
                corr = residuals[cursor]
                cursor += 1
                y = x + corr
                norm = float(row @ row)
                if norm > 0.0:
                    residual = y @ row - value
                    y = y - residual[:, None] * row[None, :] / norm
                corr[:] = x - y
                x = y
    return x[0] if squeeze else x
