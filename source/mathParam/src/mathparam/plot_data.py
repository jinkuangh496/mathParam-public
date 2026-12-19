"""Read-only projections of recorded SDK results. This module never calls the solver."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

import numpy as np

MODES = ("point_point", "point_line", "line_line", "xy", "residual")
SCALES = ("auto", "linear", "ln", "log10")
TOOLS = ("pan", "select", "zoom")


class PlotIssue(ValueError):
    """A registered message key for the view's error callback."""

    def __init__(self, key):
        super().__init__(key)
        self.key = key


@dataclass(frozen=True, slots=True)
class Response:
    observed: np.ndarray
    predictions: np.ndarray
    residuals: np.ndarray
    weights: np.ndarray | None
    active: np.ndarray
    diagnostics: PointDiagnostic | None = None
    validation: np.ndarray | None = None


@dataclass(frozen=True, slots=True)
class PointDiagnostic:
    """Per-row interpolation evidence from the frozen prediction sampler."""

    call: int
    axis: str | None
    methods: tuple
    left_index: tuple
    right_index: tuple
    left_axis: tuple
    right_axis: tuple
    fraction: tuple


@dataclass(frozen=True, slots=True)
class Trajectory:
    """A dense model curve with its own coordinate axis and returned columns."""

    call: int
    table_id: int
    axis_name: str
    axis: np.ndarray | None
    values: dict[str, np.ndarray]
    method: str


@dataclass(frozen=True, slots=True)
class Source:
    index: int
    name: str
    columns: tuple[str, ...]
    numbers: np.ndarray
    raw: np.ndarray
    responses: dict[int, Response]
    kind: str = "table"
    localized: tuple[str | None, ...] = ()
    trajectories: tuple[Trajectory, ...] = ()
    virtual_columns: frozenset[str] = frozenset()

    def label(self, column, t):
        if column == 0:
            return t("plot_row_number")
        if column == -1:
            return t("observed")
        key = self.localized[column-1] if self.localized else None
        return t(key) if key else self.columns[column-1]

    def title(self, t):
        if self.kind in ("simulation", "scan", "trace"):
            return t({"simulation": "simulation", "scan": "scan_values", "trace": "plot_trace"}[self.kind])
        return self.name or f"{t('table')} {self.index}"

    def is_virtual(self, column):
        return 0 < column <= len(self.columns) and self.columns[column-1] in self.virtual_columns

    @property
    def prediction_axis(self):
        for trajectory in self.trajectories:
            if trajectory.axis is not None and trajectory.axis_name in self.columns:
                return self.columns.index(trajectory.axis_name)+1
        return 0


@dataclass(frozen=True, slots=True)
class Panel:
    """One chart in a grid. Each member gives a source and its default Y columns."""

    members: tuple[tuple[Source, tuple[int, ...]], ...]
    layout: str = "table"
    initial_x: int = 0

    def title(self, t):
        source, columns = self.members[0]
        if self.layout == "slot":
            return f"#{columns[0]} · {self.column_label(columns[0], t)}"
        return source.title(t)

    def column_label(self, column, t):
        labels = dict.fromkeys(src.label(column, t) for src, _ in self.members)
        return " / ".join(labels)

    def options(self, axis, comparison, t):
        # An override must apply to every member of an overlaid slot.
        size = min(len(src.columns) for src, _ in self.members)
        actual = [(j, self.column_label(j, t)) for j in range(1, size+1)
                  if axis != "x" or not any(src.is_virtual(j) for src, _ in self.members)]
        if axis == "x":
            return [(0, t("observed" if comparison else "plot_row_number")), *actual]
        model_default = self.layout in ("group", "slot") or not self.has_predictions
        return [(0, t("plot_default_series" if model_default else "plot_default_y")), *actual]

    @property
    def has_predictions(self):
        return any(np.isfinite(response.predictions).any()
                   for source, _ in self.members for response in source.responses.values())

    def selected(self, column):
        for source, defaults in self.members:
            targets = (column,) if column else defaults
            for target in targets:
                if not 1 <= target <= len(source.columns):
                    raise PlotIssue("plot_invalid_column")
                yield source, target


