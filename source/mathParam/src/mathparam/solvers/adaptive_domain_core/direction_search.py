"""Derivative-free line minimization with a Powell-style changing basis.

All objective calls go through the external evaluator, including the first
center. The line bracket, step size and sweep stagnation determine termination.
"""
from __future__ import annotations

import math
import operator
import numpy as np


_XTOL = 128 * np.finfo(float).eps


def _basis(rows, d, active):
    """Keep good supplied directions, span the free face, then its normals."""
    chosen = []
    orthogonal = []
    eye = np.eye(d)
    for pool in (rows, eye):
        for vector in pool:
            if len(chosen) == d - int(active.sum()):
                break
            row = vector.copy()
            row[active] = 0.
            scale = float(np.max(np.abs(row)))
            if not scale:
                continue
            row /= scale
            diff = row.copy()
            for unit in orthogonal:
                diff -= np.dot(diff, unit) * unit
            size = np.linalg.norm(diff)
            if size > 1e-7:
                chosen.append(row)
                orthogonal.append(diff / size)
    return np.vstack((np.array(chosen).reshape(-1, d), eye[active]))


def _parabola(a, u, b, fa, fu, fb):
    """Minimizer of a quadratic through the bracket, or u on a flat model."""
    if not (a < u < b and math.isfinite(fa) and math.isfinite(fb)):
        return u
    scale = max(abs(fa), abs(fb), abs(fu))
    if not scale:
        return u
    dl, dr = u-a, b-u
    l = (fa/scale - fu/scale) * dr
    r = (fb/scale - fu/scale) * dl
    if l+r <= 0.:
        return u
    return u + .5 * (l*dr-r*dl) / (l+r)


def _line(score, start, value, direction):
    """Search the segment in the unit box; include both feasible endpoints."""
    moving = direction != 0.
    axis = direction[moving]
    with np.errstate(over="ignore"):
        left = -float(np.min(np.where(axis > 0, start[moving] / axis,
                                      (start[moving]-1.) / axis)))
        right = float(np.min(np.where(axis > 0, (1.-start[moving]) / axis,
                                      -start[moving] / axis)))
    if right-left <= _XTOL:
        return start, value

    def points(ts):
        return np.clip(start + ts[:, None] * direction, 0., 1.)

    # Start at zero on this line. Keep a bracket about the best observation.
    u, fu = 0., value
    trial = [left, .6*left, .001*left, .001*right, .6*right, right]
    model = None
    while True:
        ts = np.unique(trial)
        ts = ts[ts != u]
        if not ts.size:
            break
        values = score(points(ts))
        if np.all(values == fu):
            break
        k = int(np.searchsorted(ts, u))
        ts = np.insert(ts, k, u)
        values = np.insert(values, k, fu)
        if values.min() < fu:
            k = int(np.argmin(values))
        if model is not None and ts[k] == model[0]:
            _, predicted, scale = model
            if abs(values[k] / scale - predicted) <= 32*np.finfo(float).eps:
                # The measured vertex agrees with the interpolant. There is
                # no reason to keep bisecting an apparently quadratic line.
                u, fu = float(ts[k]), float(values[k])
                break
        p = max(k-1, 0)
        q = min(k+1, len(ts)-1)
        a, u, b = float(ts[p]), float(ts[k]), float(ts[q])
        fa, fu, fb = float(values[p]), float(values[k]), float(values[q])
        span = b-a
        if span <= _XTOL or not math.isfinite(fu):
            break
        # Midpoints bound the worst-case contraction. An interior parabolic
        # trial with two fine neighbors accelerates smooth line searches.
        v = _parabola(a, u, b, fa, fu, fb)
        model = None
        if a < u < b and v != u and math.isfinite(fa) and math.isfinite(fb):
            scale = max(abs(fa), abs(fu), abs(fb))
            dl, dr = u-a, b-u
            curv = ((fa/scale - fu/scale)/dl + (fb/scale - fu/scale)/dr) / span
            model = (v, fu/scale - curv*(v-u)**2, scale)
        eps = max(_XTOL*.25, span*1e-4)
        trial = [.5*(a+u), .5*(b+u), v, max(a,v-eps), min(b,v+eps)]
    if fu < value:
        return np.clip(start + u*direction, 0., 1.), fu
    return start, value


