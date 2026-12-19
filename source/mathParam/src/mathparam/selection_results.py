"""Project held-out observations at the retained point, outside the solver loop."""
import math

import numpy as np

from .logging_api import get_logger
from .model import Diagnostic

log = get_logger(__name__)


def _store(field, i, value):
    if value is not None and math.isfinite(value):
        delta = float(value) - field["observed"][i]
        if math.isfinite(delta):
            field["predictions"][i] = float(value)
            field["residuals"][i] = delta


def _project(evaluator, point, response, table, field, offset):
    rows = np.flatnonzero(field["validation"])
    if not rows.size:
        return
    if point.trajectory is not None:
        trajectory = point.trajectory
        idx = trajectory.names.index(field["column"])
        times = dict(zip(trajectory.times, trajectory.values, strict=True))
        time = table.columns.index(evaluator.model.dynamics.time)
        for i in rows:
            _store(field, i, times[table.rows[i][time]][idx])
        return
    if response.formula is None:
        return  # Interpolated from the retained Python trajectory in attach_samples.
    vector = np.asarray(point.parameters)
    data = {key: np.asarray([row[table.columns.index(key)] for row in table.rows], dtype=float)
            for key in response.columns}
    fixed = {k: vector[i] for k, i in evaluator._bindings.items() if isinstance(i, int)}
    for key in response.bindings:
        indices = np.asarray(evaluator._bindings[key])[offset:offset+len(table.rows)]
        data[key] = vector[indices]

    def predict(indices):
        scope = {**fixed, **{k: v[indices] for k, v in data.items()}}
        try:
            values = np.broadcast_to(response.formula(scope), (indices.size,))
        except (Diagnostic, ArithmeticError, ValueError):
            # A validation-only domain failure does not invalidate the fitted point.
            if len(indices) > 1:
                mid = len(indices)//2
                predict(indices[:mid])
                predict(indices[mid:])
            return
        for i, value in zip(indices, values, strict=True):
            _store(field, i, value)
    predict(rows)


def _metrics(field, key):
    mask = field[key]
    errors = np.asarray([e for keep, e in zip(mask, field["residuals"], strict=True)
                         if keep and e is not None], dtype=float)
    values = dict(n=sum(mask), predicted=len(errors), sse=None, rmse=None, mae=None)
    if errors.size:
        from .fit_metrics import _number, _rms
        with np.errstate(all="ignore"):
            values.update(sse=_number(np.dot(errors, errors)), rmse=_number(_rms(errors)),
                          mae=_number(np.mean(np.abs(errors))))
    return values


def summarize(result):
    records = []
    for table in result["plot_tables"]:
        for field in table["responses"]:
            fit = _metrics(field, "active")
            validation = _metrics(field, "validation")
            records.append(dict(index=table["index"], name=table["name"], column=field["column"],
                                selection=table["selection"], fit=fit, validation=validation,
                                excluded=len(field["active"])-fit["n"]-validation["n"]))
    result["selection_stats"] = records


def attach(evaluator, result, point):
    offset = 0
    responses = iter(evaluator._responses)
    for table, output in zip(evaluator.model.data_blocks, result["plot_tables"], strict=True):
        output["selection"] = table.selection
        for field in output["responses"]:
            response = next(responses)
            field["validation"] = [
                not active and value is not None and
                (evaluator.model.missing != "drop_row" or None not in row)
                for active, value, row in zip(field["active"], field["observed"], table.rows, strict=True)]
            if point is not None:
                with np.errstate(all="ignore"):
                    _project(evaluator, point, response, table, field, offset)
        offset += len(table.rows)
    summarize(result)


def attach_samples(binding, result, point):
    """Reuse the Python outputs once. Never extrapolate beyond the recorded grid."""
    from .prediction_sampling import Sampler, _build_plan, _STATUS_OK
    original = result["prediction_details"]["table_details"]
    by_id = {t["index"]: t for t in result["plot_tables"]}
    expanded = {t["id"]: dict(t, active=t["active"].copy()) for t in binding.tables}
    changed = False
    for detail in original:
        table = by_id[detail["table_id"]]
        rows = {n: i for i, n in enumerate(table["row_numbers"])}
        targets = expanded[table["index"]]["active"]
        axis = detail["trajectory"]["axis"]
        available = True
        if axis is not None:
            plan = _build_plan(np.asarray(axis), np.asarray(detail["observed_axis"]), detail["method"])
            available = plan.status == _STATUS_OK
        for field in table["responses"]:
            name = field["column"]
            if name not in detail["responses"]:
                continue
            extra = np.asarray([field["validation"][rows[n]] for n in detail["row_numbers"]]) & available
            if extra.any():
                targets[name] = targets[name] | extra
                changed = True
    if not changed:
        return
    try:
        _, full = Sampler(binding.spec, list(expanded.values())).sample(point.samples, detail=True)
    except Diagnostic:
        # Unavailable validation values remain empty. Counts expose incomplete coverage.
        log.warning("held-out prediction unavailable", exc_info=True)
        return
    for before, after in zip(original, full["table_details"], strict=True):
        for name, channel in before["responses"].items():
            for key, values in after["responses"][name].items():
                if isinstance(values, list) and key != "active":
                    channel[key] = values


def attach_channel(channel, field):
    channel["validation"] = field["validation"]
    for i, selected in enumerate(field["validation"]):
        if selected:
            _store(field, i, channel["predicted"][i])
