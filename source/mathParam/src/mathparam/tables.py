"""Read-only data views shared by the workbench, analysis and experiments."""
import csv
from dataclasses import dataclass
from io import StringIO
import json
from math import isfinite
from pathlib import Path
from time import perf_counter

from . import documents, report
from .i18n import tr
from .logging_api import get_logger
from .model import Diagnostic

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Sheet:
    headers: tuple[str, ...]
    rows: tuple[tuple, ...]


def display(value):
    if value is None:
        return ""
    if type(value) is bool:
        return "1" if value else "0"
    if type(value) in (float, int):
        if not isfinite(value):
            raise Diagnostic("E056")
        return str(value) if type(value) is int else repr(value)
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return str(value)


def _safe(value):
    text = display(value)
    if type(value) is str:
        # Spreadsheet programs may interpret even quoted values as formulas.
        first = text.lstrip(" \r\n\t\v\f\ufeff\u00a0\u3000")[:1]
        if first in ("=", "-", "+", "@", "＝", "＋", "－", "＠") or text.startswith(("\t", "\r", "\n")):
            return "'" + text
    return text


def delimited(sheet, separator="\t"):
    if separator not in ("\t", ","):
        raise Diagnostic("E052")
    stream = StringIO(newline="")
    writer = csv.writer(stream, delimiter=separator, lineterminator="\r\n")
    size = 0
    for row in (sheet.headers, *sheet.rows):
        if len(row) != len(sheet.headers):
            raise Diagnostic("E052", detail="columns")
        values = [_safe(v) for v in row]
        size += sum(len(v) for v in values) + len(row) + 1
        if size > documents.MAX_BYTES:
            raise Diagnostic("E053", detail="bytes")
        writer.writerow(values)
    text = stream.getvalue()
    if len(text.encode("utf-8-sig")) > documents.MAX_BYTES:
        raise Diagnostic("E053", detail="bytes")
    return text


def export(path, sheet, *, overwrite=False):
    """Export numeric cells as round-trippable decimals and untrusted names as text."""
    target = documents._local(path, {".csv", ".tsv"})
    started = perf_counter()
    data = delimited(sheet, "," if target.suffix.casefold() == ".csv" else "\t")
    with documents._operation("table export"):
        digest = documents._commit(target, data.encode("utf-8-sig"), None, overwrite)
    log.info("table exported rows=%d format=%s elapsed=%.4f", len(sheet.rows), target.suffix, perf_counter()-started)
    return digest


def _point(row):
    return row.get("point") or row.get("best_candidate") or {}


def views(blocks, history=()):
    from . import result_columns
    choices = {}
    for row in blocks:
        if row.get("session_only"):
            continue
        choices["summary"] = None
        if row.get("model_text") or "elapsed_seconds" in row:
            choices["model_text"] = None
        if row.get("plot_tables"):
            choices["observed_table"] = None
            choices["aligned_table"] = None
            if _point(row).get("observed"):
                choices["residuals"] = None
            if any(result_columns.available(src, "trajectory_table") for src in result_columns.sources(row)):
                choices["trajectory_table"] = None
            choices["output_fit_rows"] = None
            choices["stats_metrics"] = None
            if row.get("selection_stats"):
                choices["selection_stats"] = None
            choices["table_data"] = None
        if row.get("scan"):
            choices["scan_values"] = None
        if (_point(row).get("readouts") or
                any(_point(r).get("readouts") for r in row.get("scan", ()))):
            choices["derived_values"] = None
        if row.get("domains"):
            choices["parameters"] = None
        point = _point(row)
        for field, key in (("observed", "residuals"), ("equation_sides", "equations"),
                           ("violations", "violations"), ("trajectory", "simulation")):
            if point.get(field):
                choices[key] = None
        if row.get("roots"):
            choices["solution_count"] = None
        if row.get("stages") or row.get("plan", {}).get("stages"):
            choices["stage"] = None
        if row.get("trace"):
            choices["evaluations"] = None
    if history:
        choices["history"] = None
    return tuple(choices)


