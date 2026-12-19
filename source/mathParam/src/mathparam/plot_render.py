"""Responsive chart layout on one existing canvas. The drawing is also the image export."""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from .plot_geometry import Box
from .plot_geometry import _fraction, lines, marker_indices
from .plot_surface import Scene
from .report import number


@dataclass(frozen=True, slots=True)
class Frame:
    index: int
    outer: Box
    axes: Box
    legend: Box | None
    legend_labels: tuple[str, ...]
    legend_visible: int = 0


def _layout(scene, count, current):
    w, h, dpi = scene.width, scene.height, scene.scale
    gap = max(5, round(8*dpi))
    candidates = []
    for cols in range(1, min(4, count, max(1, int(w/(170*dpi))))+1):
        rows = min(4, max(1, int(h/(138*dpi))), math.ceil(count/cols))
        shown = min(count, cols*rows)
        shape = w*rows/(h*cols)
        penalty = abs(math.log(shape/1.75))+.75*(cols*rows-shown)/max(1, rows-1)
        candidates.append(((shown, -penalty), cols, rows))
    _, cols, rows = max(candidates)
    capacity = cols*rows
    first = current//capacity*capacity
    last = min(count, first+capacity)
    if count > capacity:
        h -= 17*dpi
    cw, ch = (w-gap*(cols-1))/cols, (h-gap*(rows-1))/rows
    for index in range(first, last):
        r, c = divmod(index-first, cols)
        x, y = c*(cw+gap), r*(ch+gap)
        yield index, Box(x+1, y+1, x+cw-1, y+ch-1)


def _colors(theme, count):
    # The two primary series always use the selected theme. Distinct additional hues
    # make the table or column identity visible when plotting several responses.
    palette = [theme.primary, theme.success, "#9D65C9", "#D07932", "#218FA6",
               "#DC586B", "#64804A", "#A45889", "#6674D4", "#CB9342"]
    return [palette[i % len(palette)] for i in range(count)]


def _layer_palette(theme, layers):
    groups = []
    result = []
    for layer in layers:
        curve = layer.curve
        if layer.role == "observed":
            group = (curve.source.index, curve.column, "observed")
        elif layer.role in ("predicted", "trajectory"):
            group = (curve.source.index, curve.column, "model")
        else:
            group = (curve.source.index, curve.column, layer.role)
        if group not in groups:
            groups.append(group)
        result.append(_colors(theme, len(groups))[groups.index(group)])
    return result


def _label(layer, view, t):
    role = layer.role
    if role == "trajectory":
        name = (layer.curve.source.title(t) if view.panel.layout == "slot"
                else layer.curve.y_label(t))
        return f"{name} · {t('prediction_trajectory')}"
    key = {"scan": "scan_values", "simulation": "simulation", "trace": "plot_trace",
           "xy": "plot_mode_xy", "raw": "plot_series"}.get(role, role)
    if len(view.projection.curves) == 1:
        return t(key)
    name = (layer.curve.source.title(t) if view.panel.layout == "slot"
            else layer.curve.y_label(t))
    if role in ("observed", "predicted"):
        return f"{name} · {t(key)}"
    return name


def _heading(view, t, multiple):
    data = view.projection
    if not data.curves:
        return view.panel.title(t)
    first = data.curves[0]
    title = first.y_label(t)
    if len(data.curves) > 1:
        title = view.panel.title(t)
    elif multiple or first.source.name:
        title = f"{first.source.title(t)} · {title}"
    if view.mode == "residual":
        title += " · "+t("residual")
    elif view.mode == "xy" and first.comparison:
        title += " · "+t("predicted")
    if data.y_axis:
        title = data.y_axis.title(title)
    return title


