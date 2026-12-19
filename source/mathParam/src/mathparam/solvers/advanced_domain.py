"""Physical coordinates for the six unit-box population methods.

A finite axis keeps the original affine parametrisation.  For an open
axis the signed log distance from a reference point is compactified by
t -> t/(1+t).  One unit of distance in log2(1+distance/scale) maps to
half of the available half-axis.  A real bound cuts off just that side.

This coordinate transform is project-local. The six population algorithms
and their upstream references are documented in
``resources/ALGORITHM-SOURCES.md``.
"""
from __future__ import annotations

import math
import sys

import numpy as np


_MAX = sys.float_info.max
_LOG_MAX = math.log(_MAX)
_LN2 = math.log(2.0)


def _encode(value, center, scale):
    if not math.isfinite(value):
        return math.copysign(1.0, value)
    delta = value - center
    distance = abs(delta)
    ratio = distance / scale
    if math.isfinite(ratio):
        length = math.log1p(ratio)
    elif math.isfinite(distance):
        length = math.log(distance) - math.log(scale)
    else:
        # Opposite large signs can overflow the difference itself.
        length = math.log(abs(value * .5 - center * .5)) + _LN2 - math.log(scale)
    return math.copysign(length / (_LN2 + length), delta)


class _OpenAxis:
    def __init__(self, lower, upper, hint):
        self.lower, self.upper = lower, upper
        if hint is None:
            center = min(upper, max(0., lower))
            scale = 1.
        else:
            a, b = map(float, hint)
            if not (math.isfinite(a) and math.isfinite(b) and lower <= a <= b <= upper):
                raise ValueError("search")
            center = .5*a + .5*b
            scale = .5*b - .5*a or 1.
        self.center = center
        self.scale = max(scale, math.ulp(center))
        self.left = _encode(lower, center, self.scale)
        self.right = _encode(upper, center, self.scale)

    def unit(self, value):
        fraction = _encode(value, self.center, self.scale)
        return (fraction - self.left) / (self.right - self.left)

    def physical(self, unit):
        if unit <= 0.:
            return max(-_MAX, self.lower)
        if unit >= 1.:
            return min(_MAX, self.upper)
        z = self.left*(1. - unit) + self.right*unit
        r = abs(z)
        if r >= 1.:
            return math.copysign(_MAX, z)
        v = _LN2 * r / (1. - r)
        if v < _LOG_MAX:
            distance = self.scale * math.expm1(v)
        else:
            # A very small search scale can give a finite product even
            # when exp(v) alone would overflow.
            exponent = math.log(self.scale) + v
            distance = math.exp(exponent) if exponent < _LOG_MAX else math.inf
        value = self.center + math.copysign(distance, z)
        return min(self.upper, _MAX, max(self.lower, -_MAX, value))


def _limits(values, missing):
    return np.asarray([missing if x is None else x for x in values], dtype=float)


class Coordinates:
    """Map one active vector or a batch without changing the declared domain."""

    def __init__(self, bounds, initial, search):
        lower, upper = bounds
        lo, hi = _limits(lower, -math.inf), _limits(upper, math.inf)
        if (lo.ndim != 1 or not lo.size or hi.shape != lo.shape or np.isnan(lo).any()
                or np.isnan(hi).any() or np.isposinf(lo).any() or np.isneginf(hi).any() or np.any(lo > hi)):
            raise ValueError("bounds")
        if search is not None and len(search) != len(lo):
            raise ValueError("search")
        self.lo, self.hi = lo, hi
        self.free = hi > lo
        self.dim = int(self.free.sum())
        self.axes = {}
        self.wide = []
        with np.errstate(over="ignore"):
            self.span = hi[self.free] - lo[self.free]
        self.start = None
        if initial is not None:
            point = np.asarray(initial, dtype=float)
            if point.shape != lo.shape or not np.isfinite(point).all():
                raise ValueError("initial")
            self.start = np.clip(point, lo, hi)
            self.initial = np.zeros(self.dim)
        else:
            self.initial = None
        for k, j in enumerate(np.flatnonzero(self.free)):
            a, b = float(lo[j]), float(hi[j])
            if not math.isfinite(a) or not math.isfinite(b):
                axis = _OpenAxis(a, b, None if search is None else search[j])
                self.axes[k] = (int(j), axis)
                self.span[k] = 0.
                if self.start is not None:
                    self.initial[k] = axis.unit(float(self.start[j]))
            elif not math.isfinite(self.span[k]):
                # Both ends finite but wider than one binary64 magnitude.
                self.wide.append((k, int(j)))
                self.span[k] = 0.
                if self.start is not None:
                    self.initial[k] = (.5*self.start[j] - .5*a)/(.5*b - .5*a)
            elif self.start is not None:
                self.initial[k] = (self.start[j] - a)/self.span[k]
        if self.initial is not None:
            np.clip(self.initial, 0., 1., out=self.initial)

    def decode(self, points):
        unit = np.clip(points, 0., 1.)
        values = self.lo.copy() if unit.ndim == 1 else np.tile(self.lo, (len(unit), 1))
        values[..., self.free] += unit * self.span
        for k, j in self.wide:
            t = unit[..., k]
            values[..., j] = self.lo[j]*(1.-t) + self.hi[j]*t
        for k, (j, axis) in self.axes.items():
            if unit.ndim == 1:
                values[j] = axis.physical(float(unit[k]))
            else:
                values[:, j] = [axis.physical(float(u)) for u in unit[:, k]]
        if self.axes or self.wide:
            # Preserve the exact physical seed, including explicit zero, on
            # the first evaluation and on subsequent unchanged coordinates.
            if self.start is not None:
                values[..., self.free] = np.where(unit == self.initial, self.start[self.free],
                                                  values[..., self.free])
            np.clip(values, self.lo, self.hi, out=values)
        return values

    def at_precision_limit(self, values):
        """A missing bound must never turn the largest binary64 into a physical optimum."""
        return any((axis.upper == math.inf and values[j] == _MAX)
                   or (axis.lower == -math.inf and values[j] == -_MAX)
                   for j, axis in self.axes.values())
