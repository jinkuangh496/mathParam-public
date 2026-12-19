"""Bind MP result declarations and run explicitly budgeted post-fit work on the verified model."""
from contextlib import nullcontext
from dataclasses import replace
from math import isfinite
import sys

import numpy as np

from . import curve_values
from .logging_api import get_logger
from .model import Diagnostic, InvalidTrial, RunStopped, Span

log = get_logger(__name__)


def attach(model, statements):
    """Validate names and limits at F4, with no evaluation or Python import from a document."""
    tables = {t.name or str(t.index): set(t.columns) for t in model.data_blocks}
    styles = {s["title"] for s in statements if s["kind"] == "style"}
    names = set()
    report = next((s for s in statements if s["kind"] == "curvereport"), {})
    extra = set(report.get("outputs", []))
    for s in statements:
        kind, title = s["kind"], s["title"]
        span = Span(s["line"], 1, s["end_line"], 2)

        def invalid(key):
            raise Diagnostic("E028", span, key)

        if kind in ("plotview", "copyplot"):
            continue
        if kind in ("saveplot", "savetable", "saveresult"):
            from .output_commands import target_key
            target = ("file", target_key(s))
            if target in names:
                invalid(title)
            names.add(target)
            continue
        if (kind, title) in names or kind == "curvereport" and s is not report:
            invalid(title or kind)
        names.add((kind, title))
        if "style" in s and s["style"] not in styles:
            invalid(s["style"])
        if kind == "chart":
            if not s["series"] and not ("x" in s and "y" in s):
                invalid("x/y")
            for pair in (s["series"] or [s]):
                for name in ([pair["table"]] if "table" in pair else s.get("tables", list(tables))):
                    if name not in tables:
                        invalid(name)
                    if "path" not in s:
                        for field in (pair["x"], pair["y"]):
                            for part in field.split("/"):
                                if part.strip() not in tables[name] | extra:
                                    invalid(part)
        elif kind == "historyplot":
            if (s.get("x", "generation").lower() not in ("generation", "fe")
                    or s.get("y", "bestobjective").lower() not in ("bestobjective", "objective")):
                invalid("historyPlot")
        elif kind == "curvereport":
            if not tables:
                invalid("table")
            include = s.get("include", "all")
            if ((isinstance(include, list) and set(include)-tables.keys())
                    or (isinstance(include, str) and include not in tables and include not in
                        ("all","active","used","fit","test","validation"))):
                invalid("include")
            if set(s.get("metrics", [])) - {"mre", "r"}:
                invalid("metrics")
            if any(key in s for key in ("trajectory", "axis", "outputs")):
                if (not model.prediction or not model.prediction.use_mp or not extra
                        or s.get("trajectory") not in {c.name for c in model.prediction.calls}
                        or not all(s.get("axis") in cols for cols in tables.values())):
                    invalid("trajectory")
        elif kind == "sensitivity":
            if (not model.parameters or model.task not in ("fit", "minimize", "maximize")
                    or model.dynamics or any(p.kind != "real" or p.binding != "global" for p in model.parameters)):
                raise Diagnostic("E050", span, "sensitivity")
            if (s.get("run", "auto") not in ("auto", "manual") or s.get("center", "best") != "best"
                    or s.get("metric", "objective") not in ("mre", "objective")
                    or (s.get("metric") == "mre" and model.task != "fit")
                    or set(s.get("plots", ())) - {"ranking", "individual", "combined", "sampleerror"}):
                invalid("sensitivity")
            n = s.get("samples", 256 if s.get("method")=="scipysobol" else 20)
            if s.get("method")=="scipysobol":
                s.setdefault("samples", n)
            if s.get("method") == "salibmorris":
                levels = s.get("levels", 4)
                if type(levels) is not int or levels % 2 or not 4 <= levels <= 100:
                    invalid("levels")
                if s.get("sampling", "continuous") != "continuous":
                    invalid("sampling")
            elif "levels" in s:
                invalid("levels")
            if s.get("method") == "scipysobol" and n & (n-1):
                invalid("samples")
            if "lowerpercent" in s or "upperpercent" in s:
                if ("range" in s or "absolute" in s or not s.get("lowerpercent",0)<0<s.get("upperpercent",0)):
                    invalid("lowerPercent/upperPercent")
            d = len(model.expanded_parameters)
            if n < 2 or n > 100000 or n*(d+2)*d > 4000000:
                raise Diagnostic("E053", span, "samples")
    return replace(model, presentation=tuple(statements))


def figures(row, lang="zh_CN"):
    from .figure_builder import build
    row["figures"] = build(row, lang)


def preview(row, model, *, show):
    row["presentation"] = list(model.presentation)
    if show:
        row["curve_data"] = curve_values.from_row(row, model)
        figures(row)