_COLUMNS = {
    "table_data": "sheet_kind table_number table file source_row output_column observed predicted residual weights plot_active",
    "model_text": "title model_text output_formula algorithm trial_timing status evaluations",
    "selection_stats": "table_number table output_column selection_role observation_count selection_predicted fs_col_sse fs_col_rmse fs_col_mae",
    "stats_metrics": "table_number table output_column loss_function loss_value observation_count",
    "derived_values": "trial variable row value",
    "scan_values": "trial variable status evaluations point_values target value",
    "summary": "title task status algorithm seed evaluations budget target feasible stop_reason",
    "parameters": "variable lower upper initial value",
    "residuals": "row variable observed predicted residual weights",
    "equations": "row expression_left expression_right residual",
    "violations": "row violations",
    "solution_count": "row variable value",
    "simulation": "time variable value",
    "stage": "stage algorithm seed evaluations budget status target best_value",
    "evaluations": "evaluations point_values target status",
    "history": "recorded_at algorithm status evaluations target parameters",
}


def _table_data(blocks, inputs, t):
    """One recorded observation per source row and response, including masked data.

    Reserve separate lines for statistics. Pooling a table's metrics on every
    data line would silently reweight them on export. Never recompute a loss.
    """
    blank_inputs = (None,) * len(inputs)
    blank_scores = (None,) * (3 + len(tuple(report.metrics_lines({}, t))))
    data_label = t("data")
    for row in blocks:
        tables = row.get("plot_tables") or ()
        if not tables:
            continue
        index = row["index"]
        sources = {tab["index"]: tab.get("source") or "" for tab in tables}
        for number, title, column, scores in report.score_records(row, t):
            kind = "all_table_total" if not number else "output_column" if column else "table"
            yield (index, t(kind), number or None, title, sources.get(number), None, column or None,
                   None, None, None, None, None, *blank_inputs,
                   scores["loss"], scores["objective"], scores["n"],
                   *(value for _, value in report.metrics_lines(scores, t)))
        for tab in tables:
            number = tab["index"]
            head = (index, data_label, number, tab.get("name") or "", sources[number])
            positions = tuple(inputs[name] for name in tab["columns"])
            values = list(blank_inputs)
            # The long audit view remains available, grouped by table and then by response.
            for response in tab["responses"]:
                for i, (original, raw) in enumerate(zip(tab["row_numbers"], tab["rows"], strict=True)):
                    for offset, value in zip(positions, raw, strict=True):
                        values[offset] = value
                    yield (*head, original, response["column"], response["observed"][i],
                           response["predictions"][i], response["residuals"][i],
                           response["weights"][i], response["active"][i], *values, *blank_scores)


