"""Explicit, bounded analysis of a fixed model. This module never invokes a solver."""
from contextlib import nullcontext
from dataclasses import replace
import math
from time import perf_counter

import numpy as np

from .calculus import AnalysisWork
from .evaluation import Evaluator, _compile, _Formula
from .logging_api import get_logger
from .model import Diagnostic, Model, RunStopped


log = get_logger(__name__)
_GRID = {"x_min", "x_max", "x_count"}
_FIELDS = {
    "predict": {"x", "table"} | _GRID,
    "slice": {"x_parameter", "x"} | _GRID,
    "surface": {"x_parameter", "x", "y_parameter", "y"} | _GRID,
    "sensitivity": set(),
    "confidence": {"level"},
}
_EPS = float(np.finfo(np.float64).eps)
MAX_POINTS = 100_000
DEFAULT_POINTS = 101
_MAX_VALUES = 1_000_000


def _number(value, field):
    if type(value) not in (int, float) or (type(value) is int and abs(value) >= 2**53):
        raise Diagnostic("E052", detail=field)
    if not math.isfinite(value):
        raise Diagnostic("E056", detail=field)
    return float(value)


def _vector(values, field):
    if type(values) not in (tuple, list):
        raise Diagnostic("E052", detail=field)
    if len(values) > MAX_POINTS:
        raise Diagnostic("E053", detail=field)
    return [_number(x, field) for x in values]


def regular_grid(low, high, count=DEFAULT_POINTS):
    """Equally spaced binary64 samples, with both endpoints preserved exactly."""
    low, high = _number(low, "x_min"), _number(high, "x_max")
    if type(count) is not int or count < 1 or (count == 1) != (low == high) or high < low:
        raise Diagnostic("E052", detail="x_grid")
    if count > MAX_POINTS:
        raise Diagnostic("E053", detail="x_count")
    if count == 1:
        return [low]
    # Opposite endpoints may have a difference greater than the largest float.
    intervals = count-1
    values = [low]
    for i in range(1, intervals):
        value = (low*(intervals-i) + high*i) / intervals
        if not math.isfinite(value):
            fraction = i / intervals
            value = low*(1-fraction) + high*fraction
        if not values[-1] < value < high:
            raise Diagnostic("E052", detail="x_resolution")
        values.append(value)
    values.append(high)
    return values


def _horizontal(options, bounds=None):
    if "x" in options:
        if _GRID.intersection(options):
            raise Diagnostic("E052", detail="x_grid")
        return _vector(options["x"], "x")
    low, high = bounds or (None, None)
    low, high = options.get("x_min", low), options.get("x_max", high)
    return regular_grid(low, high, options.get("x_count", 1 if low == high else DEFAULT_POINTS))


def _domain(parameter, value, choices=None):
    members = parameter.choices if choices is None else choices
    if (parameter.lower is not None and value < parameter.lower or
            parameter.upper is not None and value > parameter.upper or
            parameter.kind in {"whole", "integer"} and not value.is_integer() or
            parameter.kind == "binary" and value not in (0, 1) or
            parameter.kind == "choice" and value not in members):
        raise Diagnostic("E026", parameter.span, parameter.name)


def _axes(model, options):
    used, axes = set(), []
    for axis in ("x", "y") if options["kind"] == "surface" else ("x",):
        key = axis + "_parameter"
        name = options.get(key)
        if type(name) is not str or name not in model.parameter_names or name in used:
            raise Diagnostic("E052", detail=key)
        index = model.parameter_names.index(name)
        parameter = model.expanded_parameters[index]
        low, high = parameter.lower, parameter.upper
        if (low is not None and low == high or
                parameter.kind in {"whole", "integer"} and low is not None and high is not None
                and math.ceil(low) == math.floor(high) or
                parameter.kind == "choice" and len(parameter.choices) == 1):
            raise Diagnostic("E026", parameter.span, name)
        samples = _horizontal(options) if axis == "x" else _vector(options.get(axis), axis)
        if not samples:
            raise Diagnostic("E052", detail=axis)
        if len(samples) > 1:
            increasing = samples[1] > samples[0]
            if any(a == b or (b > a) != increasing for a, b in zip(samples, samples[1:])):
                raise Diagnostic("E052", detail=axis)
        choices = frozenset(parameter.choices) if parameter.kind == "choice" else None
        for value in samples:
            _domain(parameter, value, choices)
        used.add(name)
        axes.append((index, samples))
    return axes


