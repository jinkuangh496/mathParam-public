"""Project recorded tables onto original rows or native curve nodes, shared by results and files."""
from collections import Counter
from dataclasses import dataclass

from . import prediction_views
from .logging_api import get_logger
from .model import Diagnostic

log = get_logger(__name__)
VIEWS = ("observed_table", "aligned_table", "residuals", "trajectory_table", "output_fit_rows")


@dataclass(frozen=True)
class Source:
    model: int
    number: int
    name: str
    table: dict
    curve: dict
    calls: tuple
    full_axis: str

    def tracks(self):
        """A recorded full forward pass supersedes the fitted subset, including auxiliary fields."""
        full = self.curve.get("predicted", {})
        if self.full_axis and full.get(self.full_axis):
            yield None, self.full_axis, full
            return
        # Different calls may have unrelated grids, even if the lengths happen to agree.
        for detail in self.calls:
            path = detail.get("trajectory") or {}
            axis = detail.get("axis")
            if axis and path.get("axis") and path.get("values"):
                call = detail.get("call")
                yield (call + 1 if call is not None else None), axis, {axis: path["axis"], **path["values"]}

    def columns(self):
        if self.table:
            return dict(zip(self.table["columns"], zip(*self.table["rows"]), strict=True))
        return self.curve["observed"]


def sources(block):
    """Resolve by original table ID. Never borrow another question's or a namesake's values."""
    tables = {t["index"]: t for t in block.get("plot_tables") or ()}
    prediction = block.get("prediction") or {}
    names = {n: t.get("name") or "" for n, t in tables.items()}
    for item in prediction.get("omitted", ()):
        if item.get("auxiliary"):
            names.setdefault(item["id"], item.get("name") or "")
    curves = block.get("curve_data") or {}
    for name, view in curves.items():
        if view.get("table_id") is not None:
            names.setdefault(view["table_id"], view.get("table_name", name))
    counts = Counter(name or str(n) for n, name in names.items())
    calls = {}
    for call in (block.get("prediction_details") or {}).get("table_details", ()):
        calls.setdefault(call.get("table_id"), []).append(call)
    # Older saved runs have a curveReport declaration but no per-curve axis marker.
    axis = next((s.get("axis") for s in block.get("presentation", ())
                 if s.get("kind") == "curvereport" and s.get("trajectory")), "")
    for n, name in sorted(names.items()):
        key = name or str(n)
        view = curves.get(key, {}) if counts[key] == 1 else {}
        if view.get("table_id", n) != n:
            view = {}
        if n not in tables and not view.get("observed"):
            continue
        yield Source(block["index"], n, name, tables.get(n, {}), view, tuple(calls.get(n, ())),
                     view.get("trajectory_axis", axis if block.get("curve_report") else ""))


def available(src, key):
    if key == "trajectory_table":
        return next(src.tracks(), None) is not None
    return bool(src.table or src.curve.get("aligned") or key == "observed_table")


def _observations(src, key, t):
    raw = src.columns()
    size = len(next(iter(raw.values()), ()))
    numbers = src.table.get("row_numbers") or src.curve.get("row_numbers") or range(1, size+1)
    filename = src.table.get("source") or src.curve.get("source") or ""
    responses = {r["column"]: r for r in src.table.get("responses", ())}
    aligned = dict(src.curve.get("aligned", {}))
    errors = dict(src.curve.get("residual", {}))
    for column, channel in responses.items():
        # Keep the solver's mask, interpolation and residual sign for fitted columns.
        aligned[column] = channel["predictions"]
        errors[column] = channel["residuals"]
    columns = {}
    for name, values in raw.items():
        if key == "observed_table" or name not in aligned:
            columns[name] = values
        elif key == "aligned_table":
            columns[name] = aligned[name]
        elif key == "residuals":
            columns[name] = errors.get(name, (None,) * size)
    columns[("table_in_fit",)] = (bool(src.table),) * size
    if filename:
        columns[("file",)] = (filename,) * size
    for name, channel in responses.items():
        if "validation" in channel:
            columns[f"{name} · {t('selection_role')}"] = [
                t("fit") if active else t("validation") if valid else t("selection_excluded")
                for active, valid in zip(channel["active"], channel["validation"], strict=True)]
    if key == "output_fit_rows":
        for name in dict.fromkeys((*raw, *aligned)):
            if name not in aligned:
                continue
            channel = responses.get(name, {})
            for label, values in (
                ("observed", channel.get("observed", raw.get(name))),
                ("predicted", aligned[name]), ("residual", errors.get(name)),
                ("weights", channel.get("weights")), ("plot_active", channel.get("active")),
            ):
                if values is not None:
                    columns[f"{name} · {t(label)}"] = values
    return numbers, columns


def _segments(src, key, t):
    if key != "trajectory_table":
        yield _observations(src, key, t)
        return
    for call, axis, values in src.tracks():
        size = len(values[axis])
        # Match the source column order, followed by additional outputs of the integrator.
        names = dict.fromkeys((axis, *src.curve.get("observed", {}), *src.table.get("columns", ()), *values))
        columns = {name: values[name] for name in names if name in values}
        columns[("table_in_fit",)] = (bool(src.table),) * size
        if call is not None:
            columns[("prediction_call",)] = (call,) * size
        yield range(1, size+1), columns


def snapshot(blocks, key, language, number=None):
    """One numeric row per original record or integration node, with a stable column union."""
    from .tables import Sheet
    def t(k):
        return prediction_views.text(language, k)

    headers = [t("model"), t("table_number"), t("table"),
               t("prediction_node" if key == "trajectory_table" else "source_row")]
    segments = []
    fields = {}
    height = 0
    for block in blocks:
        for src in sources(block):
            if number is not None and number != src.number or not available(src, key):
                continue
            for positions, cols in _segments(src, key, t):
                height += len(positions)
                if any(len(v) != len(positions) for v in cols.values()):
                    raise Diagnostic("E052", detail="archive_columns")
                for field in cols:
                    fields.setdefault(field, len(fields))
                if height > 1_048_575 or len(fields)+4 > 16384 or height * (len(fields)+4) > 20_000_000:
                    raise Diagnostic("E053", detail="grid")
                segments.append(((src.model, src.number, src.name), positions, cols))
    # Internal metadata keys are distinct from user-defined variables named e.g. "File".
    fields = {k: i for i, k in enumerate(sorted(fields, key=lambda k: isinstance(k, tuple)))}
    for key_name in fields:
        label = key_name if isinstance(key_name, str) else t(key_name[0])
        if label in headers:
            label = f'{t("sheet_input")} · {label}' if isinstance(key_name, str) else f'{t("table")} · {label}'
        headers.append(label)
    rows = []
    for prefix, positions, cols in segments:
        values = [None] * len(fields)
        slots = tuple((fields[k], v) for k, v in cols.items())
        for i, ordinal in enumerate(positions):
            for j, series in slots:
                values[j] = series[i]
            rows.append((*prefix, ordinal, *values))
    log.debug("result columns view=%s tables=%d rows=%d fields=%d", key, len(segments), height, len(fields))
    return Sheet(tuple(headers), tuple(rows))
