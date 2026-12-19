"""Search operators for adaptive_wide_plus. Only observations enter the ledger.

All input points are normalized *free* coordinates. All geometry is inferred
again for every independent optimization. No calibration or training data.
"""
from __future__ import annotations

import numpy as np

if __package__:
    from . import wide_quality as w
else:
    import wide_quality as w


def groups(book, rng):
    """Estimate connected components by mixed finite differences.

    An undetected interaction is not a certificate of independence. Components
    are suggestions for local search only. Full-space DE remains enabled.
    """
    d = book.d
    if d < 2 or d > 64:
        return [np.arange(d)]
    book.phase = "interactions"
    i, j = np.triu_indices(d, 1)
    edges = np.eye(d, dtype=bool)
    k = 1 + d + np.arange(len(i))
    axis = np.arange(d)
    for scale in (1., .08, .003):
        if scale == 1. or book.local_z is None:
            x = rng.random(d)
        else:
            x = book.local_z.copy()
        y = x + np.where(x < .5, 1., -1.) * scale * rng.uniform(.1, .48, d)
        trial = np.tile(x, (len(k)+d+1, 1))
        trial[1+axis, axis] = y
        trial[k, i], trial[k, j] = y[i], y[j]
        score = book(trial)
        if not np.isfinite(score).all():
            return [np.arange(d)]
        terms = np.stack((score[k], score[1+i], score[1+j],
                          np.full(len(k), score[0])))
        # Keep the comparison in range, even at very large objective offsets.
        a, b, c, e = terms / np.maximum(np.max(abs(terms), axis=0), 1.e-250)
        difference = (a-b)-(c-e)
        edges[i, j] |= np.abs(difference) > 1.5e-13 * (abs(a)+abs(b)+abs(c)+abs(e))
        edges[j, i] = edges[i, j]
    for t in range(d):
        edges |= edges[t:t+1] & edges[:, t:t+1]
    return [np.flatnonzero(row) for idx, row in enumerate(edges)
            if not row[:idx].any()]


class Section:
    """Paid observations in a subset of coordinates, with others held still."""

    def __init__(self, parent, idx):
        self.parent = parent
        self.idx = idx
        self.d = len(idx)
        self.anchor = parent.local_z.copy()
        self.local_z = self.anchor[idx]
        self.local_best = parent.local_best
        self.n = 0

    def __call__(self, x):
        full = np.tile(self.anchor, (len(x), 1))
        full[:, self.idx] = x
        y = self.parent(full)
        self.n += len(x)
        i = int(np.argmin(y))
        if y[i] < self.local_best:
            self.local_z, self.local_best = x[i].copy(), float(y[i])
        return y

    def candidate(self):
        return self.local_z, self.local_best