def _snapshot_rows(blocks, history, key, t, digest):
    if key == "history":
        for snap in reversed(history):
            state = t(snap.status)
            if digest is not None and snap.input_digest != digest:
                state += "  ·  " + t("file_changed")
            yield (snap.block, snap.recorded_at, snap.algorithm, state, snap.fe,
                   snap.objective, dict(snap.parameters))
        return
    for row in blocks:
        index = row["index"]
        point, plan = _point(row), row.get("plan", {})
        if key == "summary":
            value = point.get("value") if row.get("task") == "calculate" else point.get("objective")
            reason = row.get("reason", row["status"])
            yield (index, row.get("title", ""), t(row.get("task", "model")), t(report.reason_key(row["status"])),
                   plan.get("algorithm"), plan.get("seed"), row["fe"], plan.get("max_fe"),
                   value, point.get("feasible"), t(report.reason_key(reason)))
        elif key == "model_text":
            yield (index, row.get("title",""), row.get("model_text",""), row.get("estimated_text",""),
                   plan.get("algorithm"), row.get("elapsed_seconds"), t(report.reason_key(row["status"])),row["fe"])
        elif key == "selection_stats":
            for record in row.get("selection_stats", ()):
                prefix = (index, record["index"], record["name"], record["column"])
                for role in ("fit", "validation"):
                    scores = record[role]
                    yield (*prefix, t(role), scores["n"], scores["predicted"],
                           scores["sse"], scores["rmse"], scores["mae"])
                if record["excluded"]:
                    yield (*prefix, t("selection_excluded"), record["excluded"], None, None, None, None)
        elif key == "stats_metrics":
            for n,title,column,metrics in report.score_records(row,t):
                yield (index, n or None, title, column, metrics["loss"], metrics["objective"],metrics["n"],
                       *(value for _,value in report.metrics_lines(metrics,t)))
        elif key == "derived_values":
            for r in row.get("scan") or [row]:
                trial = r["index"] if row.get("scan") else None
                for label, value in _point(r).get("readouts", {}).items():
                    if isinstance(value, (tuple, list)):
                        for n, number in enumerate(value, 1):
                            yield (index, trial, label, n, number)
                    else:
                        yield (index, trial, label, None, value)
        elif key == "scan_values":
            for r in row.get("scan", ()):
                sample = _point(r)
                params = dict(zip(row.get("parameter_names",()),sample.get("parameters",())))
                value = sample.get("value")
                if sample.get("trajectory"):
                    path = sample["trajectory"]
                    value = dict(zip(path["names"],path["values"][-1]))
                yield (index,r["index"],r["values"],t(report.reason_key(r["status"])),r["fe"],
                       params, sample.get("objective"),value)
        elif key == "parameters":
            values = point.get("parameters") or ()
            for n, domain in enumerate(row.get("domains", ())):
                lo, hi = domain["lower"], domain["upper"]
                yield (index, domain["name"], "−∞" if lo is None else lo, "+∞" if hi is None else hi,
                       plan["initial"][n], values[n] if values else None)
        elif key == "residuals" and point.get("observed"):
            if row.get("plot_tables"):
                for n, title, _, number, name, observed, fitted, residual, weight, active in report.observations(row):
                    # A per-table response list may have a different stride in each table.
                    if len(row["plot_tables"]) > 1:
                        name = f"{n} · {title} · {name}" if title else f"{n} · {name}"
                    fields = (observed, fitted, residual, weight) if active else (None,)*4
                    yield (index, number, name, *fields)
                continue
            cursor = 0
            for offset, included in enumerate(row["mask"]):
                ordinal, response = divmod(offset, len(row["responses"]))
                numbers = tuple(point[k][cursor] for k in ("observed", "predictions", "residuals", "weights")) \
                    if included else (None,)*4
                yield (index, ordinal+1, row["responses"][response], *numbers)
                cursor += int(included)
        elif key == "equations":
            for pos, (left, right) in enumerate(point.get("equation_sides", ()), 1):
                yield (index, pos, left, right, left-right)
        elif key == "violations":
            for pos, value in enumerate(point.get("violations", ()), 1):
                yield (index, pos, value)
        elif key == "solution_count":
            for pos, solution in enumerate(row.get("roots", ()), 1):
                for name, value in zip(row["parameter_names"], solution["parameters"], strict=True):
                    yield (index, pos, name, value)
        elif key == "simulation" and point.get("trajectory"):
            path = point["trajectory"]
            for time, vector in zip(path["times"], path["values"], strict=True):
                for name, value in zip(path["names"], vector, strict=True):
                    yield (index, time, name, value)
        elif key == "stage":
            for pos, stage in enumerate(row.get("stages", plan.get("stages", ())), 1):
                yield (index, pos, stage["algorithm"], stage["seed"], stage.get("fe", 0),
                       stage.get("effective_max_fe", stage["max_fe"]), t(stage.get("status", "ready")),
                       stage.get("objective"), stage.get("best_objective"))
        elif key == "evaluations":
            for pos, entry in enumerate(row.get("trace", ()), 1):
                yield (index, pos, entry["parameters"], entry.get("sse"),
                       t(entry["failure"]) if entry.get("failure") else "")