def _sample(model, evaluator, point, options, work):
    axes = _axes(model, options)
    size = math.prod(len(samples) for _, samples in axes)
    if (size > MAX_POINTS or size*(4+len(model.constraints)) > _MAX_VALUES or
            size * max(len(point), len(evaluator.observed), len(model.equations)) > 4_000_000):
        raise Diagnostic("E053", detail="sample_grid")
    if evaluator.predictor and size > work.limit - work.used:
        raise RunStopped("analysis_limit")
    names = model.parameter_names
    x_index, xs = axes[0]
    fixed = dict(zip(names, point, strict=True))
    del fixed[names[x_index]]
    report = dict(x_parameter=names[x_index], x=xs, fixed=fixed, samples=[])
    ys = [None]
    if len(axes) == 2:
        y_index, ys = axes[1]
        del fixed[names[y_index]]
        report.update(y_parameter=names[y_index], y=ys)
    vector = point.copy()
    for y in ys:
        if y is not None:
            vector[y_index] = y
        for x in xs:
            vector[x_index] = x
            work.count()
            value = evaluator(tuple(vector))
            row = dict(x=x, objective=None if model.task == "feasible" else value.objective,
                       feasible=value.feasible, violations=list(value.violations))
            if y is not None:
                row["y"] = y
            if model.task == "solve":
                row["is_root"] = value.is_root
            report["samples"].append(row)
    return report


def predictor_and_constants(columns, rows, outputs):
    """Resolve a single horizontal coordinate, allowing fixed conditions within a table."""
    inputs = [name for name in columns if name not in outputs]
    if len(inputs) == 1:
        return inputs[0], {}
    constants = {}
    for j, name in enumerate(columns):
        if name not in outputs and rows and rows[0][j] is not None and all(r[j] == rows[0][j] for r in rows):
            constants[name] = rows[0][j]
    varying = [name for name in inputs if name not in constants]
    return (varying[0], constants) if len(varying) == 1 else (None, {})


def _python_grid(binding, table, predictor, constants, xs, point, names, work):
    """Evaluate one input-only projection. Never send invented labels to the model."""
    tid = table.index
    index = next(i for i, entry in enumerate(binding.tables) if entry["id"] == tid)
    original = binding.tables[index]
    calls = []
    for call in binding.spec.calls:
        if tid not in call.table_ids:
            continue
        if call.axis and call.axis != predictor:
            raise Diagnostic("E050", call.span, "prediction_axis")
        if any(arg.kind == "slice" and arg.table_id == tid for arg in call.args):
            raise Diagnostic("E050", call.span, "prediction_input_slice")
        # A directory entry is a single joint call. Ordinary entries run only for
        # the selected table. The table directory retains original IDs and metadata.
        directory = any(arg.kind == "tables" for arg in call.args)
        calls.append(call if directory else replace(call, table_ids=(tid,)))
    if not calls or set(original["columns"]) != {predictor, *constants}:
        raise Diagnostic("E050", detail="prediction_input")
    if len(xs) * (len(constants) + 3 + len(original["active"])) > _MAX_VALUES:
        raise Diagnostic("E053", detail="prediction_grid")
    if len(xs) > work.limit - work.used:
        raise RunStopped("analysis_limit")

    query = np.asarray(xs, dtype=float)
    # An aligned model may use the last time as its integration horizon. Keep
    # direct user arrays in request order, and undo any aligned sort on return.
    order = None
    if all(c.axis for c in calls) and np.any(query[1:] < query[:-1]):
        order = np.argsort(query, kind="stable")
        query = query[order]
    columns = {key: (query if key == predictor else np.full(len(xs), constants[key], dtype=float))
               for key in original["columns"]}
    positions = np.arange(1, len(xs)+1, dtype=np.int64)
    row_numbers = positions if order is None else positions[order]
    mask = np.ones(len(xs), dtype=bool)
    for array in (*columns.values(), positions, row_numbers, mask):
        array.setflags(write=False)
    outputs = tuple(original["active"])
    view = dict(original, columns=columns, active=dict.fromkeys(outputs, mask),
                row_numbers=row_numbers, positions=positions, observed={})
    result = np.empty((len(outputs), len(xs)), dtype=float)
    spec, runtime, destinations = binding.spec, binding.runtime_spec, binding.destinations
    try:
        # Context, sampler and runtime must all see exactly the same query. Only
        # the request-local binding changes; all scoring buffers remain untouched.
        binding.tables[index] = binding.runtime_tables[index] = view
        binding.spec = replace(spec, calls=tuple(calls))
        binding.runtime_spec = replace(runtime, calls=tuple(calls))
        binding.destinations = {(tid, name): (j, slice(None)) for j, name in enumerate(outputs)}
        for _ in xs:
            work.count()
        binding.fill(result, dict(zip(names, point, strict=True)), np.asarray(point), None)
        if not np.isfinite(result).all():
            raise Diagnostic("E056", detail="prediction")
        if order is not None:
            result = result[:, np.argsort(order)]
        log.info("analysis prediction table=%d points=%d responses=%d evaluations=%d",
                 tid, len(xs), len(outputs), binding.evaluations)
        return dict(zip(outputs, result, strict=True))
    finally:
        binding.tables[index] = binding.runtime_tables[index] = original
        binding.spec, binding.runtime_spec, binding.destinations = spec, runtime, destinations