def sections(book, rng, parts):
    """Polish estimated blocks or random sections if the graph is dense."""
    book.phase = "sections"
    if len(parts) == 1:
        parts = np.array_split(rng.permutation(book.d), (book.d+4)//5)
    for cols in parts:
        sub = Section(book, cols)
        w._axis_search(sub, rng, np.eye(sub.d))
        w._trust(sub)
        if sub.d > 1:
            _, _, n = w.covariance_search(
                sub, rng, sub.local_z, 10.**rng.uniform(-4., -.65),
                patience=max(45, 3*sub.d), track_offspring=True)
            book.cma_steps += n
            w._trust(sub)
        w._micro(sub)


def cross_sections(book, rng):
    """Combine coordinate minima seen in independent random contexts.

    A profile is formed by replacing one coordinate in a random point.
    Individual contexts and median profiles both submit complete candidates.
    """
    book.phase = "grid"
    d = book.d
    count = int(rng.integers(128, 225))
    k = 7
    grid = np.column_stack((np.zeros(d),
                            (np.arange(count)+rng.random((d, 1)))/count,
                            np.ones(d)))
    profiles = []
    for anchor in rng.random((k, d)):
        segments = []
        for begin in range(0, d, 16):
            cols = np.arange(begin, min(begin+16, d))
            z = np.tile(anchor, (len(cols), count+2, 1))
            z[np.arange(len(cols)), :, cols] = grid[cols]
            segments.append(book(z.reshape(-1, d)).reshape(len(cols), -1))
        profiles.append(np.vstack(segments))
    values = np.asarray(profiles)
    ii = np.arange(d)
    picks = [grid[ii, row.argmin(-1)] for row in values]
    # A profile with missing responses can still vote by rank. The numerical
    # averages require finite scores and are not used when any row is invalid.
    summaries = [np.mean(np.argsort(np.argsort(values, axis=-1, kind="stable"),
                                    axis=-1, kind="stable"), axis=0)]
    if np.isfinite(values).all():
        values = values/max(np.max(abs(values)), 1.e-250)
        centered = values-np.median(values, axis=-1, keepdims=True)
        qlo, qhi = np.quantile(values, [.1, .9], axis=-1, keepdims=True)
        standardized = centered/np.maximum(qhi-qlo, 1.e-100)
        for v in (centered, standardized):
            summaries.extend((np.median(v, axis=0), np.mean(v, axis=0)))
    picks.extend(grid[ii, row.argmin(-1)] for row in summaries)
    points = np.vstack(picks)
    scores = book(points)
    i = int(np.argmin(scores))
    if not np.isfinite(scores[i]):
        return
    book.local_z, book.local_best = points[i].copy(), float(scores[i])
    w._trust(book)
    for _ in range(2):
        w._axis_search(book, rng, np.eye(d))
    w._trust(book)


def _descend(book, x, f, h):
    """One simultaneous finite-difference and dyadic backtracking step."""
    n, d = x.shape
    stencil = np.vstack((np.eye(d), -np.eye(d)))
    blocks = []
    # Avoid a single O(n*d*d) temporary array.
    chunk = max(1, 262144//(2*d*d))
    for j in range(0, n, chunk):
        z = x[j:j+chunk, None] + stencil*h
        y = book(np.clip(z.reshape(-1, d), 0., 1.))
        blocks.append(y.reshape(-1, 2*d))
    values = np.vstack(blocks)
    good = np.isfinite(values).all(axis=1)
    numer = np.where(good[:, None], values, 0.)
    numer /= np.maximum(np.max(abs(numer), axis=1, keepdims=True), 1.e-250)
    direction = numer[:, d:]-numer[:, :d]
    direction[((x <= 0.) & (direction < 0.)) | ((x >= 1.) & (direction > 0.))] = 0.
    direction /= np.maximum(np.linalg.norm(direction, axis=1, keepdims=True), 1.e-200)
    step = 2.**(-np.arange(1., 9.))
    trial = np.clip(x[:, None]+direction[:, None]*step[None, :, None], 0., 1.)
    y = book(trial.reshape(-1, d)).reshape(n, -1)
    i, j, k = np.arange(n), np.argmin(y, axis=1), np.argmin(values, axis=1)
    better = values[i, k] < y[i, j]
    target = np.minimum(values[i, k], y[i, j])
    candidate = np.where(better[:, None],
                         np.clip(x+stencil[k]*h, 0., 1.), trial[i, j])
    return np.where((target < f)[:, None], candidate, x), np.minimum(target, f)


def multistart(book, rng):
    """Keep initially mediocre but fast-improving basins in play.

    Every start has its own incumbent, irrespective of the population best.
    After two unrestricted steps, take the union of three shortlists. The
    seven-step reconnaissance does not govern outer termination.
    """
    book.phase = "multistart"
    d = book.d
    n = min(3072, max(48, 24576//d))
    x = rng.random((n, d))
    f = book(x)
    start = f.copy()
    radius = 10.**rng.uniform(-2.1, -1.25)
    for j in range(7):
        last = f
        x, f = _descend(book, x, f, radius*(.75**j))
        if j < 1 or len(x) < 40:
            continue
        size = len(x)//4
        keep = [np.argsort(f, kind="stable")[:size]]
        finite = np.isfinite(f) & np.isfinite(last) & np.isfinite(start)
        if finite.any():
            ix = np.flatnonzero(finite)
            rows = np.stack((f[ix], last[ix], start[ix]))
            cur, prev, orig = rows/max(np.max(abs(rows)), 1.e-250)
            denom = cur-cur.min()+max(.05*np.ptp(cur), 1.e-250)
            for source in (prev, orig):
                gain = (source-cur)/denom
                keep.append(ix[np.argsort(-gain, kind="stable")[:size]])
        idx = np.unique(np.concatenate(keep))
        x, f, start = x[idx], f[idx], start[idx]
    winner = int(np.argmin(f))
    if not np.isfinite(f[winner]):
        return
    book.local_z, book.local_best = x[winner].copy(), float(f[winner])
    w._trust(book)
    book.phase = "covariance"
    _, _, steps = w.covariance_search(book, rng, book.local_z, .01,
                                      patience=max(60, 3*d), track_offspring=True)
    book.cma_steps += steps
    w._trust(book)
