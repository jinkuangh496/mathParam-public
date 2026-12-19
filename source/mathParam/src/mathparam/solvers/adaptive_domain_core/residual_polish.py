"""Local least-squares search on selected coordinates of a unit box.

The caller owns the evaluation ledger and the global incumbent. This module
requires NumPy only. It does not infer a residual vector from a scalar loss.
"""
from __future__ import annotations

import math
import operator

import numpy as np


def _vector(a, name):
    if np.iscomplexobj(a):
        raise TypeError(f"{name} must be real")
    v = np.array(a, dtype=float, copy=True)
    if v.ndim != 1 or v.size == 0:
        raise ValueError(f"{name} must be a nonempty vector")
    return v


def _projected_step(jac, r, x, damping):
    """Solve on the free face by augmented least squares, then project."""
    g = jac.T @ r
    active = ((x == 0.) & (g >= 0.)) | ((x == 1.) & (g <= 0.))
    free = ~active & np.any(jac != 0., axis=0)
    if not np.any(g[free]):
        return None
    a = jac[:, free]
    d = np.hypot.reduce(a, axis=0)
    a /= d
    k = d.size
    matrix = np.vstack((a, math.sqrt(damping) * np.eye(k)))
    rhs = np.concatenate((-r, np.zeros(k)))
    try:
        delta = np.linalg.lstsq(matrix, rhs, rcond=None)[0]
    except np.linalg.LinAlgError:
        return None
    new = x.copy()
    new[free] = np.clip(x[free] + delta / d, 0., 1.)
    return new


def polish_residual(evaluate, z0, residual0, axes, limit) -> None:
    """Try projected Levenberg-Marquardt steps with at most limit calls.

    z0 is a normalized vector. residual0 is its already paid-for residual.
    axes lists the continuous coordinates allowed to move. evaluate(z) must
    record every observation and return an equally sized real residual vector
    or None for invalid points. Exceptions from evaluate always propagate.
    """
    remaining = operator.index(limit)
    if remaining < 0:
        raise ValueError("limit must be nonnegative")
    if not callable(evaluate):
        raise TypeError("evaluate must be callable")
    z = _vector(z0, "z0")
    r = _vector(residual0, "residual0")
    if not np.isfinite(z).all() or np.any((z < 0.) | (z > 1.)):
        raise ValueError("z0 must lie in the unit box")
    if not np.isfinite(r).all():
        raise ValueError("residual0 must be finite")
    axes = np.asarray(axes)
    if axes.ndim != 1 or (axes.size and axes.dtype.kind not in "iu"):
        raise TypeError("axes must be an integer vector")
    if np.any((axes < 0) | (axes >= len(z))) or np.unique(axes).size != axes.size:
        raise ValueError("invalid or repeated coordinate")
    n = axes.size
    if n == 0 or remaining <= n:
        return

    def probe(point):
        nonlocal remaining
        if remaining <= 0:
            return None
        remaining -= 1
        raw = evaluate(point.copy())
        if raw is None:
            return None
        v = _vector(raw, "residual")
        if v.shape != r.shape:
            raise ValueError("residual length changed during search")
        return v if np.isfinite(v).all() else None

    damping = 1e-3
    eps = float(np.finfo(float).eps)
    h = math.sqrt(eps)
    while remaining > n:
        scale = float(np.max(np.abs(r)))
        if scale == 0.:
            return
        # One probe per column on ordinary interior runs. At a bound use
        # an inward difference. An invalid side can be retried if affordable.
        jac = np.zeros((len(r), n))
        for k, j in enumerate(axes):
            step = h if z[j] <= .5 else -h
            for dz in (step, -step, step / 16, -step / 16):
                if not 0. <= z[j] + dz <= 1. or z[j] + dz == z[j]:
                    continue
                if remaining <= n - k - 1:
                    return
                p = z.copy()
                p[j] += dz
                value = probe(p)
                if value is not None:
                    with np.errstate(all="ignore"):
                        col = ((value - r) / scale) / (p[j] - z[j])
                    if np.isfinite(col).all():
                        jac[:, k] = col
                        break
                if remaining <= n - k:
                    break

        # Divide all residuals by the same scale. This preserves the SSE
        # minimizer and avoids squaring physical magnitudes near overflow.
        with np.errstate(all="ignore"):
            rs = r / scale
            resolution = 4. * eps * float(rs @ rs)
        for _ in range(14):
            if remaining == 0:
                return
            with np.errstate(all="ignore"):
                next_x = _projected_step(jac, rs, z[axes], damping)
                if next_x is None:
                    return
                s = next_x - z[axes]
                if not np.any(s):
                    return
                change = jac @ s
                predicted = -change @ (2.*rs + change)
            if predicted > 0. and np.isfinite(predicted):
                if predicted <= resolution:
                    return
                p = z.copy()
                p[axes] = next_x
                value = probe(p)
                if value is not None:
                    with np.errstate(all="ignore"):
                        actual = ((r - value) / scale) @ (rs + value / scale)
                        ratio = actual / predicted
                    if np.isfinite(ratio) and ratio > 1e-4:
                        z, r = p, value
                        if ratio > .75:
                            damping = max(1e-14, .2 * damping)
                        elif ratio < .25:
                            damping *= 4.
                        break
            # A rejected step reuses both residual and Jacobian.
            damping *= 8.
        else:
            return