def _predict(model, evaluator, point, options, work):
    tables = model.data_blocks
    if len(tables) > 1 and "table" not in options:
        raise Diagnostic("E050", detail="multitable")
    selection = options.get("table", tables[0].index)
    selected = [t for t in tables if (type(selection) is int and t.index == selection)
                or (type(selection) is str and selection and t.name == selection)]
    if len(selected) != 1:
        raise Diagnostic("E052", detail="table_name")
    table = selected[0]
    responses = [fit.column for fit in table.fits]
    excluded = set(responses) | {fit.weight for fit in table.fits}
    predictor, constants = predictor_and_constants(table.columns, table.rows, excluded)
    if not predictor:
        raise Diagnostic("E050", detail="single_predictor")
    definitions = [(name, _compile(expr)) for name, expr in model.definitions]
    formulas = {fit.column: _Formula(fit.expr, definitions) for fit in table.fits
                if fit.expr.op != "prediction"}
    python = len(formulas) != len(responses)
    required = set().union(*(f.variables for f in formulas.values()))
    if not python and required - set(model.parameter_names) - set(constants) != {predictor}:
        raise Diagnostic("E050", detail="single_predictor")
    column = table.columns.index(predictor)
    axis = [row[column] for row in table.rows if row[column] is not None]
    xs = _horizontal(options, (min(axis), max(axis)))
    if not xs:
        raise Diagnostic("E052", detail="x")
    if len(xs) * (len(responses) + 3) > _MAX_VALUES:
        raise Diagnostic("E053", detail="predictions")
    ranges = [[math.inf, -math.inf] for _ in responses]
    # Observation and response offsets belong to the original joint evaluator.
    row_offset = response_offset = 0
    for part in tables:
        if part is table:
            break
        row_offset += len(part.rows)
        response_offset += len(part.fits)
    for (row, response), weight in zip(evaluator.observations, evaluator.weights, strict=True):
        local = response - response_offset
        if weight > 0 and 0 <= local < len(responses):
            x = table.rows[row-row_offset-1][column]
            low, high = ranges[local]
            ranges[local] = [min(x, low), max(x, high)]

    curves = (_python_grid(evaluator.predictor, table, predictor, constants, xs, point,
                           model.parameter_names, work) if python else {})
    scope = dict(zip(model.parameter_names, point, strict=True))
    scope.update(constants)
    samples = []
    for i, x in enumerate(xs):
        if not python:
            work.count()
        elif work.cancel is not None and work.cancel.is_set():
            raise RunStopped("cancelled")
        scope[predictor] = x
        predictions = []
        for name in responses:
            value = curves[name][i] if name in curves else formulas[name](scope)
            if np.ndim(value) or np.iscomplexobj(value) or not np.isfinite(value):
                raise Diagnostic("E056", detail="prediction")
            predictions.append(float(value))
        outside = [name for name, (lo, hi) in zip(responses, ranges) if not lo <= x <= hi]
        samples.append(dict(x=x, predictions=predictions, extrapolated=bool(outside),
                            extrapolated_responses=outside))
    report = dict(input=predictor, responses=responses, samples=samples, response_ranges=ranges,
                  range=[min(pair[0] for pair in ranges), max(pair[1] for pair in ranges)])
    if constants:
        report["fixed_inputs"] = constants
    if "table" in options:
        report.update(table=table.index, table_name=table.name)
    return report


