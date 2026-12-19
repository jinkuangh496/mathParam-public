"""Bounded minimization by differential evolution, Python 3.10+ and NumPy only.

Copy this file into your application. This is an independent implementation,
not a binary-compatible replica of any specific optimizer. All trials, even
finite differences and rejected points, share one objective-call budget.
"""
from __future__ import annotations

import logging
import math
import operator
from dataclasses import dataclass
from typing import Callable, Sequence

import numpy as np


@dataclass(frozen=True)
class Result:
    x: np.ndarray | None
    fun: float
    nfev: int
    generations: int
    termination: str
    invalid: int
    local_evaluations: int
    history: tuple[tuple[int, float], ...]


class _Stop(Exception):
    pass


class _LocalLimit(Exception):
    pass


def _polish(evaluate, start, value, axes, limit, *, diff_step=2e-6):
    """Projected inverse BFGS, then direct coordinate probes in the unit box."""
    used = 0
    x, f = start.copy(), value
    n = len(axes)
    if n == 0 or limit < 2 * n + 1:
        return

    def call(z):
        nonlocal used
        if used >= limit:
            raise _LocalLimit()
        used += 1
        return evaluate(z, local=True)

    def gradient(z, fz):
        # Centered inside, feasible one-sided stencil near an active bound.
        h = diff_step
        g = np.empty(n)
        for k, j in enumerate(axes):
            p, m = z.copy(), z.copy()
            if h <= z[j] <= 1 - h:
                p[j] += h
                m[j] -= h
                g[k] = (call(p) - call(m)) / (2 * h)
            else:
                step = h if z[j] < h else -h
                p[j] += step
                m[j] += 2 * step
                g[k] = (4 * (call(p) - fz) - (call(m) - fz)) / (2 * step)
        return g

    try:
        # Cap dense memory for high dimension. Skip derivatives if too costly.
        if n <= 80 and limit >= 6 * n + 3:
            g = gradient(x, f)
            H = np.eye(n)
            for _ in range(min(100, limit // (2 * n + 1))):
                if not np.isfinite(g).all() or used >= 0.85 * limit:
                    break
                active = ((x[axes] <= 0) & (g > 0)) | ((x[axes] >= 1) & (g < 0))
                pg = np.where(active, 0., g)
                if not np.any(pg):
                    break
                direction = -(H @ pg)
                direction[active] = 0
                if not np.isfinite(direction).all() or g @ direction >= 0:
                    direction = -pg
                    H = np.eye(n)
                direction /= max(1., np.max(np.abs(direction)) / 0.25)
                for backtrack in range(28):
                    z = x.copy()
                    z[axes] = np.clip(x[axes] + direction * (0.5 ** backtrack), 0., 1.)
                    s = z[axes] - x[axes]
                    slope = g @ s
                    if slope < 0:
                        fz = call(z)
                        if fz < f and fz <= f + 1e-4 * slope:
                            break
                else:
                    break
                new_g = gradient(z, fz)
                if not np.isfinite(new_g).all():
                    x, f = z, fz
                    break
                y = new_g - g
                ys = y @ s
                if np.isfinite(ys) and ys > 1e-12 * np.linalg.norm(s) * np.linalg.norm(y):
                    # Algebraic O(n^2) form of the inverse BFGS update.
                    v = H @ y
                    H += ((1. + (y @ v) / ys) * np.outer(s, s)
                          - np.outer(v, s) - np.outer(s, v)) / ys
                x, f, g = z, fz, new_g

        # Covers corners, nonsmooth valleys and vanishing derivative signals.
        step = 0.04
        while step > 2e-13:
            moved = False
            for j in axes:
                best_x, best_f = x, f
                for sign in (-1, 1):
                    z = x.copy()
                    z[j] = min(1., max(0., x[j] + sign * step))
                    if z[j] == x[j]:
                        continue
                    fz = call(z)
                    if fz < best_f:
                        best_x, best_f = z, fz
                if best_f < f:
                    x, f = best_x, best_f
                    moved = True
            step *= 0.8 if moved else 0.35
    except _LocalLimit:
        pass  # All probes, even the last partial gradient, reached the ledger.


def _exclude(rng, size, *blocked):
    """Uniform row index per target, excluding specified distinct indices."""
    choices = rng.integers(size - len(blocked), size=len(blocked[0]))
    for forbidden in np.sort(np.stack(blocked), axis=0):
        choices += choices >= forbidden
    return choices


def _proposals(rng, pop, scores, archive, ids, memory, classic):
    n, d = pop.shape
    count = len(ids)
    parent = pop[ids]
    a = _exclude(rng, n, ids)
    if classic:
        b = _exclude(rng, n, ids, a)
        c = _exclude(rng, n, ids, a, b)
        F, CR = np.full(count, .7), np.full(count, .9)
        mutant = pop[a] + F[:, None] * (pop[b] - pop[c])
    else:
        m = memory[rng.integers(len(memory), size=count)]
        F = m[:, 0] + .1 * rng.standard_cauchy(count)
        while np.any(F <= 0):
            bad = F <= 0
            F[bad] = m[bad, 0] + .1 * rng.standard_cauchy(bad.sum())
        F = np.minimum(1., F)
        CR = np.clip(rng.normal(m[:, 1], .1), 0., 1.)
        elite = np.argsort(scores, kind="stable")[:max(2, math.ceil(.15*n))]
        guides = rng.choice(elite, size=count)
        pool = np.vstack((pop, archive))
        b = _exclude(rng, len(pool), ids, a)
        mutant = parent + F[:, None] * (pop[guides] - parent + pop[a] - pool[b])
    mask = rng.random((count, d)) < CR[:, None]
    mask[np.arange(count), rng.integers(d, size=count)] = True
    trial = np.where(mask, mutant, parent)
    # A violated coordinate moves halfway from its own parent to the bound.
    trial = np.where(trial < 0., .5*parent, np.where(trial > 1., .5*(1.+parent), trial))
    return trial, F, CR


def _learn(memory, cursor, old, new, F, CR):
    # Compare finite strict improvements only. Scaling avoids overflow on subtraction.
    win = np.isfinite(old) & (new < old)
    if not win.any():
        return cursor
    scale = max(np.max(np.abs(old[win])), np.max(np.abs(new[win])))
    w = old[win] / scale - new[win] / scale
    if w.sum() == 0:
        return cursor
    w /= w.sum()
    f, cr = F[win], CR[win]
    memory[cursor] = (np.dot(w, f*f) / np.dot(w, f), np.dot(w, cr))
    return (cursor + 1) % len(memory)


def minimize(objective: Callable[[np.ndarray], float],
             bounds: Sequence[tuple[float, float]], *,
             max_evaluations: int = 10000, seed: int | None = None,
             x0=None, integrality=None, population_size: int | None = None,
             strategy: str = "hybrid", target: float | None = None,
             cancel: Callable[[], bool] | None = None, history: bool = False) -> Result:
    """Minimize a deterministic scalar objective with finite closed bounds.

    strategy: classic (rand/1/bin), adaptive (success memory and archive), or
    hybrid (adaptive plus budgeted local steps). An optional boolean mask
    marks integer coordinates. Equal endpoints fix a coordinate. Numeric
    arithmetic errors, NaN and inf count as invalid FE. Other errors propagate.
    The first x0 evaluation counts. A target is optional, never inferred.
    """
    B = operator.index(max_evaluations)
    if B < 1 or strategy not in ("hybrid", "adaptive", "classic"):
        raise ValueError("positive budget and known strategy required")
    if not callable(objective) or (cancel is not None and not callable(cancel)):
        raise TypeError("objective and optional cancel must be callable")
    if target is not None and not math.isfinite(target):
        raise ValueError("target must be finite")
    box = np.array(bounds, dtype=float, copy=True)
    if box.ndim != 2 or box.shape[1] != 2 or not len(box) or not np.isfinite(box).all():
        raise ValueError("bounds must be a nonempty sequence of finite pairs")
    lo, hi = box.T
    integer = np.zeros(len(lo), bool) if integrality is None else np.asarray(integrality)
    if integer.shape != lo.shape or integer.dtype.kind != "b":
        raise ValueError("integrality must be a boolean mask matching bounds")
    if (np.abs(box[integer]) >= 2**53).any():
        raise ValueError("integer bounds must have magnitude below 2**53")
    lo[integer] = np.ceil(lo[integer])
    hi[integer] = np.floor(hi[integer])
    with np.errstate(over="ignore"):
        span = hi - lo
    if (span < 0).any() or not np.isfinite(span).all():
        raise ValueError("empty interval or unrepresentable width")
    free = span > 0
    d = int(free.sum())
    axes = np.flatnonzero(~integer[free])
    lower, upper, width = lo[free], hi[free], span[free]
    if x0 is not None:
        x0 = np.array(x0, dtype=float, copy=True)
        if (x0.shape != lo.shape or not np.isfinite(x0).all()
                or (x0 < lo).any() or (x0 > hi).any()
                or (x0[integer] != np.rint(x0[integer])).any()):
            raise ValueError("x0 must be feasible and match bounds")
    requested = max(18, 8*d) if population_size is None else operator.index(population_size)
    if requested < 4:
        raise ValueError("population_size must be >= 4")
    n0 = min(requested, B) if d else 1
    nmin = min(n0, 6)
    rng = np.random.default_rng(seed)
    log = logging.getLogger(__name__)
    log.debug("DE start strategy=%s d=%d budget=%d", strategy, d, B)
    fe = invalid = local_fe = generations = 0
    best, best_x, best_z = math.inf, None, None
    improvements = []

    def evaluate(z, *, local=False, exact=None):
        nonlocal fe, invalid, local_fe, best, best_x, best_z
        if fe >= B:
            raise _Stop("evaluation_limit")
        if cancel is not None and cancel():
            raise _Stop("cancelled")
        if exact is None:
            x = lo.copy()
            # Avoid cancellation at the upper endpoint of asymmetric intervals.
            x[free] = np.where(z == 1., upper, np.minimum(upper, lower + width * z))
            x[integer] = np.rint(x[integer])
        else:
            x = exact
        fe += 1
        local_fe += int(local)
        try:
            raw = objective(x.copy())
            if np.iscomplexobj(raw) or np.ndim(raw) != 0:
                raise TypeError("objective must return one real scalar")
            val = float(raw)
        except ArithmeticError:
            val = math.inf
        if not math.isfinite(val):
            invalid += 1
            return math.inf
        if val < best:
            best, best_x, best_z = val, x.copy(), z.copy()
            if history:
                improvements.append((fe, best))
            if target is not None and best <= target:
                raise _Stop("target_reached")
        return val

    def search():
        nonlocal generations
        # Latin hypercube: one random stratum per row and coordinate.
        pop = rng.random((n0, d))
        for j in range(d):
            pop[:, j] = (pop[:, j] + rng.permutation(n0)) / n0
        if x0 is not None:
            pop[0] = (x0[free] - lower) / width
        scores = np.array([evaluate(z, exact=x0 if i == 0 else None)
                           for i, z in enumerate(pop)])
        if not d:
            return "fixed_bounds"
        memory = np.tile([.5, .6], (6, 1))
        archive = np.empty((0, d))
        cursor = 0
        classic = strategy == "classic"
        stages = [(0.28, 0.12), (0.74, 0.26)] if strategy == "hybrid" else []
        while fe < B:
            if stages and fe >= stages[0][0] * B and best_z is not None:
                _, fraction = stages.pop(0)
                _polish(evaluate, best_z, best, axes, min(B - fe, int(fraction * B)))
                # Inject only a genuinely improved observed point.
                if best < scores.min():
                    i = scores.argmax()
                    pop[i], scores[i] = best_z, best
                if fe >= B:
                    break
            n = len(pop)
            ids = rng.permutation(n)[:min(n, B - fe)]
            trials, F, CR = _proposals(rng, pop, scores, archive, ids, memory, classic)
            values = np.array([evaluate(z) for z in trials])
            old = scores[ids]
            win = values < old
            if not classic and win.any():
                archive = np.vstack((archive, pop[ids[win]]))
                cursor = _learn(memory, cursor, old, values, F, CR)
            keep = np.isfinite(values) & (values <= old)
            pop[ids[keep]], scores[ids[keep]] = trials[keep], values[keep]
            generations += 1
            if not classic:
                want = round(n0 + (nmin - n0) * (fe / B))
                if want < n:
                    order = np.argsort(scores, kind="stable")[:want]
                    pop, scores = pop[order], scores[order]
                if len(archive) > want:
                    archive = archive[rng.choice(len(archive), want, replace=False)]
        return "evaluation_limit"

    try:
        reason = search()
    except _Stop as stop:
        reason = str(stop)
    except Exception:
        log.exception("DE error after %d objective calls", fe)
        raise
    if best_x is None and reason != "cancelled":
        reason = "no_finite_value"
    log.debug("DE end reason=%s FE=%d value=%g", reason, fe, best)
    return Result(best_x, best, fe, generations, reason, invalid, local_fe,
                  tuple(improvements))