def _legend_layout(scene, labels, outer, heading, start):
    s = scene.scale
    unit = min(12*s, outer.width*.03)
    available = outer.width-2*unit
    h = 19*s
    # A small chart has room for a single legend row. Taller panels can wrap.
    row_count = 2 if outer.height > 210*s else 1
    compact = outer.height < 114*s
    item_cap = max(30*s, min(185*s, (available-6*s)/(2 if len(labels)>1 else 1)))
    items = []
    for k in range(len(labels)):
        i = (k+start) % len(labels)
        label = labels[i]
        clipped = scene.fit(label, item_cap-26*s, 11)
        items.append((i, clipped, min(item_cap, scene.measure(clipped, 11)+26*s)))
    total = sum(q[2] for q in items)+6*s
    title_space = min(scene.measure(heading, 12, True)+8*s, available*.42)
    inline = total+title_space <= available
    if compact:
        inline = True
    limit = available if not inline else max(42*s, available-title_space)
    if len(items) <= 2 and total > limit:
        # Retain both keys on a narrow graph. Shorten individual captions, never drop a series.
        each = (limit-6*s)/len(items)
        items = [(i, scene.fit(label, each-21*s, 11), min(width, each)) for i, label, width in items]
    rows = [[]]
    width = 6*s
    for item in items:
        if width+item[2] > limit+1e-6 and rows[-1]:
            if len(rows) >= row_count or inline:
                break
            rows.append([])
            width = 6*s
        i, label, size = item
        if size > limit-6*s:
            size = max(0, limit-6*s)
            label = scene.fit(label, size-26*s, 11)
        rows[-1].append((i, label, size))
        width += size
    hidden = len(items)-sum(map(len, rows))
    if hidden:
        room = 6*s+sum(q[2] for q in rows[-1])
        while len(rows[-1]) > 1 and room+34*s > limit:
            room -= rows[-1].pop()[2]
            hidden += 1
        if room+34*s > limit:
            j, label, _ = rows[-1][0]
            size = max(0.,limit-40*s)
            rows[-1][0] = (j, scene.fit(label, size-21*s, 11), size)
        rows[-1].append((-1, f"+{hidden}", min(34*s, limit)))
    w = min(available, 6*s+max(sum(q[2] for q in r) for r in rows))
    height = len(rows)*h+2*s
    x = outer.right-unit-w
    y = outer.top+(3 if inline else 22)*s
    legend = Box(x, y, x+w, y+height)
    title_width = max(0., x-outer.left-2*unit) if inline else available
    return rows, legend, title_width, len(items)-hidden


def _place_legend(box, outer, offset):
    if offset is None:
        return box
    x = outer.left + max(0., outer.width-box.width)*offset[0]
    y = outer.top + max(0., outer.height-box.height)*offset[1]
    return Box(x, y, x+box.width, y+box.height)


def _group_labels(series, t):
    return (t("fit"), t("validation")) if any(s.validation is not None for s in series) else ()


def _group_key(scene, index, x, y, colors):
    scene.dot(x, y, 3.5*scene.scale, colors.bg if index else colors.fg, colors.fg,
              tag="legend", thickness=1.25)


def _draw_legend(scene, view, rectangle, rows, palette, colors, groups):
    s = scene.scale
    scene.rect(rectangle, colors.bg, colors.border if view.legend_offset is not None else "", "legend")
    for i, row in enumerate(rows):
        y = rectangle.top + (10+19*i)*s
        x = rectangle.left+3*s
        for j, label, width in row:
            if j < 0:
                scene.text(x+width/2, y, label, colors.secondary, size=11, tag="legend")
            elif j < len(groups):
                _group_key(scene, j, x+8*s, y, colors)
            else:
                j -= len(groups)
                layer = view.projection.layers[j]
                if layer.line:
                    scene.line(x+2*s, y, x+15*s, y, color=palette[j], thickness=2, tag="legend",
                               dash=(4, 3) if layer.role == "observed" else None)
                elif layer.role == "predicted" and layer.curve.has_trajectory:
                    scene.dot(x+8*s, y, 3.5*s, colors.bg, palette[j], tag="legend",
                              square=True, thickness=1.35)
                else:
                    scene.dot(x+8*s, y, 3.5*s, palette[j], tag="legend", square=layer.role == "predicted")
            if j >= 0:
                scene.text(x+19*s, y, label, colors.fg, "w", size=11,
                           width=width-21*s, tag="legend")
            x += width


def _draw_axes(scene, view, box, outer, ticks_x, ticks_y, colors, t):
    s = scene.scale
    window = view.window
    for u, label in ticks_y:
        _, y = window.pixels(box, 0, u)
        if view.grid:
            scene.line(box.left, y, box.right, y, color=colors.border, tag="grid")
        else:
            scene.line(box.left-3*s, y, box.left, y, color=colors.secondary, tag="axis")
        scene.text(box.left-6*s, y, label, colors.secondary, "e", size=11,
                   width=box.left-outer.left-7*s, tag="tick")
    last_end = outer.left
    for u, label in ticks_x:
        x, _ = window.pixels(box, u, 0)
        if view.grid:
            scene.line(x, box.top, x, box.bottom, color=colors.border, tag="grid")
        else:
            scene.line(x, box.bottom, x, box.bottom+3*s, color=colors.secondary, tag="axis")
        width = min(scene.measure(label, 11), max(30*s, box.width*.45))
        cx = min(outer.right-width/2-2*s, max(outer.left+width/2+2*s, x))
        if cx-width/2 > last_end:
            scene.text(cx, box.bottom+10*s, label, colors.secondary, size=11,
                       width=width+1, tag="tick")
            last_end = cx+width/2+4*s
    scene.line(box.left, box.top, box.left, box.bottom, box.right, box.bottom,
               color=colors.secondary, tag="axis")
    if box.bottom+26*s <= outer.bottom:
        x_label = view.projection.curves[0].x_label(t)
        caption = view.projection.x_axis.title(x_label)
        scene.text((box.left+box.right)/2, outer.bottom-4*s, caption, colors.secondary,
                   "s", size=11, width=box.width, tag="axis")


