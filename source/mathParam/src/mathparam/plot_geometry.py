"""Coordinate transforms, bounded viewport history and full-data hit tests."""

from __future__ import annotations

from dataclasses import dataclass
import math
import sys

import numpy as np

from .plot_data import Curve, PlotIssue, build_curves


def _limits(series):
    low, high = min(series), max(series)
    if low != high:
        return low, high
    if low > 0:
        return 0.0, high
    if low < 0:
        return low, 0.0
    return -1.0, 1.0


def _fraction(value, lo, hi):
    span = hi - lo
    if not span:
        return .5
    if math.isfinite(span):
        return (value - lo) / span
    scale = max(abs(lo), abs(hi))
    return (value/scale - lo/scale) / (hi/scale - lo/scale)


@dataclass(frozen=True, slots=True)
class Box:
    left: float
    top: float
    right: float
    bottom: float

    @property
    def width(self):
        return self.right - self.left

    @property
    def height(self):
        return self.bottom - self.top

    def contains(self, x, y):
        return self.left <= x <= self.right and self.top <= y <= self.bottom

    def clamp(self, x, y):
        return min(max(x, self.left), self.right), min(max(y, self.top), self.bottom)

    def inset(self, x, y):
        return Box(self.left+x, self.top+y, self.right-x, self.bottom-y)

    def xyxy(self):
        return self.left, self.top, self.right, self.bottom


def _interval(start, span):
    # Permit a margin but always leave at least one part of the data extent reachable.
    width = min(16., max(1e-8, span))
    start = min(1-.03*width, max(-.97*width, start))
    return start, start+width


@dataclass(frozen=True, slots=True)
class Window:
    """Bounds in normalized data space. This avoids subtracting opposite binary64 extremes."""

    x0: float = -.045
    x1: float = 1.045
    y0: float = -.075
    y1: float = 1.075

    @property
    def dx(self):
        return self.x1-self.x0

    @property
    def dy(self):
        return self.y1-self.y0

    def pixels(self, box, x, y):
        return (box.left + (x-self.x0)*box.width/self.dx,
                box.bottom - (y-self.y0)*box.height/self.dy)

    def world(self, box, x, y):
        return (self.x0 + (x-box.left)*self.dx/box.width,
                self.y0 + (box.bottom-y)*self.dy/box.height)

    def zoom(self, factor, fx=.5, fy=.5):
        dx = max(1e-8, min(16., self.dx*factor))
        dy = max(1e-8, min(16., self.dy*factor))
        return Window(*_interval(self.x0+(self.dx-dx)*fx, dx),
                      *_interval(self.y0+(self.dy-dy)*fy, dy))

    def pan(self, fx, fy):
        return Window(*_interval(self.x0-self.dx*fx, self.dx),
                      *_interval(self.y0+self.dy*fy, self.dy))

    def crop(self, box, rectangle):
        a, b = self.world(box, rectangle.left, rectangle.bottom)
        c, d = self.world(box, rectangle.right, rectangle.top)
        return Window(*_interval(a, c-a), *_interval(b, d-b))

    def covers(self, x, y):
        return self.x0 <= x <= self.x1 and self.y0 <= y <= self.y1

    def clip(self, x, y, xx, yy):
        """Liang–Barsky clipping, including segments with both endpoints outside the box."""
        dx, dy = xx-x, yy-y
        low, high = 0., 1.
        for p, q in ((-dx, x-self.x0), (dx, self.x1-x), (-dy, y-self.y0), (dy, self.y1-y)):
            if not p:
                if q < 0:
                    return None
                continue
            if p < 0:
                low = max(low, q/p)
            else:
                high = min(high, q/p)
            if high < low:
                return None
        start = (x, y) if low == 0 else (x+dx*low, y+dy*low)
        end = (xx, yy) if high == 1 else (x+dx*high, y+dy*high)
        return start, end


class History:
    def __init__(self):
        self.items = [Window()]
        self.position = 0

    @property
    def current(self):
        return self.items[self.position]

    @property
    def can_back(self):
        return self.position > 0

    @property
    def can_forward(self):
        return self.position+1 < len(self.items)

    def push(self, window):
        if self.current == window:
            return False
        self.items[self.position+1:] = [window]
        if len(self.items) > 96:
            del self.items[0]
        self.position = len(self.items)-1
        return True

    def go(self, step):
        target = self.position + step
        if not 0 <= target < len(self.items):
            return False
        self.position = target
        return True