def direction_search(evaluate, rng, center, *, directions=None, patience=4):
    """Return (best point, score, completed sweeps) on a normalized unit box.

    evaluate(Z) receives a 2D matrix of feasible rows and returns one real
    number per row. Non-finite scores cannot win. The caller owns the ledger
    and cancellation. If every observation was invalid, return None and inf.
    An optional directions matrix has one direction per row; dependent or
    missing directions are completed with coordinate axes.
    """
    if np.iscomplexobj(center):
        raise TypeError("center must be real")
    x = np.array(center, dtype=float, copy=True)
    if x.ndim != 1 or not x.size or not np.all((x >= 0.) & (x <= 1.)):
        raise ValueError("center must be a nonempty vector in [0,1]")
    patience = operator.index(patience)
    if patience < 1:
        raise ValueError("patience must be positive")
    d = len(x)
    if directions is not None and np.iscomplexobj(directions):
        raise TypeError("directions must be real")
    raw = np.eye(d) if directions is None else np.asarray(directions, dtype=float)
    if raw.ndim != 2 or raw.shape[1] != d or not np.isfinite(raw).all():
        raise ValueError("expected finite direction rows with d columns")

    def score(Z):
        out = np.asarray(evaluate(Z.copy()))
        if out.shape != (len(Z),) or np.iscomplexobj(out):
            raise ValueError("expected a real score vector with one value per row")
        vals = np.asarray(out, dtype=float)
        return np.where(np.isfinite(vals), vals, math.inf)

    f = float(score(x[None])[0])
    active = (x == 0.) | (x == 1.)
    basis = _basis(raw, d, active)
    sweeps = stale = learned = 0
    while stale < patience:
        start, previous = x, f
        travel = np.empty(d)
        drops = np.zeros(d)
        for i, direction in enumerate(basis):
            before, old_x = f, x
            x, f = _line(score, x, f, direction)
            travel[i] = np.max(abs(x-old_x))
            if f < before:
                drops[i] = before-f
        # Complete a composite move in the net direction of this sweep.
        displacement = x - start
        extent = float(np.max(np.abs(displacement)))
        if d > 1 and extent > _XTOL:
            new = displacement / extent
            y, fy = _line(score, x, f, new)
            if fy < f:
                x, f = y, fy
                # The last directions are those learned in recent sweeps.
                # Preserve their order: on a quadratic the new displacement
                # is conjugate to previously minimized directions. Each
                # travel is the absolute coefficient along a unit-max row.
                valid = travel >= 1e-4 * travel.max()
                if not valid[:d-learned].any():
                    learned = 0
                valid[d-learned:] = False
                index = int(np.argmax(np.where(valid, drops, -math.inf)))
                basis[index:-1] = basis[index+1:]
                basis[-1] = new
                learned = (learned+1) % d

        sweeps += 1
        gain = previous - f if f < previous else 0.
        negligible = (math.isfinite(previous) and
                      gain <= 4*np.finfo(float).eps*max(abs(previous), abs(f)))
        small = np.max(np.abs(x-start)) <= 1e-12
        stale = stale + 1 if gain == 0. or negligible or small else 0
        if stale >= patience:
            break
        face = (x == 0.) | (x == 1.)
        if stale:
            # Probe for coupling after a stationary sweep. Follow a random
            # rotation with an axis check if it also fails.
            trial = (np.linalg.qr(rng.standard_normal((d, d)))[0]
                     if stale % 2 else np.eye(d))
            basis = _basis(trial, d, face)
            learned = 0
        elif not np.array_equal(face, active):
            basis = _basis(basis, d, face)
            learned = 0
        active = face
    return (x if math.isfinite(f) else None), f, sweeps