def _affine_response(model):
    """Classify dependence on the unknowns, not on the observed x coordinates."""
    names = dict.fromkeys(model.parameter_names, 1)

    def degree(node):
        if node.op == "name":
            return names.get(node.value, 0)
        degrees = [degree(child) for child in node.args]
        if not any(degrees):
            return 0
        if node.op in ("+", "-", "array", "total", "mean", "transpose"):
            return max(degrees)
        if node.op in ("*", "@", "dot"):
            return min(2, sum(degrees))
        if node.op == "/" and degrees[1] == 0:
            return degrees[0]
        return 2

    for name, expr in model.definitions:
        names[name] = degree(expr)
    return degree(model.fits[0].expr) <= 1


def _perturbations(parameters, point):
    steps = []
    for p, x in zip(parameters, point, strict=True):
        # A unit perturbation scale can move tiny positive rates by several percent.
        # Use their own magnitude on sign-restricted domains. Keep the same two-sided
        # stability test and the unit scale for an unbounded coefficient near zero.
        one_sign = (p.lower is not None and p.lower >= 0) or (p.upper is not None and p.upper <= 0)
        h = _EPS**(1/3) * max(1, abs(x))
        if one_sign:
            h = min(h, 1e-6 * abs(x))
        if p.lower is not None:
            h = min(h, (x - p.lower) / 2)
        if p.upper is not None:
            h = min(h, (p.upper - x) / 2)
        low, high = x-h, x+h
        if not (math.isfinite(low) and math.isfinite(high) and low < x < high):
            raise Diagnostic("E050", p.span, "interior_point")
        _domain(p, low)
        _domain(p, high)
        steps.append((low, high))
    return steps


def _jacobian(evaluator, point, steps, work):
    work.count()
    center = evaluator(tuple(point))
    base = np.asarray(center.predictions)
    jac = np.empty((base.size, len(steps)))
    noise = 0.0
    for i, (lo, hi) in enumerate(steps):
        side = point.copy()
        # A stepped Python trajectory may change branches inside the first
        # perturbation. Test increasingly local pairs without accepting a kink.
        attempts = 5 if evaluator.predictor is not None else 1
        for attempt in range(attempts):
            if attempt:
                h = min(point[i]-lo, hi-point[i]) / 4
                lo, hi = point[i]-h, point[i]+h
                if not lo < point[i] < hi:
                    raise Diagnostic("E050", detail="unstable_derivative")
                log.debug("analysis refining derivative parameter_index=%d attempt=%d", i, attempt)
            side[i] = lo
            work.count()
            minus = np.asarray(evaluator(tuple(side)).predictions)
            side[i] = hi
            work.count()
            plus = np.asarray(evaluator(tuple(side)).predictions)
            left = (base - minus) / (point[i] - lo)
            right = (plus - base) / (hi - point[i])
            magnitude = np.maximum(np.maximum(abs(plus), abs(minus)), abs(base))
            error = 8 * _EPS * magnitude / min(point[i]-lo, hi-point[i])
            tolerance = error + 1e-3 * np.maximum(1, np.maximum(abs(left), abs(right)))
            if np.all(abs(right-left) <= tolerance):
                break
        else:
            raise Diagnostic("E050", detail="unstable_derivative")
        noise = max(noise, float(np.max(error)))
        jac[:, i] = (plus-minus)/(hi-lo)
    if not np.isfinite(jac).all():
        raise Diagnostic("E056", detail="jacobian")
    return center, jac, noise * math.sqrt(jac.size)