@dataclass(frozen=True, slots=True)
class Axis:
    scale: str
    low: float
    high: float
    raw_low: float
    raw_high: float

    @classmethod
    def from_ranges(cls, ranges, scale):
        low, high = min(x[0] for x in ranges), max(x[1] for x in ranges)
        raw = low, high
        if scale == "auto":
            scale = "log10" if low > 0 and math.log10(high)-math.log10(low) >= 3 else "linear"
        if scale != "linear":
            if low <= 0:
                raise PlotIssue("plot_invalid_scale")
            transform = math.log if scale == "ln" else math.log10
            low, high = transform(low), transform(high)
            if low == high:
                low, high = low-.5, high+.5
        elif low == high:
            low, high = _limits((low, high))
        return cls(scale, low, high, *raw)

    def project(self, a, valid):
        raw = np.asarray(a, dtype=np.float64)
        values = np.full(raw.shape, np.nan)
        with np.errstate(all="ignore"):
            if self.scale == "ln":
                np.log(raw, out=values, where=valid)
            elif self.scale == "log10":
                np.log10(raw, out=values, where=valid)
            else:
                np.copyto(values, raw, where=valid)
            return _fraction(values, self.low, self.high)

    def coordinate(self, fraction):
        # Do not generate an infinite tick label in padded regions at the binary64 limits.
        scale = max(abs(self.low), abs(self.high))
        n = (1-fraction)*(self.low/scale) + fraction*(self.high/scale)
        return max(-sys.float_info.max, min(sys.float_info.max, n*scale))

    def title(self, label):
        return label if self.scale == "linear" else f"{self.scale}({label})"

    def ticks(self, left, right, count, *, integers=False):
        a, b = self.coordinate(left), self.coordinate(right)
        span = b-a
        result = []
        if 1e-295 < span < 1e300:
            step = span/max(1, count)
            base = 10.**math.floor(math.log10(step))
            step = next((k*base for k in (1., 2., 2.5, 5., 10.) if k*base >= step), 10*base)
            if integers and self.scale == "linear" and span >= 1:
                step = max(1., math.ceil(step))
            start = math.ceil(a / step)
            for i in range(count+2):
                value = (start+i)*step
                if value > b:
                    break
                position = _fraction(value, self.low, self.high)
                if left <= position <= right:
                    digits = max(4, min(15, 2+math.log10(max(abs(value), step))-math.log10(step)))
                    result.append((position, format(value, f".{int(digits)}g")))
        if len(result) >= 2:
            return result
        if integers and self.scale == "linear" and math.isfinite(span):
            begin, end = math.ceil(a), math.floor(b)
            if begin <= end:
                size = min(count+1, end-begin+1)
                indices = [begin] if size == 1 else [
                    begin+round((end-begin)*j/(size-1)) for j in range(size)]
                return [(_fraction(index, self.low, self.high), str(index)) for index in indices]
        positions = np.linspace(max(0., left), min(1., right), count+1)
        fallback = {}
        for frac in positions:
            value = self.coordinate(float(frac))
            label = format(value, ".5g")
            if label in fallback:
                label = format(value, ".16g")
            fallback.setdefault(label, float(frac))
        return [(position, label) for label, position in fallback.items()]


@dataclass(slots=True, eq=False)
class Layer:
    curve: Curve
    role: str
    line: bool
    original: np.ndarray
    x: np.ndarray
    y: np.ndarray
    valid: np.ndarray

    @property
    def validation(self):
        if self.role in ("observed", "residual", "xy"):
            return self.curve.validation
        return None

    def inside(self, window):
        return (self.valid & (self.x >= window.x0) & (self.x <= window.x1)
                & (self.y >= window.y0) & (self.y <= window.y1))


@dataclass(frozen=True, slots=True)
class Hit:
    layer: Layer
    index: int
    x: float
    y: float


@dataclass(slots=True)
class Projection:
    curves: tuple
    layers: tuple[Layer, ...]
    x_axis: Axis | None
    y_axis: Axis | None

    @classmethod
    def build(cls, panel, mode, x_column, y_column, x_scale, y_scale):
        curves = build_curves(panel, mode, x_column, y_column)
        layers, xr, yr = [], [], []
        for curve in curves:
            base = curve.visible & np.isfinite(curve.x)
            for role, line, raw in curve.layers:
                valid = base & np.isfinite(raw)
                if valid.any():
                    x, y = curve.x[valid], raw[valid]
                    xr.append((float(x.min()), float(x.max())))
                    yr.append((float(y.min()), float(y.max())))
                    layers.append((curve, role, line, raw, valid))
        if not layers:
            return cls(curves, (), None, None)
        if mode == "residual" and y_scale in ("linear", "auto"):
            yr.append((0., 0.))
        ordinal = all(c.x_column == 0 or c.source.kind == "trace" for c in curves)
        ax = Axis.from_ranges(xr, "linear" if x_scale == "auto" and ordinal else x_scale)
        ay = Axis.from_ranges(yr, y_scale)
        projected = tuple(Layer(c, r, line, raw, ax.project(c.x, valid), ay.project(raw, valid), valid)
                          for c, r, line, raw, valid in layers)
        return cls(curves, projected, ax, ay)

    def nearest(self, box, window, x, y, radius):
        cx, cy = window.world(box, x, y)
        sx, sy = box.width/window.dx, box.height/window.dy
        hit = None
        limit = radius**2
        for layer in self.layers:
            dist = ((layer.x-cx)*sx)**2 + ((layer.y-cy)*sy)**2
            dist[~layer.inside(window)] = np.inf
            index = int(dist.argmin())
            if dist[index] <= limit:
                px, py = window.pixels(box, float(layer.x[index]), float(layer.y[index]))
                hit = Hit(layer, index, px, py)
                limit = float(dist[index])
        return hit

    def select(self, box, window, rectangle):
        # Device events use integral pixels. Include points on the half-pixel boundary.
        x0, y0 = window.world(box, max(box.left, rectangle.left-.5),
                              min(box.bottom, rectangle.bottom+.5))
        x1, y1 = window.world(box, min(box.right, rectangle.right+.5),
                              max(box.top, rectangle.top-.5))
        bounds = Window(x0,x1,y0,y1)
        selected = {}
        for layer in self.layers:
            current = layer.inside(bounds)
            if current.any():
                if layer.curve.key in selected:
                    selected[layer.curve.key] |= current
                else:
                    selected[layer.curve.key] = current
        return selected