def _sensitivity(plan, options, point, work, notify):
    from .parameter_sensitivity import DEFAULT_OPTIONS, compute
    model, evaluator = plan.model, plan.evaluator
    names = model.parameter_names
    if (not isinstance(point, (list, tuple)) or len(point) != len(names)
            or not all(type(v) in (int, float) and isfinite(v) for v in point)
            or not evaluator.parameter_check(point)[0]):
        raise Diagnostic("E026", detail="parameters")
    bounds = {p.name: (p.lower if p.lower is not None else -sys.float_info.max,
                       p.upper if p.upper is not None else sys.float_info.max, p.decimals)
              for p in model.expanded_parameters}
    selection = {k: v for k, v in options.items() if k in DEFAULT_OPTIONS}
    raw_mre = options.get("metric") == "mre" and not options.get("penalty", False)
    fields = [f.column for t in model.data_blocks for f in t.fits]
    positions = [(fields[i], y) for (_, i), y in zip(evaluator.observations, evaluator.observed)]
    before = work.used

    def objective(values):
        vector = tuple(values[k] for k in names)
        work.count()
        if work.used == before+1 or (work.used-before) % 10 == 0:
            notify(work.used)
        try:
            if not evaluator.parameter_check(vector)[0]:
                raise FloatingPointError
            result = evaluator(vector, work=work)
        except Diagnostic as exc:
            if isinstance(exc, InvalidTrial) or exc.code == "E056" or getattr(exc, "recoverable", False):
                raise FloatingPointError from exc
            raise
        if not result.feasible:
            raise FloatingPointError
        if not raw_mre:
            return result.objective
        grouped = {}
        for (name, y), v in zip(positions, result.predictions, strict=True):
            if y:
                grouped.setdefault(name, []).append(curve_values.relative(y, v, name))
        if not grouped:
            raise FloatingPointError
        return sum(sum(col)/len(col) for col in grouped.values()) / len(grouped)

    log.info("parameter analysis start method=%s dimensions=%d", options.get("method","css"),len(names))
    try:
        values = compute(dict(zip(names, point)), bounds, objective, selection,
                         cancel=work.cancel.is_set if work.cancel else None)
    except (TypeError, ValueError, ArithmeticError) as exc:
        raise Diagnostic("E056", detail="sensitivity") from exc
    values.update(analysis_count=work.used-before, fe=0, title=options["title"],
                  metric="mre" if raw_mre else "objective")
    notify(work.used)
    return values


def manual(plan, analysis, work, notify):
    """Run one declared analysis or validated result-panel options, never an optimization."""
    from .parameter_sensitivity import DEFAULT_OPTIONS, METHODS
    if set(analysis) - {"kind", "title", "parameters", "options"}:
        raise Diagnostic("E052", detail="analysis")
    if "options" in analysis:
        opts = analysis["options"]
        if (not isinstance(opts, dict) or opts.keys() - (set(DEFAULT_OPTIONS) | {"metric","penalty","plots"})
                or opts.get("method", "css") not in METHODS
                or type(opts.get("penalty", False)) is not bool
                or not isinstance(opts.get("plots", []), list)
                or any(not isinstance(p, str) for p in opts.get("plots", []))
                or type(opts.get("samples", 20)) is not int
                or any(type(opts[k]) not in (int, float) or not isfinite(opts[k])
                       for k in ("absolute", "lowerpercent", "upperpercent", "range")
                       if k in opts and opts[k] is not None)):
            raise Diagnostic("E052", detail="sensitivity")
        options = dict(opts, kind="sensitivity", line=1, end_line=1, title=opts.get("method","css"))
        attach(plan.model, [options])
    else:
        options = next((s for s in plan.model.presentation
                        if s["kind"] == "sensitivity" and s["title"] == analysis.get("title")), None)
        if not options:
            raise Diagnostic("E052", detail="sensitivity")
    predictor = plan.evaluator.predictor
    try:
        with predictor.authorized(work.cancel) if predictor else nullcontext():
            analysis_data = _sensitivity(plan, options, analysis.get("parameters"), work, notify)
            analysis_data.update(kind="parameter_sensitivity", options=options, parameters=analysis["parameters"],
                                 parameter_names=list(plan.model.parameter_names))
            from .figure_builder import build
            analysis_data["figures"] = build(dict(presentation=[options],
                                                   sensitivities={options["title"]: analysis_data}))
            return analysis_data
    except (RunStopped, Diagnostic) as exc:
        exc.analysis_count = work.used
        raise


def finish(preview_row, result, plan, work, history, probe, notify):
    """Capture a result snapshot without changing the fitted point or optimization ledger."""
    point = result.get("point") or result.get("best_feasible")
    if not point or result.get("status") not in ("limit", "completed"):
        return
    started = work.used
    model = plan.model
    row = {**preview_row, **result}
    data = curve_values.from_row(row, model)
    row.update(curve_data=data, optimization_history=history or [], sensitivities={},
               presentation_issues=[])
    if not probe and any(s["kind"]=="historyplot" and s.get("x","generation").lower()=="generation"
                         for s in model.presentation) and not any("generation" in h for h in history or ()):
        row["presentation_issues"].append("generation: N/A")
    for spec in model.presentation:
        kind = spec["kind"]
        try:
            if kind == "curvereport":
                if "trajectory" in spec and probe != "step" and not getattr(plan.evaluator.predictor, "debug", None):
                    curve_values.full_trajectories(plan, data, point["parameters"], spec, work)
                row["curve_report"] = curve_values.summary(data, spec)
            if kind == "sensitivity" and not probe:
                default = "auto" if spec.get("method", "css") == "css" else "manual"
                if spec.get("run", default) == "auto":
                    row["sensitivities"][spec["title"]] = _sensitivity(
                        plan, spec, point["parameters"], work, notify)
        except (Diagnostic, RunStopped) as exc:
            log.warning("postprocess stopped kind=%s reason=%s count=%d", kind, exc, work.used)
            row["presentation_issues"].append(f'{spec["title"] or kind} · {exc.code} {getattr(exc, "detail", "")}')
            if isinstance(exc, RunStopped):
                result.update(status=exc.code, reason=exc.code)
                break
    figures(row)
    result["analysis_count"] = result.get("analysis_count", 0) + work.used-started
    for key in ("curve_data", "curve_report", "optimization_history", "sensitivities",
                "figures", "presentation_issues"):
        if key in row:
            result[key] = row[key]
    log.info("postprocess complete tables=%d figures=%d analysis=%d",
             len(data), len(result["figures"]), work.used-started)