def _rms(values):
    """Scale before squaring. A finite column may overflow if squared directly."""
    peak = float(np.max(np.abs(values)))
    return peak * math.sqrt(float(np.mean((values / peak)**2))) if peak else 0.0


def _normalized(absolute, value, scale):
    # A percentage change at zero has no reference magnitude. Keep the raw derivative.
    if not scale or not value:
        return None
    a, i = math.frexp(absolute)
    b, j = math.frexp(abs(value))
    c, k = math.frexp(scale)
    return math.ldexp(a*b/c, i+j-k)


def sensitivity_rows(names, point, absolute, normalized):
    """Stable order with unavailable relative measures after every ranked parameter."""
    rows = [dict(name=name, value=value, absolute_rms=a, normalized_rms=r)
            for name, value, a, r in zip(names, point, absolute, normalized, strict=True)]
    rows.sort(key=lambda row: (row["normalized_rms"] is None, -(row["normalized_rms"] or 0)))
    for index, row in enumerate(rows, 1):
        row["rank"] = index if row["normalized_rms"] is not None else None
    return rows


def _sensitivity(model, point, jac, evaluator, indices, observations):
    """Summarize the existing Jacobian without additional model evaluations."""
    partitions = [[] for _ in indices]
    for i, (_, index) in enumerate(evaluator.observations):
        partitions[index].append(i)
    measured = np.asarray(evaluator.observed)
    groups, predictors = [], {}
    for (table, response, offset), rows in zip(indices, partitions, strict=True):
        if table.index not in predictors:
            excluded = {f.column for f in table.fits} | {f.weight for f in table.fits}
            predictors[table.index], _ = predictor_and_constants(table.columns, table.rows, excluded)
        predictor = predictors[table.index]
        if predictor:
            column = table.columns.index(predictor)
            for i in rows:
                row = evaluator.observations[i][0] - offset - 1
                observations[i]["x"] = table.rows[row][column]
        scale = _rms(measured[rows])
        absolute = [_rms(col) for col in jac[rows].T]
        normalized = [_normalized(a, p, scale) for a, p in zip(absolute, point, strict=True)]
        groups.append(dict(table=table.index, table_name=table.name, response=response,
                           input=predictor, count=len(rows), observed_rms=scale,
                           absolute_rms=absolute, normalized_rms=normalized))

    # Aggregate after normalization so a change of units in one response does not
    # change the ranking. Report every zero-scale group, but omit it from this mean.
    usable = [g for g in groups if g["observed_rms"]]
    count = sum(g["count"] for g in usable)
    relative = [
        math.hypot(*(g["normalized_rms"][j] * math.sqrt(g["count"]/count) for g in usable))
        if count and p else None for j, p in enumerate(point)
    ]
    absolute = groups[0]["absolute_rms"] if len(groups) == 1 else [_rms(col) for col in jac.T]
    return dict(sensitivity=sensitivity_rows(model.parameter_names, point, absolute, relative),
                sensitivity_groups=groups, normalized_count=count)


