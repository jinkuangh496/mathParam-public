"""Normalize and draw recorded ``row["figures"]`` payloads on the shared Canvas Scene.

The public entry points are ``normalize_figures``, ``render``, ``tsv`` and ``FigureView``.
All drawing uses the same geometry for the on-screen Canvas and PNG/DIB export.
The existing chart menu shares page navigation, pan/zoom/selection, history, grid,
legend drag/reset, TSV copy and PNG export. Recorded figure mode, axis style and
column pickers are fixed by the payload and reject unsupported menu changes.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from io import StringIO
import math
import re

import numpy as np

from . import documents, tables
from .plot_data import PlotIssue
from .plot_geometry import Axis, Box, History, Window, extrema, marker_indices
from .plot_render import Frame, _colors, _group_key, _group_labels, _place_legend
from .plot_surface import Scene

__all__ = [
    "FigureHit", "FigureSpec", "FigureView", "LEGENDS", "LINES", "MARKERS",
    "display_text", "normalize_figures", "render", "series_label", "tsv",
]

MARKERS = ("square", "diamond", "triangle", "cross", "circle", "plus", "none")
FILLS = ("none", "solid")
LINES = ("dotted", "solid", "dashed", "none")
LEGENDS = ("right", "left", "top", "bottom", "none")
SCALES = ("linear", "log10")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_SUBSCRIPT = str.maketrans({
    "₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4",
    "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
    "₊": "+", "₋": "-", "₌": "=", "₍": "(", "₎": ")",
    "ₐ": "a", "ₑ": "e", "ₒ": "o", "ₓ": "x", "ₔ": "ə",
    "ₕ": "h", "ₖ": "k", "ₗ": "l", "ₘ": "m", "ₙ": "n",
    "ₚ": "p", "ₛ": "s", "ₜ": "t", "ᵢ": "i", "ᵣ": "r",
    "ᵤ": "u", "ᵥ": "v",
})


def display_text(value):
    """Normalize subscript glyphs that CJK/UI fonts omit while preserving wording."""
    text = "" if value is None else str(value)
    text = text.replace("ε₁", "εa").replace("εₐ", "εa").replace("εᵥ", "εv")
    return text.translate(_SUBSCRIPT)


@dataclass(frozen=True, slots=True)
class SeriesSpec:
    label: str
    x: np.ndarray
    y: np.ndarray
    color: str | None
    marker: str
    fill: str
    size: float
    line: str
    width: float
    smooth: bool
    validation: np.ndarray | None = None
    included: np.ndarray | None = None


@dataclass(frozen=True, slots=True)
class FigureSpec:
    title: str
    xlabel: str
    ylabel: str
    legend: str
    grid: bool
    xscale: str
    yscale: str
    xreverse: bool
    yreverse: bool
    xmin: float | None
    xmax: float | None
    ymin: float | None
    ymax: float | None
    kind: str
    categories: tuple[str, ...]
    series: tuple[SeriesSpec, ...]


@dataclass(frozen=True, slots=True)
class FigureHit:
    series: int
    index: int
    px: float
    py: float
    raw_x: float | None
    raw_y: float | None
    category: str | None = None


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _vector(value):
    if isinstance(value, np.ndarray):
        values = value.ravel().tolist()
    elif isinstance(value, (list, tuple)):
        values = value
    else:
        return np.empty(0, dtype=np.float64)
    result = np.full(len(values), np.nan, dtype=np.float64)
    for index, item in enumerate(values):
        number = _number(item)
        if number is not None:
            result[index] = number
    return result


def _choice(value, choices, default):
    return value.casefold() if isinstance(value, str) and value.casefold() in choices else default


def _bool(value, default):
    return value if type(value) is bool else default


def _text(value):
    return value if isinstance(value, str) else ("" if value is None else str(value))


def _positive(value, default):
    number = _number(value)
    return number if number is not None and number > 0 else default


def _bound(value):
    return _number(value)


def _series(raw, index):
    if not isinstance(raw, dict):
        return None
    x = _vector(raw.get("x"))
    y = _vector(raw.get("y"))
    if not len(x) and len(y):
        x = np.arange(1, len(y)+1, dtype=np.float64)
    size = max(len(x), len(y))
    if len(x) < size:
        x = np.pad(x, (0, size-len(x)), constant_values=np.nan)
    if len(y) < size:
        y = np.pad(y, (0, size-len(y)), constant_values=np.nan)
    color = raw.get("color")
    if not isinstance(color, str) or not _COLOR.fullmatch(color):
        color = None
    label = _text(raw.get("label"))
    marker = _choice(raw.get("marker"), MARKERS, "circle")
    included = validation = None
    if raw.get("validation") is not None:
        try:
            active = np.asarray(raw.get("active"), dtype=np.bool_)
            validation = np.array(raw["validation"], dtype=np.bool_)
        except (TypeError, ValueError):
            return None
        if active.shape != (size,) or validation.shape != (size,) or np.any(active & validation):
            return None
        included = (active | validation) & np.isfinite(x) & np.isfinite(y)
        if marker in ("none", "plus", "cross"):
            marker = "circle"
    return SeriesSpec(
        label,
        x,
        y,
        color,
        marker,
        _choice(raw.get("fill"), FILLS, "none"),
        _positive(raw.get("size"), 3.0),
        _choice(raw.get("line"), LINES, "solid"),
        _positive(raw.get("width"), .75),
        _bool(raw.get("smooth"), True),
        validation,
        included,
    )


def _figure(raw, index):
    if not isinstance(raw, dict):
        return None
    raw_categories = raw.get("categories")
    if isinstance(raw_categories, (list, tuple)):
        categories = tuple(_text(value) for value in raw_categories)
    else:
        categories = ()
    raw_series = raw.get("series")
    series = tuple(filter(None, (
        _series(item, offset) for offset, item in enumerate(raw_series)
    ))) if isinstance(raw_series, (list, tuple)) else ()
    xmin, xmax = _bound(raw.get("xmin")), _bound(raw.get("xmax"))
    ymin, ymax = _bound(raw.get("ymin")), _bound(raw.get("ymax"))
    if xmin is not None and xmax is not None and xmin > xmax:
        xmin, xmax = xmax, xmin
    if ymin is not None and ymax is not None and ymin > ymax:
        ymin, ymax = ymax, ymin
    return FigureSpec(
        _text(raw.get("title")),
        _text(raw.get("xlabel")),
        _text(raw.get("ylabel")),
        _choice(raw.get("legend"), LEGENDS, "right"),
        _bool(raw.get("grid"), True),
        _choice(raw.get("xscale"), SCALES, "linear"),
        _choice(raw.get("yscale"), SCALES, "linear"),
        _bool(raw.get("xreverse"), False),
        _bool(raw.get("yreverse"), False),
        xmin,
        xmax,
        ymin,
        ymax,
        "bar" if raw.get("kind") == "bar" else "line",
        categories,
        series,
    )


def normalize_figures(raw_figures):
    """Return detached, finite-normalized FigureView objects without mutating the record."""
    if not isinstance(raw_figures, (list, tuple)):
        return ()
    views = []
    for index, raw in enumerate(raw_figures):
        figure = _figure(raw, index)
        if figure is not None:
            views.append(FigureView(figure))
    return tuple(views)


def _axis(values, scale, low, high, *, include_zero=False):
    if scale == "log10":
        if low is not None and low <= 0:
            low = None
        if high is not None and high <= 0:
            high = None
    parts = []
    for values_item in values:
        array = np.asarray(values_item, dtype=np.float64).ravel()
        array = array[np.isfinite(array)]
        if scale == "log10":
            array = array[array > 0]
        if len(array):
            parts.append(array)
    if include_zero and scale == "linear":
        parts.append(np.zeros(1, dtype=np.float64))
    if parts:
        data = np.concatenate(parts)
        data_low, data_high = float(data.min()), float(data.max())
    else:
        data_low = data_high = None
    low = data_low if low is None else low
    high = data_high if high is None else high
    if low is None or high is None:
        return None
    if low > high:
        low, high = high, low
    try:
        return Axis.from_ranges(((low, high),), scale)
    except PlotIssue:
        return None


def _map_values(axis, values, reverse):
    raw = np.asarray(values, dtype=np.float64)
    valid = np.isfinite(raw)
    if axis.scale == "log10":
        valid &= raw > 0
    projected = axis.project(raw, valid)
    if reverse:
        projected = np.where(np.isfinite(projected), 1.0-projected, np.nan)
    return projected


def _map_scalar(axis, value, reverse):
    number = _number(value)
    if number is None or (axis.scale == "log10" and number <= 0):
        return None
    projected = float(axis.project(np.asarray([number]), np.asarray([True]))[0])
    if not math.isfinite(projected):
        return None
    return 1.0-projected if reverse else projected


def _axis_caption(label, scale):
    return label


def _raw_window(reverse, window):
    left, right = window.x0, window.x1
    return (1.0-right, 1.0-left) if reverse else (left, right)


class FigureView:
    """Mutable view state for one normalized figure while its recorded data stays immutable."""

    def __init__(self, figure: FigureSpec):
        self.figure = figure
        self.history = History()
        self.grid = figure.grid
        self.legend_draggable = figure.legend != "none"
        self.legend_offset = None
        self.legend_start = 0
        self.preview = None
        self.selection = {}
        self.categories = ()
        self.x_axis = None
        self.y_axis = None
        self._build()

    @property
    def window(self):
        return self.preview or self.history.current

    @property
    def selected_count(self):
        return sum(int(mask.sum()) for mask in self.selection.values())

    @property
    def has_data(self):
        return bool(self.x_axis and self.y_axis and any(mask.any() for _, _, mask in self.projected))

    def _build(self):
        figure = self.figure
        if figure.kind == "bar":
            count = max(
                len(figure.categories),
                max((len(item.y) for item in figure.series), default=0),
            )
            self._bar_count = count
            categories = list(figure.categories[:count])
            categories.extend(str(i+1) for i in range(len(categories), count))
            self.categories = tuple(categories)
            x_ranges = [np.asarray([0.4, count+0.6])] if count else []
            self.x_axis = _axis(x_ranges, figure.xscale, figure.xmin, figure.xmax)
            self.y_axis = _axis(
                [item.y for item in figure.series],
                figure.yscale,
                figure.ymin,
                figure.ymax,
                include_zero=figure.yscale == "linear",
            )
        else:
            self.x_axis = _axis([item.x if item.included is None else item.x[item.included]
                                 for item in figure.series], figure.xscale, figure.xmin, figure.xmax)
            self.y_axis = _axis([item.y if item.included is None else item.y[item.included]
                                 for item in figure.series], figure.yscale, figure.ymin, figure.ymax)
        projected = []
        for item in figure.series:
            if self.x_axis is None or self.y_axis is None:
                empty = np.full(len(item.y), np.nan)
                projected.append((empty, empty.copy(), np.zeros(len(item.y), dtype=np.bool_)))
                continue
            x_raw = item.x
            x = _map_values(self.x_axis, x_raw, figure.xreverse)
            y = _map_values(self.y_axis, item.y, figure.yreverse)
            valid = np.isfinite(x) & np.isfinite(y)
            if item.included is not None:
                valid &= item.included
            projected.append((x, y, valid))
        self.projected = tuple(projected)

    def title(self, t, index=0, multiple=False):
        if self.figure.title:
            return self.figure.title
        return f"{t('plot')} {index+1}" if multiple else t("plot")

    def _bar_rect(self, series_index, point_index):
        figure = self.figure
        item = figure.series[series_index]
        if point_index >= len(item.y) or not self.projected[series_index][2][point_index]:
            return None
        center = _number(item.x[point_index]) if point_index < len(item.x) else None
        if center is None or not .5 <= center <= self._bar_count+.5:
            return None
        count = max(1, len(figure.series))
        slot = .78
        width = slot/count
        offset = (series_index-(count-1)/2)*width
        left_raw = center+offset-width*.46
        right_raw = center+offset+width*.46
        x_left = _map_scalar(self.x_axis, left_raw, figure.xreverse)
        x_right = _map_scalar(self.x_axis, right_raw, figure.xreverse)
        y_value = self.projected[series_index][1][point_index]
        base_raw = self.y_axis.raw_low if figure.yscale == "log10" else 0.0
        y_base = _map_scalar(self.y_axis, base_raw, figure.yreverse)
        if None in (x_left, x_right, y_value, y_base):
            return None
        return Box(min(x_left, x_right), min(y_base, y_value),
                   max(x_left, x_right), max(y_base, y_value))

    def _bar_pixels(self, box, series_index, point_index):
        rect = self._bar_rect(series_index, point_index)
        if rect is None:
            return None
        window = self.window
        left = max(rect.left, window.x0, 0.0)
        right = min(rect.right, window.x1, 1.0)
        top = max(rect.top, window.y0, 0.0)
        bottom = min(rect.bottom, window.y1, 1.0)
        if right <= left or bottom <= top:
            return None
        px0, py_bottom = window.pixels(box, left, top)
        px1, py_top = window.pixels(box, right, bottom)
        return Box(min(px0, px1), min(py_top, py_bottom), max(px0, px1), max(py_top, py_bottom))

    def nearest(self, box, x, y, radius):
        window = self.window
        limit = radius*radius
        best = None
        for series_index, (x_values, y_values, valid) in enumerate(self.projected):
            item = self.figure.series[series_index]
            if self.figure.kind == "bar":
                for point_index in np.flatnonzero(valid):
                    rect = self._bar_pixels(box, series_index, int(point_index))
                    if rect is None:
                        continue
                    dx = max(rect.left-x, 0.0, x-rect.right)
                    dy = max(rect.top-y, 0.0, y-rect.bottom)
                    distance = dx*dx+dy*dy
                    if distance <= limit and (best is None or distance < best[0]):
                        best = (distance, series_index, int(point_index),
                                (rect.left+rect.right)/2, (rect.top+rect.bottom)/2)
                continue
            if item.line == "none" and item.marker == "none":
                continue
            for point_index in np.flatnonzero(valid):
                fx, fy = float(x_values[point_index]), float(y_values[point_index])
                if not window.covers(fx, fy) or not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
                    continue
                px, py = window.pixels(box, fx, fy)
                distance = (px-x)**2+(py-y)**2
                if distance <= limit and (best is None or distance < best[0]):
                    best = (distance, series_index, int(point_index), px, py)
        if best is None:
            return None
        _, series_index, point_index, px, py = best
        item = self.figure.series[series_index]
        raw_x = _number(item.x[point_index]) if point_index < len(item.x) else None
        raw_y = _number(item.y[point_index]) if point_index < len(item.y) else None
        category = (self.categories[point_index]
                    if self.figure.kind == "bar" and point_index < len(self.categories) else None)
        if self.figure.kind == "bar" and raw_x is None:
            raw_x = float(point_index+1)
        return FigureHit(series_index, point_index, px, py, raw_x, raw_y, category)

    def select(self, box, rectangle):
        window = self.window
        a, b = window.world(box, max(box.left, rectangle.left),
                            min(box.bottom, rectangle.bottom))
        c, d = window.world(box, min(box.right, rectangle.right),
                            max(box.top, rectangle.top))
        left, right = min(a, c), max(a, c)
        bottom, top = min(b, d), max(b, d)
        result = {}
        for series_index, (x_values, y_values, valid) in enumerate(self.projected):
            if self.figure.kind == "bar":
                mask = np.zeros(len(valid), dtype=np.bool_)
                for point_index in np.flatnonzero(valid):
                    rect = self._bar_rect(series_index, int(point_index))
                    if rect is None:
                        continue
                    clip_left, clip_right = max(rect.left, 0.0), min(rect.right, 1.0)
                    clip_bottom, clip_top = max(rect.bottom, 0.0), min(rect.top, 1.0)
                    if (clip_right >= left and clip_left <= right
                            and clip_top >= bottom and clip_bottom <= top):
                        mask[point_index] = True
            else:
                inside = (valid & (x_values >= max(left, 0.0)) & (x_values <= min(right, 1.0))
                          & (y_values >= max(bottom, 0.0)) & (y_values <= min(top, 1.0)))
                mask = inside
            if mask.any():
                result[series_index] = mask
        return result


def series_label(view, index, t):
    label = view.figure.series[index].label
    return label or f"{t('plot_series')} {index+1}"


def _series_color(colors, index, explicit):
    return explicit or _colors(colors, index+1)[index]


def _dash(line):
    if line == "dotted":
        return (2, 3)
    if line == "dashed":
        return (7, 4)
    return None


def _log_value_label(mantissa, exponent):
    if -4 <= exponent <= 5:
        value = mantissa*(10.0**exponent)
        digits = max(0, -exponent)
        text = f"{value:.{digits}f}"
        if digits:
            text = text.rstrip("0").rstrip(".")
        return text or "0"
    return f"{mantissa:g}e{exponent:+d}"


def _log10_ticks(axis, left, right, count):
    if axis.high <= axis.low:
        return []
    low = axis.coordinate(left)
    high = axis.coordinate(right)
    if low > high:
        low, high = high, low
    span = axis.high-axis.low

    def position(exponent):
        return (exponent-axis.low)/span

    first = math.ceil(low-1e-12)
    last = math.floor(high+1e-12)
    exponents = list(range(first, last+1))
    if len(exponents) > max(5, count+1):
        size = max(5, count+1)
        picks = sorted({round(index*(len(exponents)-1)/(size-1)) for index in range(size)})
        exponents = [exponents[index] for index in picks]
    ticks = [
        (position(float(exponent)), _log_value_label(1.0, exponent))
        for exponent in exponents
        if left-1e-9 <= position(float(exponent)) <= right+1e-9
    ]
    if len(ticks) >= 2:
        return ticks

    ticks = []
    for exponent in range(math.floor(low)-1, math.ceil(high)+2):
        for mantissa in (1.0, 2.0, 5.0):
            offset = exponent+math.log10(mantissa)
            fraction = position(offset)
            if low-1e-9 <= offset <= high+1e-9 and left-1e-9 <= fraction <= right+1e-9:
                ticks.append((fraction, _log_value_label(mantissa, exponent)))
    if ticks:
        return ticks

    for fraction, transformed in axis.ticks(left, right, count):
        try:
            exponent = float(transformed)
            raw = 10.0**exponent
        except (ValueError, OverflowError):
            continue
        if math.isfinite(raw):
            ticks.append((fraction, format(raw, ".6g")))
    return ticks


def _visible_ticks(axis, window, reverse, count, *, integers=False):
    left, right = _raw_window(reverse, window)
    if axis.scale == "log10":
        ticks = _log10_ticks(axis, left, right, count)
    else:
        ticks = axis.ticks(left, right, count, integers=integers)
    result = []
    for fraction, label in ticks:
        visual = 1.0-fraction if reverse else fraction
        if window.x0-1e-9 <= visual <= window.x1+1e-9:
            result.append((visual, display_text(label)))
    result.sort(key=lambda item: item[0])
    return result


def _category_ticks(scene, view, box):
    if not view.categories or view.x_axis is None:
        return []
    indices = list(range(len(view.categories)))
    limit = max(2, int(box.width/(32*scene.scale)))
    if len(indices) > limit:
        picks = np.linspace(0, len(indices)-1, limit)
        indices = sorted(set(int(round(value)) for value in picks))
    window = view.window
    maximum = max(28*scene.scale, min(120*scene.scale, box.width/max(1, len(indices))*1.4))
    result = []
    for index in indices:
        fraction = _map_scalar(view.x_axis, float(index+1), view.figure.xreverse)
        if fraction is None or not window.x0 <= fraction <= window.x1:
            continue
        label = scene.fit(display_text(view.categories[index]), maximum-2*scene.scale, 11)
        result.append((fraction, label))
    result.sort(key=lambda item: item[0])
    return result


def _draw_stroke(scene, xs, ys, box, window, color, thickness, dash, tag):
    bounds = Window(max(window.x0, 0.0), min(window.x1, 1.0),
                    max(window.y0, 0.0), min(window.y1, 1.0))
    if bounds.dx <= 0 or bounds.dy <= 0:
        return
    path = []
    last = None
    for index in range(len(xs)-1):
        segment = bounds.clip(float(xs[index]), float(ys[index]),
                              float(xs[index+1]), float(ys[index+1]))
        if segment is None:
            if len(path) >= 4:
                scene.line(*path, color=color, thickness=thickness, dash=dash, tag=tag)
            path = []
            last = None
            continue
        start, end = segment
        if last != start:
            if len(path) >= 4:
                scene.line(*path, color=color, thickness=thickness, dash=dash, tag=tag)
            path = list(window.pixels(box, *start))
        path.extend(window.pixels(box, *end))
        last = end
    if len(path) >= 4:
        scene.line(*path, color=color, thickness=thickness, dash=dash, tag=tag)


def _chaikin(xs, ys, iterations=2):
    x_values, y_values = np.asarray(xs, dtype=np.float64), np.asarray(ys, dtype=np.float64)
    for _ in range(iterations):
        if len(x_values) < 3:
            break
        next_x = [x_values[0]]
        next_y = [y_values[0]]
        for index in range(len(x_values)-1):
            x0, x1 = x_values[index], x_values[index+1]
            y0, y1 = y_values[index], y_values[index+1]
            next_x.extend((.75*x0+.25*x1, .25*x0+.75*x1))
            next_y.extend((.75*y0+.25*y1, .25*y0+.75*y1))
        next_x.append(x_values[-1])
        next_y.append(y_values[-1])
        x_values, y_values = np.asarray(next_x), np.asarray(next_y)
    return x_values, y_values


def _marker_drawing(scene, x, y, radius, marker, color, fill, tag, background=""):
    if marker == "none" or radius <= 0:
        return
    interior = color if fill == "solid" else background
    line_width = max(1.0, min(1.45, radius*.26))
    if marker == "circle":
        scene.dot(x, y, radius, interior, color,
                  tag=tag, thickness=line_width)
        return
    if marker == "square":
        scene.dot(x, y, radius, interior, color,
                  tag=tag, square=True, thickness=line_width)
        return
    if marker in ("cross", "plus"):
        if marker == "cross":
            coordinates = ((x-radius, y-radius, x+radius, y+radius),
                           (x-radius, y+radius, x+radius, y-radius))
        else:
            coordinates = ((x-radius, y, x+radius, y),
                           (x, y-radius, x, y+radius))
        for line_coords in coordinates:
            scene.line(*line_coords, color=color, thickness=line_width*1.25, tag=tag)
        return
    if marker == "diamond":
        points = ((x, y-radius), (x+radius, y), (x, y+radius), (x-radius, y))
    else:
        points = ((x, y-radius), (x+.866*radius, y+.55*radius),
                  (x-.866*radius, y+.55*radius))
    if interior:
        steps = max(3, min(9, int(radius*1.7)))
        top = min(point[1] for point in points)
        bottom = max(point[1] for point in points)
        for step in range(steps):
            t = (step+.5)/steps
            py = top+(bottom-top)*t
            if marker == "diamond":
                half = radius*(1.0-abs(2*t-1.0))
                left, right = x-half, x+half
            else:
                progress = max(0.0, min(1.0, (py-y+radius)/(1.55*radius)))
                half = .866*radius*progress
                left, right = x-half, x+half
            scene.line(left, py, right, py, color=interior,
                       thickness=max(1.0, (bottom-top)/steps), tag=tag)
    for first, second in zip(points, points[1:]+points[:1]):
        scene.line(*first, *second, color=color, thickness=line_width, tag=tag)


def _legend_plan(scene, view, labels, position, outer):
    if not labels or position == "none":
        return [], None, 0, (0.0, 0.0, 0.0, 0.0)
    s = scene.scale
    start = view.legend_start % max(1, len(labels))
    if position in ("right", "left"):
        max_width = max(scene.measure(label, 11) for label in labels)
        # Keep padding beyond both legend insets and fractional-pixel rounding.
        width = min(outer.width*.46, max(58*s, max_width+32*s))
        if width < 34*s:
            return [], None, 0, (0.0, 0.0, 0.0, 0.0)
        max_rows = max(1, int((outer.height-12*s)/(18*s)))
        show = min(len(labels), max_rows)
        hidden = len(labels)-show
        if hidden and show > 1:
            show -= 1
            hidden += 1
        rows = []
        for offset in range(show):
            index = (start+offset) % len(labels)
            rows.append([(index, scene.fit(labels[index], width-25*s, 11), width-3*s)])
        if hidden:
            rows.append([(-1, f"+{hidden}", min(width-3*s, 34*s))])
        height = len(rows)*18*s+6*s
        if position == "right":
            box = Box(outer.right-width, outer.top, outer.right, outer.top+height)
            reserve = (0.0, width+5*s, 0.0, 0.0)
        else:
            box = Box(outer.left, outer.top, outer.left+width, outer.top+height)
            reserve = (width+5*s, 0.0, 0.0, 0.0)
        return rows, box, len(labels)-hidden, reserve
    max_rows = 2 if outer.height > 210*s else 1
    maximum = max(42*s, min(160*s, outer.width*.32))
    rows, row, used, hidden = [], [], 6*s, 0
    for offset in range(len(labels)):
        index = (start+offset) % len(labels)
        clipped = scene.fit(labels[index], maximum-24*s, 11)
        width = min(maximum, scene.measure(clipped, 11)+26*s)
        if used+width > outer.width and row:
            if len(rows)+1 >= max_rows:
                hidden = len(labels)-offset
                break
            rows.append(row)
            row, used = [], 6*s
        row.append((index, clipped, width))
        used += width
    if row:
        rows.append(row)
    if hidden and rows:
        room = outer.width-6*s-sum(item[2] for item in rows[-1])
        if room < 30*s and len(rows[-1]) > 1:
            rows[-1].pop()
            hidden += 1
        rows[-1].append((-1, f"+{hidden}", min(34*s, max(16*s, outer.width-6*s-
                                                             sum(item[2] for item in rows[-1])))))
    height = len(rows)*18*s+6*s
    top = outer.top if position == "top" else outer.bottom-height
    width = max(6*s+sum(item[2] for item in row) for row in rows)
    box = Box(outer.left, top, outer.left+min(outer.width, width), top+height)
    visible = len(labels)-hidden
    reserve = (0.0, 0.0, height+5*s, 0.0) if position == "top" \
        else (0.0, 0.0, 0.0, height+5*s)
    return rows, box, visible, reserve


def _draw_legend(scene, view, rectangle, rows, colors, groups):
    if rectangle is None:
        return
    s = scene.scale
    scene.rect(rectangle, colors.bg, colors.primary if view.legend_offset is not None else colors.border,
               "legend")
    for row_index, row in enumerate(rows):
        y = rectangle.top+(12+18*row_index)*s
        x = rectangle.left+3*s
        for series_index, label, width in row:
            if series_index < 0:
                scene.text(x+width/2, y, display_text(label), colors.secondary,
                           size=11, tag="legend")
            elif series_index < len(groups):
                _group_key(scene, series_index, x+10*s, y, colors)
            else:
                series_index -= len(groups)
                item = view.figure.series[series_index]
                color = _series_color(colors, series_index, item.color)
                if view.figure.kind == "bar":
                    icon = Box(x+2*s, y-4.5*s, x+16*s, y+4.5*s)
                    scene.rect(icon, color if item.fill == "solid" else "", color,
                               "legend", thickness=1)
                else:
                    if item.line != "none":
                        scene.line(x+2*s, y, x+18*s, y, color=color,
                                   thickness=max(.75, item.width),
                                   dash=_dash(item.line), tag="legend")
                    if item.validation is not None:
                        for position, fill in ((5, "solid"), (15, "none")):
                            _marker_drawing(scene, x+position*s, y, 3.3*s, item.marker,
                                            color, fill, "legend", colors.bg)
                    elif item.marker != "none":
                        _marker_drawing(scene, x+10*s, y, max(2.6, min(5.2, item.size))*s,
                                        item.marker, color, item.fill, "legend")
            if series_index >= 0:
                scene.text(x+23*s, y, display_text(label), colors.fg, "w", size=11,
                           width=max(1*s, width-25*s), tag="legend")
            x += width


def _draw_axes(scene, view, box, outer, ticks_x, ticks_y, colors, x_caption, y_caption,
               caption_y=None, caption_width=None):
    s = scene.scale
    window = view.window
    for visual, label in ticks_y:
        _, py = window.pixels(box, 0, visual)
        if view.grid:
            scene.line(box.left, py, box.right, py, color=colors.border, tag="grid")
        else:
            scene.line(box.left-3*s, py, box.left, py, color=colors.secondary, tag="axis")
        scene.text(box.left-6*s, py, display_text(label), colors.secondary, "e", size=11,
                   width=max(1*s, box.left-outer.left-8*s), tag="tick")
    for visual, label in ticks_x:
        px, _ = window.pixels(box, visual, 0)
        if view.grid:
            scene.line(px, box.top, px, box.bottom, color=colors.border, tag="grid")
        else:
            scene.line(px, box.bottom, px, box.bottom+3*s, color=colors.secondary, tag="axis")
    placements = []
    tick_size = 11
    while tick_size >= 8:
        placements = []
        last_end = box.left-2*s
        for visual, label in ticks_x:
            label = display_text(label)
            px, _ = window.pixels(box, visual, 0)
            measured = scene.measure(label, tick_size)
            width = min(measured, max(24*s, box.width*.46))
            cx = min(box.right-width/2, max(box.left+width/2, px))
            if cx-width/2 >= last_end:
                placements.append((cx, label, width))
                last_end = cx+width/2+2*s
        if len(placements) == len(ticks_x):
            break
        if tick_size == 8:
            break
        tick_size -= 1
    for cx, label, width in placements:
        scene.text(cx, box.bottom+10*s, label, colors.secondary, size=tick_size,
                   width=width+1*s, tag="tick")
    scene.line(box.left, box.top, box.left, box.bottom, box.right, box.bottom,
               box.right, box.top, box.left, box.top,
               color=colors.secondary, tag="axis")
    x_caption_y = box.bottom+31*s if caption_y is None else caption_y
    if x_caption and x_caption_y <= outer.bottom-4*s:
        center = (box.left+box.right)/2
        if caption_width is None:
            half = max(1.0, min(center-outer.left, outer.right-center)-6*s)
            caption_width = min(outer.width-12*s, half*2)
        scene.text(center, x_caption_y, display_text(x_caption), colors.secondary,
                   "s", size=11, width=max(1.0, caption_width), tag="axis")
    if y_caption and box.top-7*s >= outer.top:
        scene.text(box.left, box.top-7*s, display_text(y_caption), colors.secondary, "w", size=11,
                   width=box.width, tag="axis")


def _marker_order(figure, indices):
    """Keep observation fills visible over coincident explicit comparison markers."""
    if any(item.validation is not None for item in figure.series):
        return sorted(indices, key=lambda i: figure.series[i].validation is not None)
    return indices


def _point_indices(item, xs, ys, valid, window, limit):
    if item.validation is not None:
        # Restrict only display sampling to the viewport. Selection uses every recorded row.
        valid = (valid & (xs >= max(0., window.x0)) & (xs <= min(1., window.x1))
                 & (ys >= max(0., window.y0)) & (ys <= min(1., window.y1)))
    return marker_indices(np.flatnonzero(valid), ys, limit, item.validation)


def _observation_marker(scene, item, index, x, y, color, tag):
    fill = "none" if item.validation[index] else "solid"
    _marker_drawing(scene, x, y, max(3., item.size)*scene.scale, item.marker,
                    color, fill, tag, scene.background)


def _draw_lines(scene, view, box, colors, budget):
    s = scene.scale
    window = view.window
    figure = view.figure
    for series_index, item in enumerate(figure.series):
        if item.line == "none":
            continue
        xs, ys, valid = view.projected[series_index]
        if not valid.any():
            continue
        color = _series_color(colors, series_index, item.color)
        edges = np.flatnonzero(np.diff(np.r_[False, valid, False]))
        limits = max(20, budget//max(1, len(figure.series)))
        for lo, hi in edges.reshape(-1, 2):
            indices = np.arange(lo, hi)
            if len(indices) > limits:
                indices = extrema(indices, ys, limits)
            x_values, y_values = xs[indices], ys[indices]
            if item.smooth and len(indices) >= 3:
                x_values, y_values = _chaikin(x_values, y_values, 2)
            _draw_stroke(scene, x_values, y_values, box, window, color,
                         max(.75, item.width), _dash(item.line), "line")
    for series_index in _marker_order(figure, range(len(figure.series))):
        item = figure.series[series_index]
        if item.marker == "none":
            continue
        xs, ys, valid = view.projected[series_index]
        limits = max(40, 2400//max(1, len(figure.series)))
        indices = _point_indices(item, xs, ys, valid, window, limits)
        if not len(indices):
            continue
        color = _series_color(colors, series_index, item.color)
        for point_index in indices:
            fx, fy = float(xs[point_index]), float(ys[point_index])
            if not window.covers(fx, fy) or not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
                continue
            px, py = window.pixels(box, fx, fy)
            if item.validation is not None:
                _observation_marker(scene, item, point_index, px, py, color, "point")
            else:
                _marker_drawing(scene, px, py, item.size*s, item.marker, color,
                                item.fill, "point")


def _draw_bars(scene, view, box, colors):
    figure = view.figure
    s = scene.scale
    for series_index, item in enumerate(figure.series):
        color = _series_color(colors, series_index, item.color)
        visible = view.projected[series_index][2]
        for point_index in np.flatnonzero(visible):
            rectangle = view._bar_pixels(box, series_index, int(point_index))
            if rectangle is None:
                continue
            scene.rect(rectangle, color if item.fill == "solid" else "", color,
                       "bar", thickness=max(.75, item.width))
    for series_index, item in enumerate(figure.series):
        selected = view.selection.get(series_index)
        if selected is None:
            continue
        indices = np.flatnonzero(selected & view.projected[series_index][2])
        limits = max(50, 3000//max(1, len(figure.series)))
        if len(indices) > limits:
            indices = extrema(indices, view.projected[series_index][1], limits)
        for point_index in indices:
            rectangle = view._bar_pixels(box, series_index, int(point_index))
            if rectangle is None:
                continue
            scene.rect(rectangle.inset(-1.5*s, -1.5*s), "", colors.fg, "selected",
                       thickness=1.8)


def _draw_selected_points(scene, view, box, colors):
    if not view.selection:
        return
    s = scene.scale
    window = view.window
    selected_series = (i for i in view.selection if 0 <= i < len(view.figure.series))
    for series_index in _marker_order(view.figure, selected_series):
        selected = view.selection[series_index]
        item = view.figure.series[series_index]
        xs, ys, valid = view.projected[series_index]
        indices = _point_indices(item, xs, ys, valid & selected, window, 2500)
        color = _series_color(colors, series_index, item.color)
        for point_index in indices:
            fx, fy = float(xs[point_index]), float(ys[point_index])
            if not window.covers(fx, fy) or not (0.0 <= fx <= 1.0 and 0.0 <= fy <= 1.0):
                continue
            px, py = window.pixels(box, fx, fy)
            radius = max(5.0*s, (item.size+2.5)*s)
            scene.dot(px, py, radius, "", colors.fg, tag="selected", thickness=1.8)
            if item.validation is not None:
                _observation_marker(scene, item, point_index, px, py, color, "selected")
            else:
                scene.dot(px, py, max(1.6*s, radius*.36), color, tag="selected")


def _figure_panel(scene, view, index, outer, t, colors, multiple, focused, budget):
    s = scene.scale
    scene.panel_tag = f"plot-panel-{index+1}"
    if multiple:
        scene.rect(outer, colors.bg, colors.primary if focused else colors.border, "frame")
    figure = view.figure
    title = display_text(view.title(t, index, multiple)) if (figure.title or multiple) else ""
    title_height = 21*s if title else 0.0
    if title:
        scene.text(outer.left+8*s, outer.top+12*s, title, colors.fg, "w", bold=True,
                   width=outer.width-16*s, tag="title")
    groups = _group_labels(figure.series, t)
    labels = groups + tuple(display_text(series_label(view, i, t)) for i in range(len(figure.series)))
    area = Box(outer.left+4*s, outer.top+2*s+title_height,
               outer.right-4*s, outer.bottom-4*s)
    if area.width <= 0 or area.height <= 0:
        return Frame(index, outer, outer, None, ())
    rows, default_legend, visible, reserve = _legend_plan(
        scene, view, labels, figure.legend, area)
    left_reserve, right_reserve, top_reserve, bottom_reserve = reserve
    plot_left = area.left+left_reserve
    plot_right = area.right-right_reserve
    plot_top = area.top+top_reserve
    plot_bottom = area.bottom-bottom_reserve
    x_caption = display_text(_axis_caption(figure.xlabel, figure.xscale))
    y_caption = display_text(_axis_caption(figure.ylabel, figure.yscale))
    y_caption_space = 14*s if y_caption else 0.0
    bottom_space = (40*s if x_caption else 24*s)
    bottom = plot_bottom-bottom_space
    if not view.has_data:
        message = display_text(t("plot_no_data"))
        scene.text((area.left+area.right)/2, (area.top+area.bottom)/2, message,
                   colors.secondary, width=max(1, area.width-8*s), tag="label")
        return Frame(index, outer, outer, None, ())
    y_count = max(2, min(8, int(max(1, bottom-plot_top-y_caption_space)/(30*s))))
    ticks_y = _visible_ticks(view.y_axis, view.window, figure.yreverse, y_count)
    label_width = max((scene.measure(label, 11) for _, label in ticks_y), default=16*s)
    left = plot_left+min(plot_right-plot_left-12*s, max(32*s, label_width+11*s))
    right = plot_right-7*s
    top = plot_top+y_caption_space
    box = Box(left, top, right, bottom)
    if box.width < 30*s or box.height < 12*s:
        return Frame(index, outer, outer, None, ())
    if figure.kind == "bar":
        ticks_x = _category_ticks(scene, view, box)
    else:
        ticks_x = _visible_ticks(
            view.x_axis, view.window, figure.xreverse,
            max(2, min(8, int(box.width/(58*s)))),
        )
    center = (box.left+box.right)/2
    half = max(1.0, min(center-outer.left, outer.right-center)-6*s)
    wide_caption = min(outer.width-12*s, half*2)
    caption_y = box.bottom+31*s
    caption_width = box.width
    if default_legend is None:
        caption_width = wide_caption
    else:
        desired_y = max(caption_y, default_legend.bottom+14*s)
        if desired_y <= outer.bottom-4*s:
            caption_y = desired_y
            caption_width = wide_caption
        elif default_legend.bottom <= box.bottom+19*s:
            caption_width = wide_caption
    _draw_axes(scene, view, box, outer, ticks_x, ticks_y, colors, x_caption, y_caption,
               caption_y=caption_y, caption_width=caption_width)
    if figure.kind == "bar":
        _draw_bars(scene, view, box, colors)
    else:
        _draw_lines(scene, view, box, colors, budget)
        _draw_selected_points(scene, view, box, colors)
    legend = _place_legend(default_legend, outer, view.legend_offset) \
        if default_legend is not None else None
    _draw_legend(scene, view, legend, rows, colors, groups)
    return Frame(index, outer, box, legend, labels, visible)


def _figure_layout(scene, views, current):
    count = len(views)
    width, height, scale = scene.width, scene.height, scene.scale
    gap = max(6.0, round(8*scale))
    has_legend = any(
        view.figure.legend != "none" and view.figure.series for view in views
    )
    minimum_width = (280.0 if has_legend else 220.0)*scale
    minimum_height = 150.0*scale
    max_cols = min(
        4, count,
        max(1, int((width+gap)//(minimum_width+gap))),
    )
    footer = 17*scale+gap
    available_height = height
    max_rows = min(
        4, count,
        max(1, int((available_height+gap)//(minimum_height+gap))),
    )
    capacity = max_cols*max_rows
    if count > capacity:
        available_height = max(1.0, height-footer)
        max_rows = min(
            4, count,
            max(1, int((available_height+gap)//(minimum_height+gap))),
        )
        capacity = max_cols*max_rows
    first = current//capacity*capacity
    last = min(count, first+capacity)
    shown = last-first
    # Balance a partially populated page (in particular the four trial diagrams).
    cols = min(max_cols, max(1, shown))
    rows = min(max_rows, max(1, (shown+cols-1)//cols))
    cols = (shown+rows-1)//rows
    cell_width = (width-gap*(cols-1))/cols
    cell_height = (available_height-gap*(rows-1))/rows
    for offset, index in enumerate(range(first, last)):
        row, column = divmod(offset, cols)
        x = column*(cell_width+gap)
        y = row*(cell_height+gap)
        yield index, Box(x+1, y+1, x+cell_width-1, y+cell_height-1)


def render(canvas, views, active, family, colors, t, error=None):
    """Render figure pages into one Scene and a mapping of visible frames."""
    width, height = canvas.winfo_width(), canvas.winfo_height()
    if width < 155 or height < 85:
        return None, {}
    dpi = max(.75, min(3., canvas.winfo_fpixels("1i")/96))
    scale = min(dpi, max(.8, height/100), max(.8, width/180))
    scene = Scene(canvas, width, height, family, colors.bg, scale)
    frames = {}
    if not views:
        scene.text(width/2, height/2, t(error or "plot_no_data"), colors.secondary,
                   width=width-20*scale)
        return scene, frames
    cells = list(_figure_layout(scene, views, active))
    if not cells:
        return scene, frames
    scene.scale = min(scale, max(.8, cells[0][1].width/207),
                      max(.8, cells[0][1].height/130))
    budget = max(220, 3200//len(cells))
    for index, rect in cells:
        frames[index] = _figure_panel(scene, views[index], index, rect, t, colors,
                                      len(views) > 1, index == active, budget)
    if len(views) > len(cells):
        scene.text(width/2, height-2*scene.scale,
                   f"{cells[0][0]+1}-{cells[-1][0]+1} / {len(views)}",
                   colors.secondary, "s", size=11, tag="page")
    return scene, frames


def _numeric_text(value):
    number = _number(value)
    return number if number is not None else None


def tsv(views, t, selected=False):
    """Export every recorded figure point, or only selected records, as tab-delimited text."""
    if not views:
        raise PlotIssue("plot_no_data")
    headers = (t("plot_panel"), t("title"), t("plot_series"), "category", "X", "Y")
    stream = StringIO(newline="")
    writer = csv.writer(stream, delimiter="\t", lineterminator="\r\n")
    writer.writerow([tables._safe(value) for value in headers])
    count = 0
    size = 0
    for figure_index, view in enumerate(views, 1):
        for series_index, item in enumerate(view.figure.series):
            mask = view.selection.get(series_index) if selected else None
            if selected and mask is None:
                continue
            size = max(len(item.x), len(item.y))
            for point_index in range(size):
                if selected and not mask[point_index]:
                    continue
                category = (view.categories[point_index]
                            if view.figure.kind == "bar" and point_index < len(view.categories)
                            else None)
                values = (
                    figure_index,
                    view.figure.title,
                    series_label(view, series_index, t),
                    category,
                    _numeric_text(item.x[point_index]) if point_index < len(item.x) else None,
                    _numeric_text(item.y[point_index]) if point_index < len(item.y) else None,
                )
                safe = [tables._safe(value) for value in values]
                writer.writerow(safe)
                count += 1
                size += sum(len(value.encode("utf-8"))+1 for value in safe)
                if stream.tell() > documents.MAX_BYTES or size > documents.MAX_BYTES:
                    raise PlotIssue("plot_export_limit")
    if not count:
        raise PlotIssue("plot_select_data" if selected else "plot_no_data")
    text = stream.getvalue()
    if len(text.encode("utf-8-sig")) > documents.MAX_BYTES:
        raise PlotIssue("plot_export_limit")
    return text