def extrema(indices, values, limit):
    """Use bucket extrema for display only. Selection and TSV always use the original arrays."""
    if len(indices) <= limit:
        return indices
    if limit < 4:
        return indices[[0, -1]]
    interior = indices[1:-1]
    width = max(1, math.ceil(len(interior)/((limit-2)//2)))
    blocks = len(interior)//width
    bins = interior[:blocks*width].reshape(blocks, width)
    data = values[bins]
    offsets = np.arange(blocks)*width
    positions = np.column_stack((data.argmin(axis=1), data.argmax(axis=1)))
    positions.sort(axis=1)
    keep = interior[(positions+offsets[:, None]).ravel()]
    tail = interior[blocks*width:]
    if len(tail):
        keep = np.append(keep, tail[sorted((values[tail].argmin(), values[tail].argmax()))])
    return np.concatenate((indices[:1], keep, indices[-1:]))


def marker_indices(indices, values, limit, validation):
    """Sample visible rows without losing a sparse fit or validation group."""
    if len(indices) <= limit:
        return indices
    if validation is None:
        return extrema(indices, values, limit)
    group = validation[indices]
    count = int(group.sum())
    if not count or count == len(indices):
        return extrema(indices, values, limit)
    # Reserve at least two endpoints and an extrema pair per nontrivial group.
    lower = max(min(count, 4), limit - (len(indices) - count))
    upper = min(count, limit - min(len(indices) - count, 4))
    quota = min(upper, max(lower, round(limit * count / len(indices))))
    return np.union1d(extrema(indices[group], values, quota),
                      extrema(indices[~group], values, limit-quota))


def lines(layer, box, window, limit):
    """Yield clipped pixel polylines. No line crosses a missing or excluded observation."""
    edges = np.flatnonzero(np.diff(np.r_[False, layer.valid, False]))
    if not len(edges):
        return
    segments = edges.reshape(-1, 2)
    if len(segments) > max(2, limit//2):
        segments = segments[np.linspace(0, len(segments)-1, max(2, limit//2), dtype=int)]
    total = max(1, int(layer.valid.sum()))
    for lo, hi in segments:
        indices = np.arange(lo, hi)
        if layer.curve.source.kind in ("table", "legacy") and layer.curve.x_column > 0:
            indices = indices[np.argsort(layer.x[indices], kind="stable")]
        if len(indices) == 1:
            j = indices[0]
            if window.covers(layer.x[j], layer.y[j]):
                yield window.pixels(box, float(layer.x[j]), float(layer.y[j]))
            continue
        if len(indices) > limit:
            # Keep a segment's neighbors even when the segment crosses the entire viewport.
            xx, yy = layer.x[indices], layer.y[indices]
            use = ~(((xx[1:] < window.x0) & (xx[:-1] < window.x0))
                    | ((xx[1:] > window.x1) & (xx[:-1] > window.x1))
                    | ((yy[1:] < window.y0) & (yy[:-1] < window.y0))
                    | ((yy[1:] > window.y1) & (yy[:-1] > window.y1)))
            valid = np.flatnonzero(use)
            if not len(valid):
                continue
            indices = indices[valid[0]:valid[-1]+2]
        chunk = extrema(indices, layer.y, max(4, math.ceil(limit*(hi-lo)/total)))
        last = None
        path = []
        for a, b in zip(chunk, chunk[1:]):
            segment = window.clip(float(layer.x[a]), float(layer.y[a]), float(layer.x[b]), float(layer.y[b]))
            if not segment:
                if path:
                    yield tuple(path)
                    path = []
                last = None
                continue
            p, q = segment
            if last != p:
                if path:
                    yield tuple(path)
                path = list(window.pixels(box, *p))
            path.extend(window.pixels(box, *q))
            last = q
        if path:
            yield tuple(path)