def _guide(scene, view, box, colors):
    data, window = view.projection, view.window
    if view.mode == "residual" and data.y_axis.scale == "linear":
        y = _fraction(0., data.y_axis.low, data.y_axis.high)
        if window.y0 <= y <= window.y1:
            _, py = window.pixels(box, 0., y)
            scene.line(box.left, py, box.right, py, color=colors.secondary, dash=(5, 3), tag="guide")
    if view.mode != "xy" or not any(c.comparison for c in data.curves):
        return
    ax, ay = data.x_axis, data.y_axis
    lo, hi = max(ax.raw_low, ay.raw_low), min(ax.raw_high, ay.raw_high)
    if not lo < hi:
        return
    # Marker of perfect agreement, sampled in the users' original units.
    if ax.scale != "linear" or ay.scale != "linear":
        with np.errstate(all="ignore"):
            values = np.geomspace(lo, hi, 33)
        values = values[np.isfinite(values) & (values > 0)]
    else:
        values = np.array([lo, hi])
    valid = np.ones(len(values), dtype=bool)
    x, y = ax.project(values, valid), ay.project(values, valid)
    for i in range(1, len(values)):
        clipped = window.clip(x[i-1], y[i-1], x[i], y[i])
        if clipped:
            a, b = clipped
            scene.line(*window.pixels(box, *a), *window.pixels(box, *b),
                       color=colors.secondary, dash=(4, 3), tag="guide")


def _series(scene, view, box, palette, colors, budget):
    s = scene.scale
    limit = max(8, int(budget/max(1, len(palette))))
    markers, grouped = [], []
    for j, layer in enumerate(view.projection.layers):
        validation = layer.validation
        if validation is not None:
            grouped.append((j, layer, validation))
        elif not layer.line:
            markers.append((j, layer, None))
        if not layer.line:
            continue
        for points in lines(layer, box, view.window, limit):
            if len(points) == 2:
                if validation is None:
                    scene.dot(*points, 3*s, palette[j], colors.bg, tag="point")
            else:
                scene.line(*points, color=palette[j], thickness=1.85,
                           dash=(5, 3) if layer.role == "observed" else None)
    # Put grouped observations over coincident predictions, including in line-line mode.
    markers.extend(grouped)
    for j, layer, validation in markers:
        indices = np.flatnonzero(layer.inside(view.window))
        radius = (3.6 if len(indices) < 100 else 2.1)*s
        hollow = layer.role == "predicted" and layer.curve.has_trajectory
        for idx in marker_indices(indices, layer.y, limit, validation):
            x, y = view.window.pixels(box, layer.x[idx], layer.y[idx])
            if validation is not None:
                scene.dot(x, y, max(3*s, radius), colors.bg if validation[idx] else palette[j],
                          palette[j], thickness=1.25)
            elif hollow:
                scene.dot(x, y, max(3.3*s, radius), colors.bg, palette[j],
                          square=True, thickness=1.35)
            else:
                scene.dot(x, y, radius, palette[j], colors.bg if radius > 2.5 else "",
                          square=layer.role == "predicted")
    for j, layer in enumerate(view.projection.layers):
        selected = view.selection.get(layer.curve.key)
        if selected is None:
            continue
        indices = np.flatnonzero(layer.inside(view.window) & selected)
        validation = layer.curve.validation
        grouped_marker = layer.validation is not None
        for idx in marker_indices(indices, layer.y, limit, validation):
            x, y = view.window.pixels(box, layer.x[idx], layer.y[idx])
            scene.dot(x, y, 5.3*s, "", colors.fg, tag="selected", thickness=1.8)
            if grouped_marker:
                scene.dot(x, y, 3*s, colors.bg if validation[idx] else palette[j],
                          palette[j], tag="selected", thickness=1.25)
            elif validation is None or not validation[idx]:
                scene.dot(x, y, 2*s, colors.primary, tag="selected")