def snapshot(blocks, history, key, language, *, digest=None):
    from . import result_columns
    if key in result_columns.VIEWS:
        blocks = tuple(blocks)
        # Legacy equation results may have only flat residuals, without any table metadata.
        if key != "residuals" or not any(not b.get("plot_tables") and _point(b).get("observed") for b in blocks):
            return result_columns.snapshot(blocks, key, language)
    if key not in _COLUMNS:
        raise Diagnostic("E052")

    def t(field):
        return tr(language, field)

    symbols = {"expression_left": "LHS", "expression_right": "RHS"}
    headers = (t("model"), *(symbols.get(k) or t(k) for k in _COLUMNS[key].split()))
    if key == "table_data":
        blocks = tuple(blocks)
        inputs = {}
        for row in blocks:
            for table in row.get("plot_tables") or ():
                for name in table["columns"]:
                    inputs.setdefault(name, len(inputs))
        headers += tuple(f'{t("sheet_input")} · {name}' for name in inputs)
        headers += (t("loss_function"), t("loss_value"), t("observation_count"))
        records = _table_data(blocks, inputs, t)
    else:
        records = _snapshot_rows(blocks, history, key, t, digest)
    if key in ("stats_metrics", "table_data"):
        headers += tuple(label for label,_ in report.metrics_lines({},t))
    rows = []
    for row in records:
        if len(rows) >= 500_000:
            raise Diagnostic("E053", detail="rows")
        if key == "table_data" and (len(rows) + 1) * len(headers) > 20_000_000:
            raise Diagnostic("E053", detail="columns")
        rows.append(row)
    log.debug("table view type=%s rows=%d", key, len(rows))
    return Sheet(headers, tuple(rows))


def trials(result, language, elapsed=None):
    keys = "trial trial_repeat algorithm seed evaluations budget status feasible target trial_timing"
    names = result["parameter_names"]
    headers = [tr(language, s) for s in keys.split()]
    headers.extend(f'{tr(language, "parameters")} · {n}' for n in names)
    grouped = "group_by" in result
    if grouped:
        headers.extend((tr(language, "group_value"), tr(language, "group_rows")))
    times = elapsed or {}
    rows = []
    for r in result["runs"]:
        values = r["parameters"] or [None]*len(names)
        group = (r["group"], r["source_rows"]) if grouped else ()
        rows.append((r["index"], r["repeat"], r["algorithm"], r["seed"], r["fe"], r["max_fe"],
                     tr(language, report.reason_key(r["status"])), r["feasible"], r["objective"],
                     times.get(r["index"]), *values, *group))
    return Sheet(tuple(headers), tuple(rows))


def samples(value, language):
    """No calls to analysis or solvers. Keep the recorded axes, masks and fixed coordinates."""
    def t(field):
        return tr(language, field)

    kind = value["kind"]
    if kind in ("slice", "surface"):
        axes = ("x", "y") if kind == "surface" else ("x",)
        headers = (*(value[k+"_parameter"] for k in axes), t("target"), t("feasible"), t("violations"),
                   t("point_values"))
        return Sheet(headers, tuple((*(r[k] for k in axes), r["objective"], r["feasible"],
                                      r["violations"], value["fixed"]) for r in value["samples"]))
    if kind == "predict":
        return Sheet((value["input"], *value["responses"], t("extrapolation")),
                     tuple((r["x"], *r["predictions"], r["extrapolated"]) for r in value["samples"]))
    if kind == "sensitivity":
        return Sheet((t("row"), *value["parameter_names"]),
                     tuple((i, *row) for i, row in enumerate(value["jacobian"], 1)))
    if kind == "confidence":
        return Sheet(tuple(t(s) for s in ("variable", "value", "standard_error", "lower", "upper")),
                     tuple((r["name"], r["estimate"], r["standard_error"], r["lower"], r["upper"])
                           for r in value["intervals"]))
    raise Diagnostic("E050", detail="table")