@dataclass(frozen=True, slots=True)
class Curve:
    """A full-resolution series. Boolean masks and row numbers retain source alignment."""

    source: Source
    column: int
    x_column: int
    x: np.ndarray
    primary: np.ndarray
    active: np.ndarray
    # (semantic role, draw as a line, recorded ordinate)
    layers: tuple[tuple[str, bool, np.ndarray], ...]
    comparison: bool = False
    kind: str = "response"
    trajectory: Trajectory | None = None

    @property
    def key(self):
        if self.kind == "trajectory" and self.trajectory is not None:
            return (self.source.index, self.column, "trajectory",
                    self.trajectory.call, self.trajectory.axis_name)
        return self.source.index, self.column

    @property
    def has_trajectory(self):
        return self.kind == "response" and self.trajectory is not None

    @property
    def response(self):
        return self.source.responses.get(self.column)

    @property
    def validation(self):
        # Trajectory nodes have their own indices, even when counts happen to match.
        response = self.response if self.kind == "response" else None
        return response.validation if response is not None else None

    @property
    def visible(self):
        validation = self.validation
        return self.active if validation is None else self.active | validation

    def x_label(self, t):
        return self.source.label(self.x_column, t)

    def y_label(self, t):
        return self.source.label(self.column, t)


def _vector(values, size):
    if values is None:
        return np.full(size, np.nan)
    vector = np.asarray(values, dtype=np.float64)
    if vector.shape != (size,):
        raise PlotIssue("plot_no_data")
    return vector


def _response(channel, raw, diagnostics=None):
    n = len(raw)
    observed = _vector(channel.get("observed", raw), n)
    predicted = _vector(channel.get("predictions"), n)
    if "residuals" in channel:
        residuals = _vector(channel["residuals"], n)
    else:
        with np.errstate(over="ignore", invalid="ignore"):
            residuals = predicted - observed
    weights = None if channel.get("weights") is None else _vector(channel["weights"], n)
    mask = channel.get("active")
    active = np.isfinite(observed) if mask is None else np.asarray(mask, dtype=np.bool_)
    if active.shape != (n,):
        raise PlotIssue("plot_no_data")
    validation = channel.get("validation")
    if validation is not None:
        validation = np.asarray(validation, dtype=np.bool_)
        if validation.shape != (n,) or np.any(validation & active):
            raise PlotIssue("plot_no_data")
    return Response(observed, predicted, residuals, weights, active, diagnostics, validation)


def _masked_tuple(channel, key, size):
    value = channel.get(key)
    if not isinstance(value, (tuple, list)) or len(value) != size:
        return (None,) * size
    return tuple(value)


def _point_diagnostic(detail, channel, size):
    if channel is None:
        return None
    active = channel.get("active")
    if not isinstance(active, (tuple, list)) or len(active) != size:
        return None
    call = detail.get("call", 0)
    if not isinstance(call, int):
        return None
    return PointDiagnostic(
        call=call,
        axis=detail.get("axis"),
        methods=_masked_tuple(channel, "methods", size),
        left_index=_masked_tuple(channel, "left_index", size),
        right_index=_masked_tuple(channel, "right_index", size),
        left_axis=_masked_tuple(channel, "left_axis", size),
        right_axis=_masked_tuple(channel, "right_axis", size),
        fraction=_masked_tuple(channel, "fraction", size),
    )


def _optional_vector(value):
    try:
        vector = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError, OverflowError):
        return None
    if vector.ndim != 1 or not np.isfinite(vector).all():
        return None
    return vector