def _panel(scene, view, index, outer, t, colors, multiple, focused, budget):
    s = scene.scale
    scene.panel_tag = f"plot-panel-{index+1}"
    if multiple:
        scene.rect(outer, colors.bg, colors.primary if focused else colors.border, "frame")
    projection = view.projection
    groups = _group_labels(projection.layers, t)
    labels = groups + tuple(_label(layer, view, t) for layer in projection.layers)
    title = _heading(view, t, multiple)
    if view.selected_count:
        title += f" · {t('selected')} {view.selected_count}"
    if not labels:
        scene.text(outer.left+8*s, outer.top+13*s, title, colors.fg, "w", bold=True,
                   width=outer.width-16*s, tag="title")
        scene.text((outer.left+outer.right)/2, (outer.top+outer.bottom)/2, t("plot_no_data"),
                   colors.secondary, width=outer.width-10*s)
        return Frame(index, outer, outer, None, ())
    palette = _layer_palette(colors, view.projection.layers)
    rows, default, title_width, visible = _legend_layout(scene, labels, outer, title, view.legend_start)
    scene.text(outer.left+8*s, outer.top+13*s, title, colors.fg, "w", bold=True,
               width=title_width, tag="title")
    top = default.bottom+7*s
    bottom = outer.bottom - (35 if outer.height >= 116*s else 21)*s
    window = view.window
    ticks_y = projection.y_axis.ticks(window.y0, window.y1, max(2, min(6, int((bottom-top)/(32*s)))))
    label_width = max((scene.measure(value, 11) for _, value in ticks_y), default=16)
    left = outer.left+min(outer.width*.28, max(33*s, label_width+12*s))
    right = outer.right-12*s
    box = Box(left, top, right, bottom)
    if box.width < 38*s or box.height < 12*s:
        return Frame(index, outer, outer, None, ())
    ticks_x = projection.x_axis.ticks(window.x0, window.x1, max(2, min(7, int(box.width/(60*s)))),
                                      integers=projection.curves[0].x_column == 0)
    _draw_axes(scene, view, box, outer, ticks_x, ticks_y, colors, t)
    _guide(scene, view, box, colors)
    _series(scene, view, box, palette, colors, budget)
    legend = _place_legend(default, outer, view.legend_offset)
    _draw_legend(scene, view, legend, rows, palette, colors, groups)
    return Frame(index, outer, box, legend, labels, visible)


def _fallback(scene, row, t, colors, error):
    x, y, s = scene.width/2, scene.height/2, scene.scale
    point = (row.get("point") or row.get("best_candidate")) if row else None
    if error or not row or row.get("diagnostic") or not point:
        scene.text(x, y, t(error or ("plot_no_data" if row and row.get("scan") else "result_hint")),
                   colors.secondary, width=scene.width-20)
        return
    names = row.get("parameter_names") or ()
    values = point.get("parameters") or ()
    if not names or not values:
        value = point.get("value")
        if value is None:
            value = point.get("objective")
        label = t("matrix") if isinstance(value, (list, tuple)) and len(value)>12 else number(value)
        scene.text(x, y, label if len(label) < 64 else t("matrix"), colors.primary,
                   size=24, bold=True, width=scene.width-16)
        return
    count = min(len(values), len(names), max(1, int((scene.height-10)/(26*s))))
    maxval = max(map(abs, values)) or 1
    scene.line(x, 3, x, scene.height-3, color=colors.border, tag="axis")
    for i in range(count):
        cy = (i+.5)*scene.height/count
        scene.text(7, cy, names[i], colors.fg, "w", width=x*.46)
        end = x+.25*scene.width*(values[i]/maxval)
        scene.line(x, cy, end, cy, color=colors.primary, thickness=6, tag="bar")
        scene.text(scene.width-7, cy, number(values[i], 6), colors.fg, "e", width=x*.46)
    if count < len(values):
        scene.text(scene.width-5, scene.height-2, "…", colors.secondary, "se")


def render(canvas, views, active, row, family, colors, t, error=None):
    width, height = canvas.winfo_width(), canvas.winfo_height()
    if width < 155 or height < 85:
        return None, {}
    dpi = max(.75, min(3., canvas.winfo_fpixels("1i")/96))
    scale = min(dpi, max(.8, height/100), max(.8, width/180))
    scene = Scene(canvas, width, height, family, colors.bg, scale)
    frames = {}
    if not views:
        _fallback(scene, row, t, colors, error)
    else:
        cells = list(_layout(scene, len(views), active))
        scene.scale = min(scale, max(.8, cells[0][1].width/207), max(.8, cells[0][1].height/130))
        budget = max(200, 2800//len(cells))
        for index, rect in cells:
            frames[index] = _panel(scene, views[index], index, rect, t, colors,
                                   len(views)>1, index==active, budget)
        if len(views)>len(cells):
            scene.text(width/2, height-2*scale, f"{cells[0][0]+1}–{cells[-1][0]+1} / {len(views)}",
                       colors.secondary, "s", size=11, tag="page")
    return scene, frames