def _statistics(model, evaluator, point, options, work):
    parameters = model.expanded_parameters
    n, m = len(parameters), len(evaluator.observed)
    if not n or any(p.kind != "real" for p in parameters) or any(f.weight for f in model.fits):
        raise Diagnostic("E050", detail="ordinary_least_squares")
    if m > MAX_POINTS or (n+2)*m > _MAX_VALUES or n > 256:
        raise Diagnostic("E053", detail="jacobian")
    confidence = options["kind"] == "confidence"
    if confidence:
        if model.loss == "mae" or (len(model.data_blocks) > 1 and model.loss not in ("sse", "mse", "rmse")):
            raise Diagnostic("E050", detail="ordinary_least_squares")
        level = _number(options.get("level", .95), "level")
        if not 0 < level < 1:
            raise Diagnostic("E052", detail="level")
        if len(model.fits) != 1 or not all(evaluator.mask) or any(
                p.lower is not None or p.upper is not None for p in parameters):
            raise Diagnostic("E050", detail="unbounded_complete_single_response")
        if m <= n:
            raise Diagnostic("E050", detail="degrees_of_freedom")
        if not _affine_response(model):
            raise Diagnostic("E050", detail="affine_parameters_required")

    steps = _perturbations(parameters, point)
    if evaluator.predictor and 1+2*n > work.limit - work.used:
        raise RunStopped("analysis_limit")
    center, jac, noise = _jacobian(evaluator, point, steps, work)
    if work.cancel is not None and work.cancel.is_set():
        raise RunStopped("cancelled")
    u, singular, vt = np.linalg.svd(jac, full_matrices=False)
    if not math.isfinite(noise) or not np.isfinite(singular).all():
        raise Diagnostic("E056", detail="jacobian_scale")
    tolerance = float(max(noise, singular[0] * max(math.sqrt(_EPS), max(m, n)*_EPS)))
    rank = int(np.count_nonzero(singular > tolerance))
    indices = []
    offset = 0
    for table in model.data_blocks:
        indices.extend((table, fit.column, offset) for fit in table.fits)
        offset += len(table.rows)
    responses = [column for _, column, _ in indices]
    observations = []
    for row, index in evaluator.observations:
        table, name, offset = indices[index]
        item = dict(row=table.row_numbers[row-offset-1], response=name)
        if len(model.data_blocks) > 1 or table.explicit_rows:
            item.update(table=table.index, local_row=row-offset)
        observations.append(item)
    sse = center.objective if model.loss == "sse" else math.fsum(v*v for v in center.residuals)
    if not math.isfinite(sse):
        raise Diagnostic("E056", detail="analysis")
    report = dict(method="central_difference", jacobian=jac.tolist(), rank=rank, rank_tolerance=tolerance,
                  dof=m-rank, identifiable=rank == n, responses=responses, sse=sse,
                  observations=observations)
    if model.loss != "sse":
        report.update(objective=center.objective, loss=model.loss)
    if not confidence:
        if evaluator.predictor:
            report["refinement_pairs"] = (work.used - (1+2*n)) // 2
        report.update(_sensitivity(model, point, jac, evaluator, indices, observations))
        log.info("sensitivity summary parameters=%d observations=%d scaled=%d groups=%d",
                 n, m, report["normalized_count"], len(indices))
        return report
    if rank != n:
        raise Diagnostic("E050", detail="rank_deficient")
    residual_norm = math.hypot(*center.residuals)
    floor = 32 * _EPS * max(math.hypot(*center.predictions), math.hypot(*center.observed))
    if sse <= 0 or residual_norm <= floor:
        raise Diagnostic("E050", detail="unresolved_residual_scale")
    # Full-rank affine least squares is stationary exactly when U.T @ residuals = 0.
    stationarity = float(np.max(abs(u.T @ center.residuals)))
    limit = max(floor, 8 * math.sqrt(_EPS) * residual_norm)
    if stationarity > limit:
        raise Diagnostic("E050", detail="not_least_squares_estimate")
    from scipy.stats import t
    critical = float(t.isf((1-level)/2, m-n))
    variance = sse / (m-n)
    intervals = []
    for name, estimate, vector in zip(model.parameter_names, point, vt.T, strict=True):
        error = math.hypot(*(vector / singular * math.sqrt(variance)))
        low, high = estimate - critical*error, estimate + critical*error
        if not (math.isfinite(low) and math.isfinite(high) and low < estimate < high):
            raise Diagnostic("E056", detail="interval_precision")
        intervals.append(dict(name=name, estimate=estimate, standard_error=error, lower=low, upper=high))
    report.update(method="linear_ols_student_t", level=level, critical=critical, variance=variance,
                  residual_noise_floor=floor, stationarity=stationarity, stationarity_limit=limit,
                  intervals=intervals)
    return report