def _source(data, ordinal, details=(), metadata=None):
    columns = list(data["columns"])
    rows = data["rows"]
    if not columns or not rows or any(not isinstance(name, str) for name in columns):
        raise PlotIssue("plot_no_data")
    raw = np.asarray(rows, dtype=np.float64)
    if raw.shape != (len(rows), len(columns)):
        raise PlotIssue("plot_no_data")
    numbers = np.asarray(data.get("row_numbers", range(1, len(rows)+1)), dtype=np.int64)
    if numbers.shape != (len(rows),):
        raise PlotIssue("plot_no_data")
    diagonal = {}
    for detail in details:
        responses = detail.get("responses")
        if isinstance(responses, dict):
            for name, channel in responses.items():
                if name not in diagonal:
                    diagonal[name] = (detail, channel)
    responses = {}
    for channel in data.get("responses", ()):
        name = channel["column"]
        if name not in columns:
            raise PlotIssue("plot_invalid_column")
        index = columns.index(name)+1
        if index in responses:
            raise PlotIssue("plot_invalid_column")
        evidence = diagonal.get(name)
        diagnostic = (_point_diagnostic(*evidence, len(rows)) if evidence is not None else None)
        responses[index] = _response(channel, raw[:, index-1], diagnostic)

    trajectories = []
    virtual = set()
    for detail in details:
        if not isinstance(detail, dict):
            continue
        path = detail.get("trajectory")
        if not isinstance(path, dict):
            continue
        values = path.get("values")
        if not isinstance(values, dict) or not values:
            continue
        axis_raw = path.get("axis")
        if axis_raw is None:
            axis_values = None
            node_count = len(rows)
        else:
            axis_values = _optional_vector(axis_raw)
            if axis_values is None or not axis_values.size:
                continue
            node_count = len(axis_values)
        outputs = {}
        valid = True
        for name, series in values.items():
            if not isinstance(name, str):
                valid = False
                break
            vector = _optional_vector(series)
            if vector is None or len(vector) != node_count:
                valid = False
                break
            outputs[name] = vector
        if not valid or not outputs:
            continue
        for name, vector in outputs.items():
            if name not in columns:
                columns.append(name)
                raw = np.column_stack((raw, np.full(len(rows), np.nan)))
                virtual.add(name)
        call = detail.get("call", 0)
        table_id = detail.get("table_id", int(data.get("index", ordinal)))
        if not isinstance(call, int) or not isinstance(table_id, int):
            continue
        axis_name = detail.get("axis") or ""
        method = detail.get("method") or ("linear" if axis_name else "direct")
        trajectories.append(Trajectory(
            call, table_id, str(axis_name), axis_values, outputs, str(method)
        ))

    name = str(data.get("name") or (metadata or {}).get("name") or "")
    return Source(int(data.get("index", ordinal)), name,
                  tuple(columns), numbers, raw, responses,
                  trajectories=tuple(trajectories), virtual_columns=frozenset(virtual))


def _tables(row):
    details = {}
    prediction = row.get("prediction") if isinstance(row.get("prediction"), dict) else {}
    detail_root = row.get("prediction_details")
    if isinstance(detail_root, dict) and isinstance(detail_root.get("table_details"), (tuple, list)):
        for item in detail_root["table_details"]:
            if isinstance(item, dict) and isinstance(item.get("table_id"), int):
                details.setdefault(item["table_id"], []).append(item)
    prediction_tables = prediction.get("tables") if isinstance(prediction.get("tables"), (tuple, list)) else ()
    metadata = {}
    for item in prediction_tables:
        if isinstance(item, dict) and isinstance(item.get("id"), int):
            metadata[item["id"]] = item
    sources = []
    for i, entry in enumerate(row["plot_tables"], 1):
        table_id = entry.get("index", i)
        sources.append(_source(entry, i, details.get(table_id, ()), metadata.get(table_id)))
    sources = tuple(sources)
    if len({s.index for s in sources}) != len(sources):
        raise PlotIssue("plot_invalid_column")
    spec = row.get("plot_spec") or {}
    layout = spec.get("kind") or "table"
    selected = tuple(spec.get("columns") or ())
    if layout in ("group", "slot"):
        if (len(selected) < 2 or len(set(selected)) != len(selected) or
                any(type(i) is not int or not 1 <= i <= len(s.columns)
                    for s in sources for i in selected)):
            raise PlotIssue("plot_invalid_column")
        x, ys = selected[0], selected[1:]
        if layout == "slot":
            return tuple(Panel(tuple((s, (j,)) for s in sources), layout, x) for j in ys)
        return tuple(Panel(((s, ys),), layout, x) for s in sources)
    return tuple(
        Panel(((s, tuple(s.responses) or tuple(range(1, len(s.columns)+1))),),
              "table", s.prediction_axis)
        for s in sources
    )


