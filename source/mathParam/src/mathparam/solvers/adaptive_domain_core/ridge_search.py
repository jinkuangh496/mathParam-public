"""Derivative-free variable projection for narrow or nonsmooth valleys.

A normal direction is estimated from variation of finite differences. We
minimize along that normal separately for each tentative tangent displacement.
No user-supplied equality, derivatives or function minimum are needed.
"""
from __future__ import annotations

import numpy as np

if __package__:
    from . import wide_quality as w
    from .regional_search import Section
else:
    import wide_quality as w
    from regional_search import Section


def _basis(book, rng, center):
    """Detect concentration at a fine scale. Screen smooth anisotropy out."""
    if (book.d < 2 or book.d > 40 or
            np.min(np.minimum(center, 1.-center)) < 2.e-6):
        return None
    try:
        fine = w._derivative_cloud(book, center, rng, 1.e-8)
        if fine is None:
            return None
        small, vectors = fine
        if small[0] <= 4.*small[1]:
            return None
        coarse = w._derivative_cloud(book, center, rng, 1.e-4)
        if coarse is None or small[0] < .00065*coarse[0][0]:
            return None
        normal = vectors[0].copy()
        H = w._curvature_basis(book, center, rng, raw=True, scale=.0015, h=.0001)
        if H is None:
            return None
        values, columns = np.linalg.eigh(H)
        # A few very stiff smooth quadratics can leak into the normal. Keep
        # their axes for the tangent fit but remove them from the profile line.
        order = np.argsort(abs(values))
        spectrum = abs(values[order])
        k = int(np.argmax(spectrum[1:]/np.maximum(spectrum[:-1],
                    max(1.e-250, np.finfo(float).eps*spectrum[-1]))))+1
        stiff = np.empty((0, book.d))
        if spectrum[k] > 1.e4*spectrum[k-1]:
            stiff = columns[:, order[k:]].T
            normal -= stiff.T @ (stiff @ normal)
        length = np.linalg.norm(normal)
        if length < 1.e-3:
            return None
        normal /= length
        _, _, frame = np.linalg.svd(np.vstack((normal, stiff)), full_matrices=True)
        tangent = np.vstack((frame[1+len(stiff):], stiff))
    except np.linalg.LinAlgError:
        return None
    return normal, tangent


def _project(book, points, normal, width):
    """Use actual values at all nodes, retaining the best across refinements."""
    d = book.d
    if not np.isfinite(width) or not np.isfinite(points).all():
        return np.full(len(points), np.inf)
    width = min(width, 1.)
    left = np.full(len(points), -width)
    right = -left
    result = np.full(len(points), np.inf)
    step = np.linspace(0., 1., 11)
    i = np.arange(len(points))
    # Every surviving interval spans at most two of the ten grid cells.
    # Stop before floating point endpoints can prevent further contraction.
    while np.max(right-left) > max(1.e-17, 2.e-15*width):
        t = left[:, None]+(right-left)[:, None]*step
        z = points[:, None, :]+t[:, :, None]*normal
        y = book(np.clip(z.reshape(-1, d), 0., 1.)).reshape(t.shape)
        j = np.argmin(y, axis=1)
        result = np.minimum(result, y[i, j])
        left, right = t[i, np.maximum(j-1, 0)], t[i, np.minimum(j+1, len(step)-1)]
    return result


def _differences(observed, baseline):
    if not np.isfinite(observed).all():
        return None
    with np.errstate(over="ignore"):
        delta = observed-baseline
    if not np.isfinite(delta).all():
        size = max(abs(baseline), float(np.max(abs(observed))))
        delta = observed/size-baseline/size
    return delta / max(np.max(abs(delta)), 1.e-250)


def _model_step(book, rng, h, basis):
    x, f = book.candidate()
    normal, frame = basis
    # Restrict the quadratic stencil in larger problems, and revisit different
    # subspaces in other rounds. All coefficients use the actual profiled value.
    if len(frame) > 12:
        frame = frame[rng.choice(len(frame), 12, replace=False)]
    d = len(frame)
    i, j = np.triu_indices(d, 1)
    plus, minus = frame[i]+frame[j], frame[i]-frame[j]
    directions = np.vstack((frame, -frame, plus, -plus, minus, -minus))
    observed = _project(book, x+h*directions, normal, .45*h)
    delta = _differences(observed, f)
    if delta is None:
        return
    g = .5*(delta[:d]-delta[d:2*d])
    H = np.diag(delta[:d]+delta[d:2*d])
    pp, mm, pm, mp = delta[2*d:].reshape(4, -1)
    H[i, j] = H[j, i] = .25*((pp-pm)+(mm-mp))
    try:
        eigen, Q = np.linalg.eigh(H)
    except np.linalg.LinAlgError:
        return
    scale = max(abs(eigen))
    if scale < 1.e-100:
        return
    a = Q.T @ g
    lengths = np.array([1., .75, .5, .25, 1.25, 1.5, 1.75, 2., 3., 5., 7.])
    shifts = []
    for damp in (1.e-10, 1.e-6, .001, .05):
        move = -h*(Q @ (a/np.maximum(abs(eigen), damp*scale))) @ frame
        shifts.append(np.outer(lengths, move)/max(1., np.max(abs(move))/.04))
    for axis, coeff in zip(Q.T, a/np.maximum(abs(eigen), 1.e-8*scale), strict=True):
        move = -(h*coeff)*(axis @ frame)
        shifts.append(np.outer(lengths, move)/max(1., np.max(abs(move))/.04))
    step = np.vstack(shifts)
    _project(book, x+step, normal, max(h, .5*np.max(abs(step))))


def _radial_step(book, h, basis):
    """Scale-dependent diagonal and gradient steps near a possible cusp."""
    x, f = book.candidate()
    normal, frame = basis
    d = len(frame)
    observed = _project(book, x+h*np.vstack((frame, -frame)), normal, .45*h)
    delta = _differences(observed, f)
    if delta is None:
        return
    g = .5*(delta[:d]-delta[d:])
    diag = delta[:d]+delta[d:]
    scale = max(np.max(abs(diag)), 1.e-100)
    estimates = np.vstack((g/scale, g/np.maximum(abs(diag), .001*scale),
                           g/max(1.e-100, np.linalg.norm(g))))
    lengths = np.array([.25, .5, 1., 1.25, 1.5, 1.75, 2., 3.5, 5., 10.])
    shifts = -(estimates @ frame)
    shifts /= np.maximum(1., np.max(abs(shifts), axis=1, keepdims=True)/16.)
    p = x+(h*lengths[None, :, None]*shifts[:, None, :]).reshape(-1, book.d)
    _project(book, p, normal, .3*h)


def variable_projection(book, rng, parts):
    """Search on apparent valley floors; automatically skip smooth blocks."""
    w._trust(book)
    book.phase = "projection"
    for idx in parts:
        if not 2 <= len(idx) <= 40:
            continue
        sub = Section(book, idx)
        basis = _basis(sub, rng, sub.local_z)
        if basis is None:
            continue
        for h in (.003, .001, .0004, .00015, .00005, .00002):
            _model_step(sub, rng, h, basis)
            estimate = _basis(sub, rng, sub.local_z)
            if estimate is not None:
                basis = estimate
        for h in 2.**(-np.arange(17., 50., 2.)):
            for _ in range(2):
                previous = sub.local_best
                _radial_step(sub, h, basis)
                if not sub.local_best < previous:
                    break
                estimate = _basis(sub, rng, sub.local_z)
                if estimate is not None:
                    basis = estimate
    w._micro(book)