def _analyze(model, options, work, allow_prediction):
    if type(options) is not dict or any(type(k) is not str for k in options):
        raise Diagnostic("E052", detail="analysis")
    kind = options.get("kind")
    if type(kind) is not str or kind not in _FIELDS or options.keys() - ({"kind", "parameters"} | _FIELDS[kind]):
        raise Diagnostic("E052", detail="analysis")
    if (type(model) is not Model or model.dynamics is not None or
            model.task not in ("fit", "minimize", "maximize", "feasible", "solve")):
        raise Diagnostic("E050", detail="static_model")
    if ((model.task == "fit") != bool(model.fits) or
            (model.task == "solve") != bool(model.equations) or
            (model.task in ("minimize", "maximize")) != (model.objective is not None) or
            (model.task == "feasible" and not model.constraints) or
            any(p.kind not in ("real", "whole", "integer", "binary", "choice") for p in model.parameters)):
        raise Diagnostic("E050", detail="static_model")
    if model.prediction:
        if allow_prediction is not True:
            raise Diagnostic("E040", detail="trust_python")
        if kind == "confidence":
            raise Diagnostic("E050", detail="affine_parameters_required")
        if model.parameter_constraints:
            raise Diagnostic("E050", detail="prediction_parameter_constraints")
        from .prediction_binding import active_tables
        model, _ = active_tables(model)
    point = _vector(options.get("parameters"), "parameters")
    if len(point) != len(model.expanded_parameters):
        raise Diagnostic("E026", detail="parameters")
    for parameter, value in zip(model.expanded_parameters, point, strict=True):
        _domain(parameter, value)
    try:
        evaluator = Evaluator(model)
    except (KeyError, ValueError, IndexError) as exc:
        raise Diagnostic("E030", detail="model_data") from exc
    # Authorization is a host-only capability, never a field in options.
    # Session creation is lazy and happens only after method-specific checks.
    with evaluator.predictor.authorized(work.cancel) if evaluator.predictor else nullcontext():
        if kind in ("slice", "surface"):
            data = _sample(model, evaluator, point, options, work)
        else:
            if (model.task != "fit" or not model.fits or model.constraints or
                    any(p.binding != "global" for p in model.parameters)):
                raise Diagnostic("E050", detail="global_unconstrained_fit")
            if kind == "predict":
                data = _predict(model, evaluator, point, options, work)
            else:
                data = _statistics(model, evaluator, point, options, work)
    return dict(kind=kind, parameters=point, parameter_names=list(model.parameter_names),
                fe=0, analysis_count=work.used, **data)


def analyze(model: Model, options: dict, *, cancel=None, limit=20_000, allow_prediction=False) -> dict:
    """Charge actual analysis points. Only the verified host may enable prediction."""
    start = perf_counter()
    work = AnalysisWork(cancel=cancel)
    log.info("analysis start")
    try:
        if type(limit) is not int or not 0 < limit < 2**53:
            raise Diagnostic("E052", detail="max_analysis")
        work.limit = min(limit, MAX_POINTS)
        if cancel is not None and not callable(getattr(cancel, "is_set", None)):
            raise Diagnostic("E052", detail="cancel")
        if cancel is not None and cancel.is_set():
            raise RunStopped("cancelled")
        with np.errstate(divide="raise", over="raise", invalid="raise"):
            result = _analyze(model, options, work, allow_prediction)
        if cancel is not None and cancel.is_set():
            raise RunStopped("cancelled")
    except (Diagnostic, RunStopped) as exc:
        exc.analysis_count = work.used
        log.info("analysis stopped code=%s used=%d elapsed=%.6f", exc.code, work.used, perf_counter()-start)
        raise
    except (ArithmeticError, np.linalg.LinAlgError) as exc:
        issue = Diagnostic("E056", detail="analysis")
        issue.analysis_count = work.used
        log.exception("analysis numerical failure used=%d elapsed=%.6f", work.used, perf_counter()-start)
        raise issue from exc
    except Exception as exc:
        exc.analysis_count = work.used
        log.exception("analysis failed used=%d elapsed=%.6f", work.used, perf_counter()-start)
        raise
    log.info("analysis end kind=%s used=%d elapsed=%.6f", result["kind"], work.used, perf_counter()-start)
    return result