def _finite_number(value):
    return type(value) in (float, int) and isfinite(value)


def scan_pairs(row):
    """Extract successful scan cases with their original case numbers, preserving failures as gaps."""
    labels = row.get("parameter_names") or ()
    for i, sample in enumerate(row.get("scan") or (), 1):
        point = sample.get("point") or {}
        variables = sample.get("values") or {}
        axis, x = next(iter(variables.items()), ("x", i))
        label = "f"
        y = None
        if sample.get("status") == "completed":
            value = point.get("value")
            if row.get("task") == "solve" and point.get("parameters"):
                y = point["parameters"][0]
                label = labels[0] if labels else "y"
            elif isinstance(value, (tuple, list)) and len(value) >= 2:
                x, y = value[:2]
                axis, label = "x", "y"
            elif point.get("trajectory") and point["trajectory"].get("values"):
                path = point["trajectory"]
                label, y = path["names"][0], path["values"][-1][0]
            else:
                y = point.get("objective")
                if y is None:
                    y = value
        yield (sample.get("index", i), x if _finite_number(x) else None,
               y if _finite_number(y) else None, axis, label)


def _scan_panel(row):
    entries = list(scan_pairs(row))
    first = next((e for e in entries if e[1] is not None and e[2] is not None), None)
    if first is None:
        return ()
    source = Source(1, "", tuple(first[3:]), np.asarray([e[0] for e in entries], dtype=np.int64),
                    np.asarray([e[1:3] for e in entries], dtype=np.float64), {}, "scan")
    return (Panel(((source, (2,)),), "scan", 1),)


def _trajectory(row, path):
    names, times = tuple(path["names"]), path["times"]
    if not names or not times:
        return ()
    time_name = (row.get("plan") or {}).get("time")
    values = np.asarray(path["values"], dtype=np.float64)
    if values.shape != (len(times), len(names)):
        raise PlotIssue("plot_no_data")
    source = Source(1, "", (time_name or "t", *names), np.arange(1, len(times)+1),
                    np.column_stack((_vector(times, len(times)), values)), {}, "simulation")
    return (Panel(((source, (2,)),), "simulation", 1),)


def _iterations(entries):
    values = [None if r.get("failure") else r.get("sse", r.get("objective")) for r in entries]
    if not any(_finite_number(v) for v in values):
        return ()
    numbers = np.asarray([r.get("fe",i) for i,r in enumerate(entries,1)],dtype=np.int64)
    source = Source(1, "", ("FE", "f"), numbers,
                    np.column_stack((numbers, _vector(values, len(values)))), {}, "trace",
                    ("evaluations", "plot_objective"))
    return (Panel(((source, (2,)),), "trace", 1),)


def _legacy(row, point):
    plot = row["plot"]
    xs, obs = plot["x"], plot["observed"]
    if not len(xs) or len(obs) != len(xs):
        return ()
    indices = plot.get("indices") or list(range(len(xs)))
    if len(indices) != len(xs):
        raise PlotIssue("plot_no_data")
    predictions = point.get("predictions") or ()
    values = [predictions[i] if type(i) is int and 0 <= i < len(predictions) else None
              for i in indices]
    numbers = np.arange(1, len(xs)+1)
    mask = row.get("mask")
    if mask:
        original = [r for r, fields in enumerate(mask, 1) for active in fields if active]
        if all(type(i) is int and 0 <= i < len(original) for i in indices):
            numbers = np.asarray([original[i] for i in indices])
    elif not plot.get("x_name") and all(_finite_number(x) and int(x) == x for x in xs):
        numbers = np.asarray(xs, dtype=np.int64)
    raw = np.column_stack((_vector(xs, len(xs)), _vector(obs, len(xs))))
    record = _response({"predictions": values}, raw[:, 1])
    labels = (None if plot.get("x_name") else "plot_row_number", None)
    src = Source(1, "", (plot.get("x_name") or "x", plot.get("y_name") or "y"),
                 numbers, raw, {2: record}, "legacy", labels)
    return (Panel(((src, (2,)),), "legacy", 1),)


