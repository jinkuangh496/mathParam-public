"""Positive-weight full covariance adaptation in the unit box. NumPy only.

The caller owns the objective ledger, cancellation and any restart policy.
Each invocation runs one CMA-ES search to stagnation or numerical resolution.
"""
from __future__ import annotations

import math
import operator

import numpy as np


def _real(a, name):
    if np.iscomplexobj(a):
        raise TypeError(f"{name} must be real")
    return np.asarray(a, dtype=float)


def _geometry(matrix, floor):
    """Factor a relative covariance, transferring its largest scale to sigma."""
    eigen, basis = np.linalg.eigh((matrix + matrix.T) * 0.5)
    if eigen[0] < -1e-10 * abs(eigen[-1]):
        raise ValueError("shape must be positive semidefinite")
    if eigen[-1] == 0.0:
        identity = np.eye(len(matrix))
        return identity, identity, identity, 1.0
    scale = math.sqrt(float(eigen[-1]))
    axes = np.sqrt(np.maximum(eigen / eigen[-1], floor))
    factor = basis * axes
    return factor @ factor.T, factor, (basis / axes) @ basis.T, scale


def covariance_search(evaluate, rng, center, sigma, *, population=None,
                      shape=None, patience=30, track_offspring=False):
    """Return (best normalized point or None, value, completed generations).

    evaluate receives a two-dimensional float array of feasible rows and must
    return one real scalar per row. Non-finite values are rejected. Evaluate
    the starting center once, then a full batch per generation. Exceptions and
    stop signals from the caller propagate. No evaluation cap or target value
    is inferred. No valid observation yields (None, math.inf, generations).

    center is a nonempty vector in [0,1]. sigma is the initial standard
    deviation on the longest axis (capped at the box width). An optional
    symmetric shape is a *relative* covariance; a rank-deficient input gets
    a nonzero variance floor and an all-zero input starts isotropically.
    With track_offspring, an excellent supplied center remains eligible as the
    return point, while only sampled generations determine internal stagnation.
    """
    m = _real(center, "center").copy()
    if m.ndim != 1 or not len(m) or not np.all((0.0 <= m) & (m <= 1.0)):
        raise ValueError("center must be a nonempty vector in [0,1]")
    d = len(m)
    step = float(sigma)
    if not math.isfinite(step) or step <= 0.0:
        raise ValueError("sigma must be finite and positive")
    step = min(1.0, step)
    size = (4 + int(3 * math.log(d)) if population is None
            else operator.index(population))
    patience = operator.index(patience)
    if size < 2 or patience < 1:
        raise ValueError("population must be >= 2 and patience >= 1")

    if shape is None:
        C = factor = inverse = np.eye(d)
    else:
        C = _real(shape, "shape")
        if C.shape != (d, d) or not np.isfinite(C).all():
            raise ValueError("shape must be a finite d by d covariance")
        magnitude = np.max(np.abs(C))
        if magnitude:
            C = C / magnitude
        if not np.allclose(C, C.T, rtol=1e-10, atol=1e-12):
            raise ValueError("shape must be symmetric")
        # A sample covariance from a collapsed DE cloud must leave room for
        # directions missing from the observed span.
        C, factor, inverse, _ = _geometry(C, 1e-2)

    mu = size // 2
    weights = np.log((size + 1) / (2 * np.arange(1, mu + 1)))
    weights /= weights.sum()
    effective = 1.0 / float(weights @ weights)
    cs = (effective + 2) / (d + effective + 5)
    ds = 1 + cs + 2 * max(0.0, math.sqrt((effective - 1) / (d + 1)) - 1)
    cc = (4 + effective / d) / (d + 4 + 2 * effective / d)
    c1 = 2 / ((d + 1.3)**2 + effective)
    cmu = min(1 - c1, 2 * (effective - 2 + 1 / effective) /
              ((d + 2)**2 + effective))
    chi = math.sqrt(d) * (1 - 1 / (4 * d) + 1 / (21 * d**2))
    ps, pc = np.zeros(d), np.zeros(d)
    generations = updates = stale = 0
    best_z, best_f = None, math.inf

    def observe(points):
        nonlocal best_f, best_z
        values = _real(evaluate(points.copy()), "objective values")
        if values.shape != (len(points),):
            raise ValueError("evaluate must return one real value per point")
        values = np.where(np.isfinite(values), values, math.inf)
        i = int(np.argmin(values))
        if values[i] < best_f:
            best_z, best_f = points[i].copy(), float(values[i])
        return values

    observe(m[None, :])
    progress = math.inf if track_offspring else best_f
    while stale < patience and step > 8 * np.finfo(float).eps:
        # The displacement used by both paths is the *repaired* step.
        cloud = m + step * (rng.standard_normal((size, d)) @ factor.T)
        points = np.clip(cloud, 0.0, 1.0)
        previous = progress
        scores = observe(points)
        progress = min(progress, float(scores.min()))
        generations += 1
        stale = 0 if progress < previous else stale + 1
        if stale >= patience:
            break
        if (best_z is not None and stale and stale % max(5, patience // 3) == 0
                and np.any((best_z == 0.) | (best_z == 1.))):
            # Contraction on an active face preserves tangential resolution.
            # Retain the learned geometry and do not reset the stall counter.
            m = best_z.copy()
            ps.fill(0.)
            pc.fill(0.)
            updates = 0
            step *= .25
            continue
        parents = np.argsort(scores, kind="stable")[:mu]
        parents = parents[np.isfinite(scores[parents])]
        if not len(parents):
            # Leave geometry untouched. Search farther when no valid point
            # has ever been observed, otherwise contract around the elite.
            if best_z is None:
                step = min(1.0, step * 1.5)
            else:
                m = best_z.copy()
                ps.fill(0.0)
                pc.fill(0.0)
                updates = 0
                step *= 0.5
            continue
        w = weights[:len(parents)]
        w = w / w.sum()
        mass = 1.0 / float(w @ w)
        y = (points[parents] - m) / step
        delta = w @ y
        m = np.clip(m + step * delta, 0.0, 1.0)
        updates += 1

        ps = (1 - cs) * ps + math.sqrt(cs * (2 - cs) * mass) * (inverse @ delta)
        length = float(np.linalg.norm(ps))
        transient = math.sqrt(1 - (1 - cs)**(2 * updates))
        reliable = length < transient * (1.4 + 2 / (d + 1)) * chi
        pc *= 1 - cc
        if reliable:
            pc += math.sqrt(cc * (2 - cc) * mass) * delta
        retained = 1 - c1 - cmu + (0 if reliable else c1 * cc * (2 - cc))
        C = retained * C + c1 * np.outer(pc, pc) + cmu * (y.T @ (w[:, None] * y))

        # Re-normalization preserves step**2*C and the units of pc. The
        # whitened step path ps is dimensionless and needs no re-scaling.
        C, factor, inverse, scale = _geometry(C, 1e-14)
        pc /= scale
        log_change = (cs / ds) * (length / chi - 1)
        step = min(1.0, step * scale * math.exp(min(1.0, log_change)))
    return best_z, best_f, generations
