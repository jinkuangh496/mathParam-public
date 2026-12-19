"""Column views, optional full trajectories and independent per-curve statistics."""
from dataclasses import replace
from math import hypot, isfinite
import numpy as np

from .model import Diagnostic
from .prediction_schema import PredictionArg, PredictionCall


def _view(columns, meta, used):
    state = {}
    if "p" in columns and columns["p"]:
        state["p0"] = columns["p"][0]
    if "voidr" in columns and columns["voidr"] and meta.get("p_iso") == state.get("p0"):
        state["e0"] = columns["voidr"][0]
    return dict(observed=columns, predicted={}, aligned={}, residual={}, state=state,
                meta=meta, used=used)


def from_row(row, model=None):
    """Keep independent axes. A plotted abscissa must belong to the same trajectory."""
    views = {}
    by_id = {}
    info = {}
    if model is not None and model.prediction:
        info = {s.id: dict(s.meta) for s in model.prediction.tables}
    for t in row.get("plot_tables", ()):
        name = t["name"] or str(t["index"])
        obs = {key: list(col) for key, col in zip(t["columns"], zip(*t["rows"]))}
        view = _view(obs, info.get(t["index"], {}), True)
        view["responses"] = tuple(r["column"] for r in t["responses"])
        for res in t["responses"]:
            k = res["column"]
            if res.get("validation") is not None:
                view.setdefault("selection", {})[k] = {
                    "active": res["active"], "validation": res["validation"],
                }
            view["aligned"][k] = res.get("predictions", [])
            view["residual"][k] = res.get("residuals", [])
            if any(v is not None for v in view["aligned"][k]):
                view["predicted"][k] = view["aligned"][k]
        by_id[t["index"]] = view
        views[name] = view
    for detail in row.get("prediction_details", {}).get("table_details", ()):
        view = by_id[detail["table_id"]]
        track = detail["trajectory"]
        view["predicted"].update(track["values"])
        if detail["axis"] and track["axis"] is not None:
            view["predicted"][detail["axis"]] = track["axis"]
    if model is not None and model.prediction:
        for spec, block in model.prediction.auxiliary:
            columns = {k: list(vals) for k, vals in zip(block.columns, zip(*block.rows))}
            view = _view(columns, dict(spec.meta), False)
            view.update(table_id=spec.id, table_name=block.name or "", source=block.source,
                        row_numbers=list(block.row_numbers))
            views[block.name or str(spec.id)] = view
    return views


def full_trajectories(plan, views, point, options, work):
    """One additional metered forward pass via the authorized frozen source and normal protocol."""
    from .prediction_runtime import PredictionSession
    binding = plan.evaluator.predictor
    runtime = binding.runtime_spec
    entry = options["trajectory"]
    source = next(s for s in runtime.sources if s.name == entry)
    axis = options["axis"]
    outputs = tuple(options["outputs"])
    ids = tuple(t.id for t in runtime.tables)
    call = PredictionCall(entry, (PredictionArg("constant", "", 1.),), outputs,
                          ids, axis, "linear", source.span)
    spec = replace(runtime, calls=(call,), loss_entry="")
    vector = np.asarray(point, dtype=float)
    params = binding.context.values(dict(zip(plan.model.parameter_names, point)), vector, work)
    work.count()
    with PredictionSession(spec, binding.runtime_tables, cancel=work.cancel) as session:
        result, = session.evaluate(params)
    for table in binding.runtime_tables:
        name = table["name"] or str(table["id"])
        view = views[name]
        record = result[table["id"]]
        x = record["axis"]
        if (x is None or len(x) < 2 or not np.isfinite(x).all() or not (np.diff(x) > 0).all()):
            raise Diagnostic("E055", detail="prediction_axis")
        obs = view["observed"]
        target = np.asarray(obs[axis], dtype=float)
        if not np.isfinite(target).all() or target.min() < x[0] or target.max() > x[-1]:
            raise Diagnostic("E055", detail="prediction_range")
        view["trajectory_axis"] = axis
        view["predicted"] = {axis: x.tolist()}
        for column, y in record["values"].items():
            if not np.isfinite(y).all():
                raise Diagnostic("E056", detail=column)
            view["predicted"][column] = y.tolist()
            if column == "voidr":
                view["state"]["e0"] = float(y[0])
            if column in obs and column not in view["aligned"]:
                values = np.interp(target, x, y)
                view["aligned"][column] = values.tolist()
                view["residual"][column] = [None if a is None else float(v-a)
                                             for a, v in zip(obs[column], values)]


def relative(y, prediction, name):
    """Compute the example metric with percent strain and skip zero observations."""
    if not y:
        return None
    weight = 0.02 if abs(y) < (0.1 if name == "ev" else 5) else 1.
    return weight * abs((prediction-y)/y)


def _mean(groups):
    values = [sum(v)/len(v) for v in groups.values() if v]
    return sum(values)/len(values) if values else None


def summary(data, opts):
    metrics = opts.get("metrics", ["mre", "r"])
    include = opts.get("include", "all")
    groups = {k: {} for k in ("fit", "test", "all")}
    rows = []
    for name, view in data.items():
        meta = view["meta"]
        used = view["used"]
        kind = "fit" if used else "test"
        # A held-out series can request explicit reporting channels in its own metadata.
        fields = meta.get("report_fields")
        fields = ([k.strip() for k in fields.split(",")] if isinstance(fields, str) and fields
                  else view.get("responses", tuple(view["aligned"])))
        for col in fields:
            if col not in view["observed"] or col not in view["aligned"]:
                continue
            values = [(a, v) for a, v in zip(view["observed"][col], view["aligned"][col])
                      if a is not None and v is not None]
            if not values:
                continue
            errs = [relative(y, pred, col) for y, pred in values if y]
            denom = hypot(*(a for a, _ in values))
            r = 1-hypot(*(a-v for a, v in values))/denom if denom else None
            for key in ("all", kind):
                groups[key].setdefault(col, []).extend(errs)
            if ((isinstance(include, list) and name not in include)
                    or (isinstance(include, str) and include not in ("all", "fit", "active", "used", "test", "validation", name))
                    or (include in ("fit", "active", "used") and not used)
                    or (include in ("test", "validation") and used)):
                continue
            state = view["state"] if opts.get("initialstate", True) else {}
            rows.append(dict(name=name, used=used, response=col, count=len(errs),
                             p0=state.get("p0"), e0=state.get("e0"),
                             mre=sum(errs)/len(errs) if errs and "mre" in metrics else None,
                             r=r if r is not None and isfinite(r) and "r" in metrics else None,
                             excel=meta.get("ref_"+col) if opts.get("excelreference") else None))
    return dict(rows=rows, **{k: _mean(v) for k, v in groups.items()})