def make_panels(row) -> tuple[Panel, ...]:
    if not row or row.get("diagnostic"):
        return ()
    point = row.get("point") or row.get("best_candidate") or {}
    try:
        if row.get("scan"):
            return _scan_panel(row)
        if row.get("plot_tables"):
            return _tables(row)
        if row.get("plot"):
            return _legacy(row, point)
        if point.get("trajectory"):
            return _trajectory(row, point["trajectory"])
        if row.get("trace"):
            return _iterations(row["trace"])
    except (KeyError, IndexError, TypeError, OverflowError, ValueError) as exc:
        if isinstance(exc, PlotIssue):
            raise
        raise PlotIssue("plot_no_data") from exc
    return ()


def _matching_trajectories(source, column, x_column, mode):
    if mode not in ("point_line", "line_line") or not 1 <= x_column <= len(source.columns):
        return ()
    output = source.columns[column-1]
    axis_name = source.columns[x_column-1]
    return tuple(
        trajectory for trajectory in source.trajectories
        if trajectory.axis is not None and trajectory.axis_name == axis_name
        and output in trajectory.values
    )


def build_curves(panel, mode, x_column, y_column):
    """Build only the visible dimensions; never interpolate or fill missing observations."""
    curves = []
    targets = tuple(panel.selected(y_column))
    paired = mode == "xy" and x_column == 0 and any(col in src.responses for src, col in targets)
    for src, col in targets:
        response = src.responses.get(col)
        trajectories = _matching_trajectories(src, col, x_column, mode)
        dense = bool(trajectories) and response is not None
        x = src.numbers if x_column == 0 else src.raw[:, x_column-1]
        vertical = src.raw[:, col-1]
        active = np.isfinite(vertical) if response is None else response.active
        abscissa = x_column
        compare = False
        layers = []
        virtual_only = response is None and src.is_virtual(col)
        if virtual_only:
            pass
        elif mode == "residual":
            if response is None:
                continue
            vertical = response.residuals
            layers.append(("residual", False, vertical))
        elif mode == "xy":
            if paired and response is None:
                continue  # Do not mix row numbers and measured values on the same X axis.
            if response is not None and x_column == 0:
                x, vertical = response.observed, response.predictions
                compare, abscissa = True, -1
            elif response is not None:
                vertical = (response.predictions if not y_column and np.isfinite(response.predictions).any()
                            else response.observed)
            layers.append(("xy", False, vertical))
        elif response is not None:
            layers.append(("observed", mode == "line_line", response.observed))
            if np.isfinite(response.predictions).any():
                layers.append(("predicted", mode != "point_point" and not dense, response.predictions))
                vertical = response.predictions
            else:
                vertical = response.observed
        else:
            line = mode == "line_line" or (
                mode == "point_line" and (src.kind in ("simulation", "trace") or panel.layout in ("group", "slot")))
            layers.append((src.kind if src.kind in ("simulation", "trace", "scan") else "raw", line, vertical))
        if not virtual_only:
            curves.append(Curve(src, col, abscissa, x, vertical, active, tuple(layers), compare,
                                trajectory=trajectories[0] if dense else None))
        for trajectory in trajectories:
            y = trajectory.values[src.columns[col-1]]
            values_active = np.isfinite(y)
            curves.append(Curve(
                src, col, x_column, trajectory.axis, y, values_active,
                (("trajectory", True, y),), False,
                kind="trajectory", trajectory=trajectory,
            ))
    return tuple(curves)
