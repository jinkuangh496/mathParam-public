"""Build recorded figure specifications from presentation declarations and result data.

Public API: ``build(row, language="zh_CN")`` returns a list of ``row["figures"]``
dictionaries understood by :mod:`mathparam.figure_render`. The input row is
never mutated. Unavailable source columns and invalid numeric values are kept
as gaps rather than synthesized.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import math
import numbers
import unicodedata
from time import perf_counter

import numpy as np

from . import figure_labels, i18n
from .logging_api import get_logger
from .report import number

__all__ = ["build"]
log = get_logger(__name__)

_MISSING = object()
_SOURCES = {
    "observed": "observed",
    "predicted": "predicted",
    "predictions": "predicted",
    "aligned": "aligned",
    "residual": "residual",
    "residuals": "residual",
}
_SOURCE_MAPS = {
    "observed": ("observed",),
    "predicted": ("predicted", "predictions"),
    "aligned": ("aligned",),
    "residual": ("residual", "residuals"),
}
_STYLE_META = frozenset(("kind", "title", "line", "end_line"))
_LEGENDS = frozenset(("right", "left", "top", "bottom", "none"))
_SCALES = frozenset(("linear", "log10"))
_PLOTS = frozenset(("ranking", "individual", "combined", "sampleerror"))


def _language(code):
    return code if isinstance(code, str) and code in i18n.LANGUAGES else "zh_CN"


def _text(language, key):
    """Resolve an existing application message first, then a figure-only label."""
    if i18n.has_message(key):
        try:
            return i18n.tr(language, key)
        except (KeyError, ValueError):
            pass
    return figure_labels.tr(language, key)


def _finite(value):
    if value is None or isinstance(value, (bool, np.bool_)):
        return None
    if not isinstance(value, (numbers.Real, np.number)):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(result):
        return None
    return 0.0 if result == 0.0 else result


def _items(value):
    if isinstance(value, np.ndarray):
        if value.ndim != 1:
            return None
        return value.tolist()
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return list(value)
    return None


def _numeric_series(value):
    items = _items(value)
    if items is None:
        return None
    return [_finite(item) for item in items]


def _lookup(mapping, label):
    if not isinstance(mapping, Mapping):
        return _MISSING
    try:
        if label in mapping:
            return mapping[label]
    except TypeError:
        return _MISSING
    if isinstance(label, str):
        wanted = unicodedata.normalize("NFC", label)
        matches = [
            value for key, value in mapping.items()
            if isinstance(key, str) and unicodedata.normalize("NFC", key) == wanted
        ]
        if len(matches) == 1:
            return matches[0]
    return _MISSING


def _ratio(left, right):
    left_values = _numeric_series(left)
    right_values = _numeric_series(right)
    if left_values is None or right_values is None:
        return None
    size = max(len(left_values), len(right_values))
    result = []
    for index in range(size):
        a = left_values[index] if index < len(left_values) else None
        b = right_values[index] if index < len(right_values) else None
        if a is None or b is None or b == 0.0:
            result.append(None)
            continue
        try:
            value = a / b
        except (OverflowError, ZeroDivisionError):
            result.append(None)
            continue
        result.append(value if math.isfinite(value) else None)
    return result


def _expression(map_data, expression):
    if not isinstance(map_data, Mapping) or not isinstance(expression, str) or not expression.strip():
        return None
    wanted = expression.strip()
    direct = _lookup(map_data, wanted)
    if direct is not _MISSING:
        return _numeric_series(direct)
    parts = wanted.split("/")
    if len(parts) != 2:
        return None
    left_name, right_name = parts[0].strip(), parts[1].strip()
    if not left_name or not right_name:
        return None
    left = _lookup(map_data, left_name)
    right = _lookup(map_data, right_name)
    if left is _MISSING or right is _MISSING:
        return None
    return _ratio(left, right)


def _source_map(entry, source):
    for key in _SOURCE_MAPS[source]:
        value = entry.get(key)
        if isinstance(value, Mapping):
            return value
    return None


def _source_y(entry, source, expression):
    return _expression(_source_map(entry, source), expression)


def _source_x(entry, source, expression):
    observed = _source_map(entry, "observed")
    if source == "observed":
        return _expression(observed, expression)
    own = _expression(_source_map(entry, source), expression)
    if own:
        return own
    return _expression(observed, expression)


def _start_offset(spec):
    value = spec.get("start") if isinstance(spec, Mapping) else None
    if type(value) is int and value > 1:
        return value-1
    return 0


def _slice_series(x_values, y_values, offset):
    if offset:
        return list(x_values[offset:]), list(y_values[offset:])
    return list(x_values), list(y_values)


def _observation_groups(series, entry, x_name, y_name, offset):
    """Use the measured response, including q in q/p or p on the ISO horizontal axis."""
    selection = entry.get("selection")
    if not isinstance(selection, Mapping):
        return
    for expression in (y_name, x_name):
        name = expression.strip()
        parts = (name,) if _lookup(entry.get("observed"), name) is not _MISSING else name.split("/")
        for part in parts:
            channel = _lookup(selection, part.strip())
            if not isinstance(channel, Mapping):
                if part.strip() in entry.get("responses", ()):
                    return  # An unfiltered response must not inherit another column's mask.
                continue
            active, validation = _items(channel.get("active")), _items(channel.get("validation"))
            if active is not None and validation is not None and (
                    len(active) == len(validation) == len(series["y"]) + offset):
                series.update(active=active[offset:] if offset else active,
                              validation=validation[offset:] if offset else validation)
            return


def _styles(specs):
    styles = {}
    for spec in specs:
        if str(spec.get("kind", "")).casefold() != "style":
            continue
        title = spec.get("title")
        if not isinstance(title, str) or not title:
            continue
        merged = styles.setdefault(title, {})
        for key, value in spec.items():
            if key not in _STYLE_META:
                merged[key] = value
    return styles


def _cycle(values, index):
    if isinstance(values, (list, tuple)) and values:
        return values[index % len(values)]
    return None


def _template_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, (numbers.Real, np.number)) and not isinstance(value, (bool, np.bool_)):
        numeric = _finite(value)
        if numeric is not None:
            return number(numeric, 12)
    return None


def _render_template(template, values):
    """Replace only bare allow-listed placeholders; never evaluate attributes or format specs."""
    if not isinstance(template, str) or not template:
        return template if isinstance(template, str) else ""
    output = []
    index = 0
    while index < len(template):
        if template.startswith("{{", index):
            output.append("{")
            index += 2
            continue
        if template.startswith("}}", index):
            output.append("}")
            index += 2
            continue
        if template[index] == "{":
            end = template.find("}", index+1)
            if end < 0:
                output.append(template[index:])
                break
            key = template[index+1:end]
            if key in values:
                rendered = _template_text(values[key])
                if rendered is not None:
                    output.append(rendered)
                    index = end+1
                    continue
            output.append(template[index:end+1])
            index = end+1
            continue
        output.append(template[index])
        index += 1
    return "".join(output)


def _template_values(table, entry):
    state = entry.get("state") if isinstance(entry, Mapping) else None
    meta = entry.get("meta") if isinstance(entry, Mapping) else None
    state = state if isinstance(state, Mapping) else {}
    meta = meta if isinstance(meta, Mapping) else {}
    return {
        "name": table,
        "p0": _finite(_lookup(state, "p0")),
        "e0": _finite(_lookup(state, "e0")),
        "p_iso": _finite(_lookup(meta, "p_iso")),
        "e_iso": _finite(_lookup(meta, "e_iso")),
    }


def _enum(value, choices, default):
    if isinstance(value, str) and value in choices:
        return value
    return default


def _figure(spec, series, *, title, xlabel, ylabel, legend_default="right",
            kind=None, categories=None):
    source = spec if isinstance(spec, Mapping) else {}
    result = {
        "title": title,
        "xlabel": xlabel,
        "ylabel": ylabel,
        "legend": _enum(source.get("legend"), _LEGENDS, legend_default),
        "grid": source.get("grid") if type(source.get("grid")) is bool else True,
        "xscale": _enum(source.get("xscale"), _SCALES, "linear"),
        "yscale": _enum(source.get("yscale"), _SCALES, "linear"),
        "xreverse": source.get("xreverse") if type(source.get("xreverse")) is bool else False,
        "yreverse": source.get("yreverse") if type(source.get("yreverse")) is bool else False,
        "series": series,
    }
    if kind == "bar":
        for i, item in enumerate(series):
            item.update(fill="solid", color=("#5B9BD5", "#ED7D31")[i % 2])
    for key in ("xmin", "xmax", "ymin", "ymax"):
        if key in source:
            value = _finite(source[key])
            if value is not None:
                result[key] = value
    if kind == "bar":
        result["kind"] = "bar"
        result["categories"] = [str(name) for name in (categories or ())]
    return result


def _series_spec(table, source, x_values, y_values, explicit, style, index,
                 chart_label, values, language, *, color_index=None,
                 marker_index=None, auto_pair=False, paired_suffix=None):
    explicit = explicit if isinstance(explicit, Mapping) else {}
    color_index = index if color_index is None else color_index
    marker_index = index if marker_index is None else marker_index
    label = None
    shared_label = False
    if "label" in explicit:
        label = _render_template(explicit.get("label"), values)
    elif chart_label is not None:
        label = _render_template(chart_label, values)
        shared_label = True
    elif isinstance(style.get(f"{source}label"), str):
        label = _render_template(style[f"{source}label"], values)
    elif isinstance(style.get("label"), str):
        label = _render_template(style["label"], values)
        shared_label = True
    if label is None:
        source_label = _text(language, source)
        label = f"{table} · {source_label}" if table else source_label
    elif shared_label and paired_suffix:
        label = f"{label} · {paired_suffix}" if label else paired_suffix

    result = {"label": label, "x": list(x_values), "y": list(y_values)}

    color = explicit.get("color") if isinstance(explicit.get("color"), str) else None
    if color is None:
        if auto_pair:
            cycle = _cycle(style.get("colors"), color_index)
            if isinstance(cycle, str):
                color = cycle
            else:
                for key in ("observedcolor", "predictedcolor"):
                    if isinstance(style.get(key), str):
                        color = style[key]
                        break
        else:
            if isinstance(style.get(f"{source}color"), str):
                color = style[f"{source}color"]
            if color is None:
                cycle = _cycle(style.get("colors"), color_index)
                if isinstance(cycle, str):
                    color = cycle
    if color is not None:
        result["color"] = color

    marker = explicit.get("marker") if isinstance(explicit.get("marker"), str) else None
    if marker is None:
        if source == "observed":
            cycle = _cycle(style.get("markers"), marker_index)
            if isinstance(cycle, str):
                marker = cycle
        else:
            marker = "none"
    if marker is not None:
        result["marker"] = marker

    fill = explicit.get("fill") if isinstance(explicit.get("fill"), str) else style.get("markerfill")
    if isinstance(fill, str):
        result["fill"] = fill
    size = _finite(explicit.get("size")) if "size" in explicit else _finite(style.get("markersize"))
    if size is not None and size > 0:
        result["size"] = size
    line = explicit.get("line") if isinstance(explicit.get("line"), str) else style.get(source)
    if isinstance(line, str):
        result["line"] = line
    width_value = explicit.get("width") if "width" in explicit else (
        style.get(f"{source}width") if f"{source}width" in style else style.get("linewidth")
    )
    width = _finite(width_value)
    if width is not None and width >= 0:
        result["width"] = width
    smooth = explicit.get("smooth") if type(explicit.get("smooth")) is bool else style.get("smooth")
    if type(smooth) is bool:
        result["smooth"] = smooth
    return result


def _select_tables(spec, curve_data):
    tables = spec.get("tables")
    if isinstance(tables, (list, tuple)):
        selected = []
        for name in tables:
            if not isinstance(name, str):
                continue
            entry = _lookup(curve_data, name)
            if isinstance(entry, Mapping):
                selected.append((name, entry))
        return selected
    path = spec.get("path")
    if isinstance(path, str):
        selected = []
        for name, entry in curve_data.items():
            if not isinstance(name, str) or not isinstance(entry, Mapping):
                continue
            meta = entry.get("meta")
            if isinstance(meta, Mapping) and isinstance(meta.get("path"), str) \
                    and meta["path"] == path:
                selected.append((name, entry))
        return selected
    return [
        (name, entry) for name, entry in curve_data.items()
        if isinstance(name, str) and isinstance(entry, Mapping)
    ]


def _chart_figure(row, spec, styles, language):
    curve_data = row.get("curve_data")
    curve_data = curve_data if isinstance(curve_data, Mapping) else {}
    style_name = spec.get("style")
    style = styles.get(style_name, {}) if isinstance(style_name, str) else {}
    chart_label = spec.get("label") if "label" in spec else None
    offset = _start_offset(spec)
    series = []
    first_x = spec.get("x") if isinstance(spec.get("x"), str) else None
    first_y = spec.get("y") if isinstance(spec.get("y"), str) else None

    declared = spec.get("series")
    if isinstance(declared, (list, tuple)) and declared:
        table_indices = {}
        for item in declared:
            if not isinstance(item, Mapping):
                continue
            table = item.get("table")
            source = _SOURCES.get(str(item.get("source", "")).casefold())
            if not isinstance(table, str) or source is None:
                continue
            entry = _lookup(curve_data, table)
            if not isinstance(entry, Mapping):
                continue
            x_name, y_name = item.get("x"), item.get("y")
            x_values = _source_x(entry, source, x_name)
            y_values = _source_y(entry, source, y_name)
            if x_values is None or y_values is None:
                continue
            x_values, y_values = _slice_series(x_values, y_values, offset)
            if not x_values or not y_values:
                continue
            table_index = table_indices.setdefault(table, len(table_indices))
            values = _template_values(table, entry)
            series.append(_series_spec(
                table, source, x_values, y_values, item, style, len(series),
                chart_label, values, language, color_index=table_index,
                marker_index=table_index,
            ))
            if source == "observed":
                _observation_groups(series[-1], entry, x_name, y_name, offset)
            if first_x is None and isinstance(x_name, str):
                first_x = x_name
            if first_y is None and isinstance(y_name, str):
                first_y = y_name
    else:
        x_name, y_name = spec.get("x"), spec.get("y")
        if isinstance(x_name, str) and isinstance(y_name, str):
            for table_index, (table, entry) in enumerate(_select_tables(spec, curve_data)):
                values = _template_values(table, entry)
                resolved = {}
                for source in ("observed", "predicted"):
                    x_values = _source_x(entry, source, x_name)
                    y_values = _source_y(entry, source, y_name)
                    if x_values is None or y_values is None:
                        continue
                    # The start row addresses experimental records, not solver grid nodes.
                    x_values, y_values = _slice_series(x_values, y_values, offset if source == "observed" else 0)
                    if not x_values or not y_values:
                        continue
                    resolved[source] = (x_values, y_values)
                paired = "observed" in resolved and "predicted" in resolved
                for source in ("observed", "predicted"):
                    if source not in resolved:
                        continue
                    x_values, y_values = resolved[source]
                    suffix = _text(
                        language,
                        "measured_short" if source == "observed" else "predicted_short",
                    ) if paired else None
                    series.append(_series_spec(
                        table, source, x_values, y_values, {}, style, len(series),
                        chart_label, values, language, color_index=table_index,
                        marker_index=table_index, auto_pair=True,
                        paired_suffix=suffix,
                    ))
                    if source == "observed":
                        _observation_groups(series[-1], entry, x_name, y_name, offset)
    if not series:
        return None
    title = spec.get("title") if isinstance(spec.get("title"), str) else ""
    xlabel = spec.get("xlabel") if isinstance(spec.get("xlabel"), str) else (first_x or "")
    ylabel = spec.get("ylabel") if isinstance(spec.get("ylabel"), str) else (first_y or "")
    return _figure(spec, series, title=title, xlabel=xlabel, ylabel=ylabel,
                   legend_default="right")


def _maximize(row):
    for key in ("task", "goal"):
        value = row.get(key)
        if isinstance(value, str) and value.casefold() in ("maximize", "maximise", "max"):
            return True
    return row.get("maximize") is True


def _history_figure(row, spec, styles, language):
    raw_history = row.get("optimization_history")
    if not isinstance(raw_history, (list, tuple)):
        return None
    history = list(raw_history)
    offset = _start_offset(spec)
    if offset:
        history = history[offset:]
    if not history:
        return None
    x_field = spec.get("x") if isinstance(spec.get("x"), str) else "generation"
    y_field = spec.get("y") if isinstance(spec.get("y"), str) else "bestObjective"
    x_key = x_field.strip().casefold()
    y_key = y_field.strip().casefold()
    if x_key not in ("generation", "fe"):
        return None
    if y_key not in ("bestobjective", "objective"):
        return None

    x_values = []
    y_values = []
    best = None
    maximize = _maximize(row)
    for item in history:
        entry = item if isinstance(item, Mapping) else {}
        x_values.append(_finite(entry.get(x_key)))
        objective = _finite(entry.get("objective"))
        if y_key == "objective":
            y_values.append(objective)
            continue
        if objective is not None:
            if best is None or (objective > best if maximize else objective < best):
                best = objective
        y_values.append(best)
    if not any(value is not None for value in x_values):
        return None
    if not any(value is not None for value in y_values):
        return None

    series = {
        "label": _text(language, "objective" if y_key == "objective" else "best_objective"),
        "x": x_values,
        "y": y_values,
        "color": "#FF0000",
        "marker": "circle",
        "fill": "solid",
        "size": 3.0,
        "line": "dashed",
        "width": 0.75,
        "smooth": False,
    }
    style_name = spec.get("style")
    style = styles.get(style_name, {}) if isinstance(style_name, str) else {}
    if isinstance(style.get("label"), str):
        series["label"] = style["label"]
    line = style.get("predicted") if isinstance(style.get("predicted"), str) else style.get("observed")
    if isinstance(line, str):
        series["line"] = line
    marker = _cycle(style.get("markers"), 0)
    if isinstance(marker, str):
        series["marker"] = marker
    color = _cycle(style.get("colors"), 0)
    for key in ("predictedcolor", "observedcolor"):
        if isinstance(style.get(key), str):
            color = style[key]
            break
    if isinstance(color, str):
        series["color"] = color
    if isinstance(style.get("markerfill"), str):
        series["fill"] = style["markerfill"]
    size = _finite(style.get("markersize"))
    if size is not None and size > 0:
        series["size"] = size
    width_value = next(
        (style[key] for key in ("predictedwidth", "observedwidth", "linewidth")
         if key in style),
        None,
    )
    width = _finite(width_value)
    if width is not None and width >= 0:
        series["width"] = width
    if type(style.get("smooth")) is bool:
        series["smooth"] = style["smooth"]
    if isinstance(spec.get("label"), str):
        series["label"] = spec["label"]
    if isinstance(spec.get("color"), str):
        series["color"] = spec["color"]
    if isinstance(spec.get("marker"), str):
        series["marker"] = spec["marker"]
    if isinstance(spec.get("fill"), str):
        series["fill"] = spec["fill"]
    if isinstance(spec.get("line"), str):
        series["line"] = spec["line"]
    elif isinstance(spec.get("linestyle"), str):
        series["line"] = spec["linestyle"]
    explicit_size = _finite(spec.get("size"))
    if explicit_size is not None and explicit_size > 0:
        series["size"] = explicit_size
    explicit_width = _finite(spec.get("width"))
    if explicit_width is not None and explicit_width >= 0:
        series["width"] = explicit_width
    if type(spec.get("smooth")) is bool:
        series["smooth"] = spec["smooth"]

    title = spec.get("title") if isinstance(spec.get("title"), str) and spec.get("title") \
        else _text(language, "history_title")
    if isinstance(spec.get("xlabel"), str):
        xlabel = spec["xlabel"]
    else:
        xlabel = _text(language, "generation" if x_key == "generation" else "evaluations")
    if isinstance(spec.get("ylabel"), str):
        ylabel = spec["ylabel"]
    else:
        ylabel = _text(language, "objective" if y_key == "objective" else "best_objective")
    return _figure(spec, [series], title=title, xlabel=xlabel, ylabel=ylabel,
                   legend_default="none")


def _plot_title(base, part):
    return f"{base} · {part}" if base and part else (base or part)


def _sensitivity_rows(data):
    raw_indices = data.get("indices")
    if not isinstance(raw_indices, (list, tuple)):
        return []
    rows = []
    for order, raw in enumerate(raw_indices):
        if not isinstance(raw, Mapping):
            continue
        name = raw.get("name")
        name = name if isinstance(name, str) else ("" if name is None else str(name))
        rows.append({
            "name": name,
            "value": _finite(raw.get("value")),
            "raw": _finite(raw.get("raw")),
            "total": _finite(raw.get("total")),
            "x": _numeric_series(raw.get("x")),
            "y": _numeric_series(raw.get("y")),
            "order": order,
        })
    return rows


def _paired_values(x_values, y_values):
    size = max(len(x_values), len(y_values))
    x = list(x_values)+[None]*(size-len(x_values))
    y = list(y_values)+[None]*(size-len(y_values))
    return x, y


def _ranking_figure(title, rows, method, language):
    if not rows:
        return None
    x_positions = [float(index) for index in range(1, len(rows)+1)]
    if method in ("sobol", "scipysobol"):
        ordered = sorted(
            rows,
            key=lambda row: (
                row["total"] is None,
                -(row["total"] or 0.0),
                row["order"],
            ),
        )
        categories = [row["name"] for row in ordered]
        series = [
            {"label": _text(language, "first_order"), "x": list(x_positions),
             "y": [row["value"] for row in ordered]},
            {"label": _text(language, "total_effect"), "x": list(x_positions),
             "y": [row["total"] for row in ordered]},
        ]
        return _figure(
            {}, series, title=_plot_title(title, _text(language, "ranking")),
            xlabel=_text(language, "parameters"), ylabel=_text(language, "sensitivity"),
            legend_default="right", kind="bar", categories=categories,
        )
    ordered = sorted(
        rows,
        key=lambda row: (row["value"] is None, -(row["value"] or 0.0), row["order"]),
    )
    categories = [row["name"] for row in ordered]
    series = [{
        "label": _text(language, "sensitivity"),
        "x": list(x_positions),
        "y": [row["value"] for row in ordered],
    }]
    return _figure(
        {}, series, title=_plot_title(title, _text(language, "ranking")),
        xlabel=_text(language, "parameters"), ylabel=_text(language, "sensitivity"),
        legend_default="none", kind="bar", categories=categories,
    )


def _individual_figures(title, rows, language):
    figures = []
    for row in rows:
        x_values, y_values = row["x"], row["y"]
        if x_values is None or y_values is None or not x_values or not y_values:
            continue
        x_values, y_values = _paired_values(x_values, y_values)
        series = [{"label": row["name"], "x": x_values, "y": y_values}]
        figures.append(_figure(
            {}, series, title=_plot_title(title, row["name"]),
            xlabel=row["name"], ylabel=_text(language, "objective"),
            legend_default="none",
        ))
    return figures


def _combined_figure(title, rows, language):
    # Excel stores the original error on a logarithmic axis. Preserve the
    # untransformed samples for TSV export, even when a point is not drawable.
    series = []
    for row in rows:
        if row["x"] and row["y"]:
            x, y = _paired_values(row["x"], row["y"])
            series.append({"label": row["name"], "x": x, "y": y})
    if not series:
        return None
    return _figure(
        {"yscale": "log10"}, series, title=_plot_title(title, _text(language, "combined")),
        xlabel=_text(language, "parameter_value"), ylabel=_text(language, "objective"),
        legend_default="right",
    )


def _sample_error_figure(title, samples, language):
    if not samples:
        return None
    x = list(range(1, len(samples)+1))
    y = [_finite(s.get("objective")) if isinstance(s, Mapping) else None for s in samples]
    series = [{"label": _text(language, "objective_error"), "x": x, "y": y}]
    return _figure(
        {}, series, title=_plot_title(title, _text(language, "sample_error")),
        xlabel=_text(language, "sample_number"), ylabel=_text(language, "objective_error"),
        legend_default="none",
    )


def _sensitivity_figures(row, spec, language):
    lookup = row.get("sensitivities")
    if not isinstance(lookup, Mapping):
        return []
    title = spec.get("title") if isinstance(spec.get("title"), str) else ""
    data = _lookup(lookup, title)
    if not isinstance(data, Mapping):
        return []
    method = data.get("method") or spec.get("method") or "css"
    method = method.casefold() if isinstance(method, str) else "css"
    plots = spec.get("plots")
    if isinstance(plots, (list, tuple)):
        requested = []
        for item in plots:
            if isinstance(item, str) and item.casefold() in _PLOTS:
                key = item.casefold()
                if key not in requested:
                    requested.append(key)
    else:
        requested = []
    if not requested:
        requested = ["ranking"]

    rows = _sensitivity_rows(data)
    samples = data.get("samples") if isinstance(data.get("samples"), (list, tuple)) else []
    figures = []
    for plot in requested:
        if plot == "ranking":
            figure = _ranking_figure(title, rows, method, language)
            if figure is not None:
                figures.append(figure)
        elif plot == "individual":
            figures.extend(_individual_figures(title, rows, language))
        elif plot == "combined":
            figure = _combined_figure(title, rows, language)
            if figure is not None:
                figures.append(figure)
        elif plot == "sampleerror":
            figure = _sample_error_figure(title, samples, language)
            if figure is not None:
                figures.append(figure)
    return figures


def build(row, language="zh_CN"):
    """Convert ``row["presentation"]`` and recorded results into ``row["figures"]`` dictionaries."""
    started = perf_counter()
    if not isinstance(row, Mapping):
        log.info("figure build skipped figures=0 elapsed=%.4f", perf_counter()-started)
        return []
    language = _language(language)
    presentation = row.get("presentation")
    if not isinstance(presentation, Sequence) or isinstance(presentation, (str, bytes, bytearray)):
        log.info("figure build complete figures=0 styles=0 elapsed=%.4f", perf_counter()-started)
        return []
    specs = [spec for spec in presentation if isinstance(spec, Mapping)]
    styles = _styles(specs)
    figures = []
    for spec in specs:
        kind = str(spec.get("kind", "")).casefold()
        if kind == "chart":
            figure = _chart_figure(row, spec, styles, language)
            if figure is not None:
                figures.append(figure)
        elif kind == "historyplot":
            figure = _history_figure(row, spec, styles, language)
            if figure is not None:
                figures.append(figure)
        elif kind == "sensitivity":
            figures.extend(_sensitivity_figures(row, spec, language))
    log.info("figure build complete figures=%d styles=%d elapsed=%.4f",
             len(figures), len(styles), perf_counter()-started)
    return figures
