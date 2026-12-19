"""Bounded scalar parameter sensitivity analysis without plotting or model coupling.

Public interface: ``compute(parameters, bounds, evaluate, options, cancel=None)``.
The result is a JSON-safe dictionary with local curves or Sobol indices.  Invalid
numeric evaluations are recorded as ``None``; cancellation raises
``mathparam.model.RunStopped("cancelled")``.

``method="sobol"`` keeps the workbook estimator; ``method="scipysobol"`` uses
``scipy.stats.sobol_indices`` and requires a power-of-two sample count.
``lowerpercent``/``upperpercent`` override ``range`` for nonzero centers, while
``absolute`` then applies only as the zero-center fallback.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
import math
import numbers
import warnings

import numpy as np

from .logging_api import get_logger
from .model import RunStopped


log = get_logger(__name__)

METHODS = ("css", "partial", "morris", "sobol", "scipysobol", "salibmorris")
SAMPLINGS = ("continuous", "quantized")
NORMALIZATIONS = ("maximum",)
DEFAULT_OPTIONS = {
    "method": "css",
    "range": 10.0,
    "levels": 4,
    "lowerpercent": None,
    "upperpercent": None,
    "samples": 20,
    "sampling": "continuous",
    "normalize": "maximum",
    "seed": 23,
    "absolute": None,
}
MAX_SAMPLES = 100_000
MAX_EVALUATIONS = 1_000_000


@dataclass(frozen=True, slots=True)
class _Options:
    method: str
    percent: float
    lower_percent: float | None
    upper_percent: float | None
    samples: int
    sampling: str
    normalize: str
    seed: int
    absolute: float | None
    levels: int


@dataclass(frozen=True, slots=True)
class _Problem:
    names: tuple[str, ...]
    center: tuple[float, ...]
    lower: tuple[float, ...]
    upper: tuple[float, ...]
    decimals: tuple[int | None, ...]
    fixed: tuple[bool, ...]
    lower_extent: tuple[float, ...]
    upper_extent: tuple[float, ...]


def _clean_zero(value):
    return 0.0 if value == 0.0 else value


def _real(value, field):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, numbers.Real):
        raise TypeError(f"{field} must be a real number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{field} must be finite")
    return _clean_zero(number)


def _integer(value, field):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, numbers.Integral):
        raise TypeError(f"{field} must be an integer")
    return int(value)


def _parse_options(options):
    if options is None:
        supplied = {}
    elif isinstance(options, Mapping):
        supplied = dict(options)
    else:
        raise TypeError("options must be a mapping")
    for key in supplied:
        if key not in DEFAULT_OPTIONS:
            raise ValueError(f"unknown option: {key!r}")
    merged = dict(DEFAULT_OPTIONS)
    merged.update(supplied)

    method = merged["method"]
    if not isinstance(method, str) or method not in METHODS:
        raise ValueError(
            "method must be one of css, partial, morris, sobol, scipysobol, salibmorris"
        )
    percent = _real(merged["range"], "range")
    if percent <= 0.0:
        raise ValueError("range must be positive")
    raw_lower_percent = merged["lowerpercent"]
    raw_upper_percent = merged["upperpercent"]
    if (raw_lower_percent is None) != (raw_upper_percent is None):
        raise ValueError("lowerpercent and upperpercent must be provided together")
    if raw_lower_percent is None:
        lower_percent = upper_percent = None
    else:
        lower_percent = _real(raw_lower_percent, "lowerpercent")
        upper_percent = _real(raw_upper_percent, "upperpercent")
        if not (lower_percent < 0.0 < upper_percent):
            raise ValueError("require lowerpercent < 0 < upperpercent")
    samples = _integer(merged["samples"], "samples")
    if samples < 2:
        raise ValueError("samples must be at least 2")
    if samples > MAX_SAMPLES:
        raise ValueError(f"samples exceeds the limit of {MAX_SAMPLES}")
    if method == "scipysobol" and samples & (samples - 1):
        raise ValueError("scipysobol requires samples to be a power of 2")
    sampling = merged["sampling"]
    if not isinstance(sampling, str) or sampling not in SAMPLINGS:
        raise ValueError("sampling must be continuous or quantized")
    levels = _integer(merged["levels"], "levels")
    if method == "salibmorris":
        if not (4 <= levels <= 100 and levels % 2 == 0):
            raise ValueError("SALib Morris requires an even level count from 4 to 100")
        if sampling != "continuous":
            raise ValueError("SALib trajectories require continuous sampling")
    elif "levels" in supplied:
        raise ValueError("levels is only used by SALib Morris")
    normalize = merged["normalize"]
    if not isinstance(normalize, str) or normalize not in NORMALIZATIONS:
        raise ValueError("normalize must be maximum")
    seed = _integer(merged["seed"], "seed")
    if seed < 0:
        raise ValueError("seed must be non-negative")
    absolute = merged["absolute"]
    if absolute is not None:
        absolute = _real(absolute, "absolute")
        if absolute <= 0.0:
            raise ValueError("absolute must be positive")
    return _Options(
        method,
        percent,
        lower_percent,
        upper_percent,
        samples,
        sampling,
        normalize,
        seed,
        absolute,
        levels,
    )


def _quantize_decimal(value, decimals):
    if decimals is None:
        return value
    if decimals <= 15:
        factor = 10.0 ** decimals
        scaled = value * factor
        if math.isfinite(scaled):
            result = round(scaled) / factor
            return _clean_zero(result)
    if decimals == 0:
        quantum = Decimal(1)
    elif decimals > 1074:
        return value
    else:
        quantum = Decimal(1).scaleb(-decimals)
    with localcontext() as context:
        context.prec = min(2000, max(50, decimals + 340))
        result = float(
            Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_EVEN)
        )
    return _clean_zero(result)


def _place(raw, lower, upper, decimals, sampling):
    if not math.isfinite(raw):
        raw = upper if raw > 0.0 else lower
    if sampling == "quantized":
        raw = _quantize_decimal(raw, decimals)
    if raw < lower:
        raw = lower
    elif raw > upper:
        raw = upper
    return _clean_zero(raw)


def _build_problem(parameters, bounds, options):
    if not isinstance(parameters, Mapping):
        raise TypeError("parameters must be a mapping")
    if not isinstance(bounds, Mapping):
        raise TypeError("bounds must be a mapping")
    names = tuple(parameters)
    for name in names:
        if not isinstance(name, str) or not name:
            raise ValueError("parameter names must be non-empty strings")
    if len(bounds) != len(names) or any(name not in bounds for name in names):
        raise ValueError("bounds must define exactly the parameters")

    center, lower, upper, decimals, fixed = [], [], [], [], []
    lower_extent, upper_extent = [], []
    asymmetric = options.lower_percent is not None
    for name in names:
        entry = bounds[name]
        if isinstance(entry, (str, bytes, Mapping)):
            raise TypeError(f"bounds[{name!r}] must be a (lower, upper, decimals) sequence")
        try:
            values = tuple(entry)
        except TypeError:
            raise TypeError(
                f"bounds[{name!r}] must be a (lower, upper, decimals) sequence"
            ) from None
        if len(values) != 3:
            raise ValueError(f"bounds[{name!r}] must contain three items")
        low = _real(values[0], f"bounds[{name!r}].lower")
        high = _real(values[1], f"bounds[{name!r}].upper")
        if low > high:
            raise ValueError(f"bounds[{name!r}] lower exceeds upper")
        digits = values[2]
        if digits is not None:
            digits = _integer(digits, f"bounds[{name!r}].decimals")
            if digits < 0:
                raise ValueError(f"bounds[{name!r}].decimals must be non-negative")
        value = _real(parameters[name], f"parameters[{name!r}]")
        if value < low or value > high:
            raise ValueError(f"parameters[{name!r}] lies outside its bounds")
        if asymmetric and value != 0.0:
            scale = abs(value)
            low_width = scale * ((-options.lower_percent) / 100.0)
            high_width = scale * (options.upper_percent / 100.0)
        elif options.absolute is not None:
            low_width = high_width = options.absolute
        else:
            low_width = high_width = abs(value) * (options.percent / 100.0)
        if not (math.isfinite(low_width) and math.isfinite(high_width)):
            raise ValueError(f"perturbation width for {name!r} is not finite")
        center.append(value)
        lower.append(low)
        upper.append(high)
        decimals.append(digits)
        fixed.append(low == high)
        lower_extent.append(_clean_zero(low_width))
        upper_extent.append(_clean_zero(high_width))
    return _Problem(
        names,
        tuple(center),
        tuple(lower),
        tuple(upper),
        tuple(decimals),
        tuple(fixed),
        tuple(lower_extent),
        tuple(upper_extent),
    )


def _objective(value):
    if value is None:
        return None
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, numbers.Real):
        raise TypeError("evaluate must return a real number or None")
    number = float(value)
    if not math.isfinite(number):
        return None
    return _clean_zero(number)


class _Run:
    def __init__(self, problem, options, evaluate, cancel):
        self.problem = problem
        self.options = options
        self.evaluate = evaluate
        self.cancel = cancel
        self.cache = {}
        self.sample_keys = []
        self._sample_seen = set()
        self.center_key = tuple(problem.center)
        self.center_objective = None
        self.count = 0

    def check_cancel(self):
        if self.cancel is not None and self.cancel():
            raise RunStopped("cancelled")

    def _call(self, key):
        params = dict(zip(self.problem.names, key, strict=True))
        try:
            raw = self.evaluate(params)
        except FloatingPointError:
            return None
        return _objective(raw)

    def evaluate_center(self):
        self.check_cancel()
        self.count += 1
        value = self._call(self.center_key)
        self.cache[self.center_key] = value
        self.center_objective = value
        return value

    def evaluate_point(self, key):
        self.check_cancel()
        key = tuple(_clean_zero(float(value)) for value in key)
        if key in self.cache:
            return self.cache[key]
        self.count += 1
        value = self._call(key)
        self.cache[key] = value
        if key != self.center_key and key not in self._sample_seen:
            self._sample_seen.add(key)
            self.sample_keys.append(key)
        return value


def _mean(values):
    if not values:
        return None
    scale = max(abs(value) for value in values)
    if not math.isfinite(scale):
        return None
    if scale == 0.0:
        return 0.0
    try:
        total = math.fsum(value / scale for value in values)
    except OverflowError:
        return None
    result = scale * (total / len(values))
    return _clean_zero(result) if math.isfinite(result) else None


def _rms(values):
    if not values:
        return None
    scale = max(abs(value) for value in values)
    if not math.isfinite(scale):
        return None
    if scale == 0.0:
        return 0.0
    try:
        total = math.fsum((value / scale) ** 2 for value in values)
    except OverflowError:
        return None
    result = scale * math.sqrt(total / len(values))
    return _clean_zero(result) if math.isfinite(result) else None


def _variance(values):
    if not values:
        return None
    mean = _mean(values)
    if mean is None:
        return None
    diffs = []
    for value in values:
        diff = value - mean
        if not math.isfinite(diff):
            return None
        diffs.append(diff)
    scale = max(abs(value) for value in diffs)
    if scale == 0.0:
        return 0.0
    try:
        total = math.fsum((value / scale) ** 2 for value in diffs)
    except OverflowError:
        return None
    result = (scale * scale) * (total / len(diffs))
    return _clean_zero(result) if math.isfinite(result) else None


def _local_axes(problem, options, run):
    half = options.samples // 2
    axes = []
    for index in range(len(problem.names)):
        low_extent = problem.lower_extent[index]
        high_extent = problem.upper_extent[index]
        if problem.fixed[index] or (low_extent == 0.0 and high_extent == 0.0):
            axes.append(())
            continue
        values = set()
        center = problem.center[index]
        offsets = []
        if low_extent:
            offsets.extend(
                -low_extent * (position / half)
                for position in range(1, half + 1)
            )
        if high_extent:
            offsets.extend(
                high_extent * (position / half)
                for position in range(1, half + 1)
            )
        if options.samples % 2:
            offsets.append(0.0)
        for offset in offsets:
            raw = center + offset
            value = _place(
                raw,
                problem.lower[index],
                problem.upper[index],
                problem.decimals[index],
                options.sampling,
            )
            if value != center:
                values.add(value)
        ordered = tuple(sorted(values))
        axes.append(ordered)
        for value in ordered:
            point = list(problem.center)
            point[index] = value
            run.evaluate_point(tuple(point))
    return tuple(axes)


def _local_indices(problem, options, run, axes):
    indices = []
    for index, name in enumerate(problem.names):
        x_values = list(axes[index])
        y_values = []
        for x_value in x_values:
            point = list(problem.center)
            point[index] = x_value
            y_values.append(run.cache[tuple(point)])

        center = problem.center[index]
        center_y = run.center_objective
        raw = None
        valid = 0
        status = None

        if problem.fixed[index]:
            status = "fixed"
        elif (
            problem.lower_extent[index] == 0.0
            and problem.upper_extent[index] == 0.0
        ):
            status = (
                "zero_center"
                if center == 0.0 and options.absolute is None
                else "degenerate"
            )
        elif not x_values:
            status = "degenerate"
        elif options.method == "css":
            weighted = []
            if len(x_values) == 1:
                if y_values[0] is not None and center_y is not None:
                    denominator = x_values[0] - center
                    if denominator != 0.0:
                        derivative = (y_values[0] - center_y) / denominator
                        term = derivative * x_values[0]
                        if math.isfinite(derivative) and math.isfinite(term):
                            weighted.append(term)
            else:
                for position in range(len(x_values)):
                    if position == 0:
                        left, right = 0, 1
                    elif position == len(x_values) - 1:
                        left, right = position - 1, position
                    else:
                        left, right = position - 1, position + 1
                    left_y, right_y = y_values[left], y_values[right]
                    if left_y is None or right_y is None:
                        continue
                    denominator = x_values[left] - x_values[right]
                    if denominator == 0.0:
                        continue
                    derivative = (left_y - right_y) / denominator
                    if not math.isfinite(derivative):
                        continue
                    term = derivative * x_values[position]
                    if math.isfinite(term):
                        weighted.append(term)
            valid = len(weighted)
            if valid:
                raw = _rms(weighted)
                status = (
                    "partial"
                    if any(value is None for value in y_values)
                    else "ok"
                )
            else:
                status = "no_valid_samples"
        else:
            if center == 0.0:
                status = "zero_center"
            elif center_y is None:
                status = "center_invalid"
            elif center_y == 0.0:
                status = "zero_objective"
            else:
                span = max(x_values + [center]) - min(x_values + [center])
                if not math.isfinite(span):
                    span = None
                terms = []
                for x_value, y_value in zip(x_values, y_values, strict=True):
                    if y_value is None:
                        continue
                    delta_x = x_value - center
                    if delta_x == 0.0:
                        continue
                    relative_x = delta_x / center
                    relative_y = (y_value - center_y) / center_y
                    if (
                        not math.isfinite(relative_x)
                        or not math.isfinite(relative_y)
                        or relative_x == 0.0
                    ):
                        continue
                    eta = relative_y / relative_x
                    if not math.isfinite(eta):
                        continue
                    if options.method == "partial":
                        if span is None:
                            continue
                        scaled = eta * (span / center)
                        if not math.isfinite(scaled):
                            continue
                        terms.append(scaled)
                    else:
                        terms.append(abs(eta))
                valid = len(terms)
                if valid:
                    raw = (
                        _rms(terms)
                        if options.method == "partial"
                        else _mean(terms)
                    )
                    if raw is not None:
                        status = (
                            "partial"
                            if any(value is None for value in y_values)
                            else "ok"
                        )
                    else:
                        status = "no_valid_samples"
                else:
                    status = "no_valid_samples"

        indices.append(
            {
                "name": name,
                "value": None,
                "raw": raw,
                "total": None,
                "valid": int(valid),
                "x": [float(value) for value in x_values],
                "y": [value for value in y_values],
                "status": status,
            }
        )
    return indices


def _normalize_maximum(indices):
    maximum = None
    for entry in indices:
        raw = entry["raw"]
        if raw is not None and (maximum is None or raw > maximum):
            maximum = raw
    for entry in indices:
        raw = entry["raw"]
        if raw is None:
            entry["value"] = None
        elif maximum is None or maximum == 0.0:
            entry["value"] = 0.0
        else:
            value = raw / maximum
            entry["value"] = _clean_zero(value) if math.isfinite(value) else None


def _sobol_design(problem, options, run):
    dimension = len(problem.names)
    if dimension == 0:
        return (), (), ()

    from scipy.stats import qmc

    rng = np.random.default_rng(options.seed)
    sampler = qmc.Sobol(d=2 * dimension, scramble=True, rng=rng)
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="The balance properties of Sobol' points.*",
            category=UserWarning,
        )
        units = np.asarray(sampler.random(options.samples), dtype=float)

    effective_low, effective_high = [], []
    for index in range(dimension):
        low = max(
            problem.lower[index],
            problem.center[index] - problem.lower_extent[index],
        )
        high = min(
            problem.upper[index],
            problem.center[index] + problem.upper_extent[index],
        )
        effective_low.append(low)
        effective_high.append(high)

    matrix_a = []
    matrix_b = []
    for row in units:
        a_row, b_row = [], []
        for index in range(dimension):
            low = effective_low[index]
            high = effective_high[index]
            for target, unit in (
                (a_row, float(row[index])),
                (b_row, float(row[index + dimension])),
            ):
                raw = low * (1.0 - unit) + high * unit
                target.append(
                    _place(
                        raw,
                        problem.lower[index],
                        problem.upper[index],
                        problem.decimals[index],
                        options.sampling,
                    )
                )
        matrix_a.append(tuple(a_row))
        matrix_b.append(tuple(b_row))

    mixed = []
    for index in range(dimension):
        column = []
        for row_index in range(options.samples):
            row = list(matrix_a[row_index])
            row[index] = matrix_b[row_index][index]
            column.append(tuple(row))
        mixed.append(tuple(column))

    for row in matrix_a:
        run.evaluate_point(row)
    for row in matrix_b:
        run.evaluate_point(row)
    for column in mixed:
        for row in column:
            run.evaluate_point(row)
    return tuple(matrix_a), tuple(matrix_b), tuple(mixed)


def _sobol_evaluations(run, matrix_a, matrix_b, mixed):
    values_a = [run.cache[row] for row in matrix_a]
    values_b = [run.cache[row] for row in matrix_b]
    pages = tuple(
        tuple(run.cache[row] for row in column)
        for column in mixed
    )
    return values_a, values_b, pages


def _sobol_guard(
    problem,
    options,
    index,
    matrix_a,
    matrix_b,
    values_a,
    values_b,
    page,
):
    if problem.fixed[index]:
        return "fixed", 0
    if (
        problem.lower_extent[index] == 0.0
        and problem.upper_extent[index] == 0.0
    ):
        status = (
            "zero_center"
            if problem.center[index] == 0.0 and options.absolute is None
            else "degenerate"
        )
        return status, 0
    column_values = {
        row[index] for row in matrix_a
    } | {
        row[index] for row in matrix_b
    }
    if len(column_values) <= 1:
        return "degenerate", 0
    count = len(values_a)
    valid = sum(
        1
        for row_index in range(count)
        if (
            values_a[row_index] is not None
            and values_b[row_index] is not None
            and page[row_index] is not None
        )
    )
    if valid < count:
        return "incomplete_design", valid
    return None, valid


def _sobol_indices(problem, options, run, matrix_a, matrix_b, mixed):
    count = options.samples
    values_a, values_b, pages = _sobol_evaluations(
        run, matrix_a, matrix_b, mixed
    )
    indices = []

    for index, name in enumerate(problem.names):
        raw = None
        total = None
        page = pages[index]
        status, valid = _sobol_guard(
            problem,
            options,
            index,
            matrix_a,
            matrix_b,
            values_a,
            values_b,
            page,
        )
        if status is None:
            triples = [
                (values_a[row_index], values_b[row_index], page[row_index])
                for row_index in range(count)
            ]
            pooled = []
            for value_a, value_b, _ in triples:
                pooled.append(value_a)
                pooled.append(value_b)
            variance = _variance(pooled)
            if variance is None:
                status = "no_valid_samples"
            elif variance <= 0.0:
                status = "zero_variance"
            else:
                delta = [
                    value_ab - value_a
                    for value_a, _, value_ab in triples
                ]
                raw_b = [value_b for _, value_b, _ in triples]
                scale_b = max(abs(value) for value in raw_b)
                scale_delta = max(abs(value) for value in delta)
                root = math.sqrt(variance)
                if scale_b == 0.0 or scale_delta == 0.0:
                    first_order = 0.0
                else:
                    scaled = math.fsum(
                        (b_value / scale_b) * (delta_value / scale_delta)
                        for b_value, delta_value in zip(
                            raw_b, delta, strict=True
                        )
                    ) / valid
                    first_order = (
                        scaled
                        * (scale_b / root)
                        * (scale_delta / root)
                    )
                differences = [
                    value_a - value_ab
                    for value_a, _, value_ab in triples
                ]
                diff_rms = _rms(differences)
                if diff_rms is not None and math.isfinite(first_order):
                    ratio = diff_rms / root
                    total_effect = 0.5 * ratio * ratio
                    if math.isfinite(total_effect):
                        raw = _clean_zero(first_order)
                        total = _clean_zero(total_effect)
                        status = "ok"
                    else:
                        status = "no_valid_samples"
                else:
                    status = "no_valid_samples"

        indices.append(
            {
                "name": name,
                "value": None if raw is None else raw,
                "raw": None,
                "total": total,
                "valid": int(valid),
                "x": [],
                "y": [],
                "status": status,
            }
        )
    return indices


def _scipysobol_indices(problem, options, run, matrix_a, matrix_b, mixed):
    count = options.samples
    dimension = len(problem.names)
    if dimension == 0:
        return []
    values_a, values_b, pages = _sobol_evaluations(
        run, matrix_a, matrix_b, mixed
    )
    states = []
    for index, name in enumerate(problem.names):
        status, valid = _sobol_guard(
            problem,
            options,
            index,
            matrix_a,
            matrix_b,
            values_a,
            values_b,
            pages[index],
        )
        states.append({
            "name": name,
            "value": None,
            "total": None,
            "valid": int(valid),
            "status": status,
        })

    eligible = [
        index for index, state in enumerate(states)
        if state["status"] is None
    ]
    if eligible:
        from scipy.stats import sobol_indices

        f_a = np.asarray([values_a], dtype=float)
        f_b = np.asarray([values_b], dtype=float)
        f_ab = np.empty((dimension, 1, count), dtype=float)
        for index in range(dimension):
            page = pages[index]
            if all(value is not None for value in page):
                f_ab[index, 0, :] = page
            else:
                # Non-eligible pages are ignored below and may use any finite values.
                f_ab[index, 0, :] = f_a[0]

        # SciPy 1.18.1 squeezes a 1x1 result to a scalar before boolean
        # assignment. A duplicate output row preserves the same result and
        # avoids that shape bug without adding model evaluations.
        if dimension == 1:
            f_a_call = np.vstack((f_a, f_a))
            f_b_call = np.vstack((f_b, f_b))
            f_ab_call = np.concatenate((f_ab, f_ab), axis=1)
        else:
            f_a_call, f_b_call, f_ab_call = f_a, f_b, f_ab
        result = sobol_indices(
            func={"f_A": f_a_call, "f_B": f_b_call, "f_AB": f_ab_call},
            n=count,
        )
        first_order = np.ravel(np.asarray(result.first_order, dtype=float))
        total_order = np.ravel(np.asarray(result.total_order, dtype=float))
        pooled = [
            value
            for pair in zip(values_a, values_b, strict=True)
            for value in pair
        ]
        variance = _variance(pooled)

        for index in eligible:
            position = 0 if dimension == 1 else index
            if (
                position >= len(first_order)
                or position >= len(total_order)
                or variance is None
                or not (
                    math.isfinite(first_order[position])
                    and math.isfinite(total_order[position])
                )
            ):
                states[index]["status"] = "no_valid_samples"
                continue
            first = _clean_zero(float(first_order[position]))
            total = _clean_zero(float(total_order[position]))
            states[index]["value"] = first
            states[index]["total"] = total
            states[index]["status"] = (
                "zero_variance" if variance <= 0.0 else "ok"
            )

    return [
        {
            "name": state["name"],
            "value": state["value"],
            "raw": None,
            "total": state["total"],
            "valid": state["valid"],
            "x": [],
            "y": [],
            "status": state["status"],
        }
        for state in states
    ]


def _morris_domain(problem):
    """The same bounded physical box as the local sweep, minus constant inputs."""
    varying = {}
    for i, x in enumerate(problem.center):
        lo = max(problem.lower[i], x - problem.lower_extent[i])
        hi = min(problem.upper[i], x + problem.upper_extent[i])
        if lo < hi and not problem.fixed[i]:
            varying[i] = (lo, hi)
    return varying


def _salib_morris(problem, options, run, varying):
    """Use SALib for both the randomized trajectory design and elementary effects.

    Duplicate locations share the metered model call but retain their original
    positions in X and Y. Never splice an invalid trajectory into its neighbors.
    """
    from SALib.sample import morris as sampler
    from SALib.analyze import morris as estimator
    from importlib.metadata import version

    indices = []
    for i, name in enumerate(problem.names):
        inactive = "fixed" if problem.fixed[i] else (
            "zero_center" if problem.center[i] == 0 else "degenerate")
        indices.append(dict(name=name, value=None, raw=None, total=None, mu=None,
                            mu_star=None, sigma=None, mu_star_conf=None, valid=0,
                            x=[], y=[], status="incomplete_design" if i in varying else inactive))
    dim = len(varying)
    # SALib allocates matrices of size trajectories * (d + 1) * d.
    if options.samples * (dim+1) * len(problem.names) > 4_000_000:
        raise ValueError("Morris sampling matrix exceeds the analysis memory limit")
    info = dict(trajectories=options.samples, levels=options.levels, seed=options.seed,
                salib_version=version("SALib"), valid_trajectories=0,
                bounds={problem.names[i]: list(pair) for i,pair in varying.items()},
                confidence=0.95, resamples=100, scaled=False, design_points=0)
    if not dim:
        return indices, info
    spec = dict(num_vars=dim, names=list(info["bounds"]), bounds=list(info["bounds"].values()))
    X = sampler.sample(spec, N=options.samples, num_levels=options.levels, seed=options.seed)
    run.check_cancel()
    y = np.empty(len(X), dtype=float)
    # Preserve the sequence as references into the unique sample list (-1 is the center).
    order = []
    slots = {run.center_key: -1}
    for j, values in enumerate(X):
        point = list(problem.center)
        for i, value in zip(varying, values, strict=True):
            lo, hi = varying[i]
            point[i] = min(hi, max(lo, float(value)))
        key = tuple(point)
        result = run.evaluate_point(key)
        y[j] = np.nan if result is None else result
        order.append(slots.setdefault(key, len(slots)-1))
    valid = int(np.isfinite(y.reshape(options.samples, dim+1)).all(axis=1).sum())
    info.update(design_points=len(X), valid_trajectories=valid, sample_order=order)
    for i in varying:
        indices[i]["valid"] = valid
    if valid != options.samples:
        return indices, info
    run.check_cancel()
    values = estimator.analyze(spec, X, y, num_levels=options.levels, seed=options.seed,
                               num_resamples=100, conf_level=.95, scaled=False)
    run.check_cancel()
    for j, i in enumerate(varying):
        stats = {k: float(values[k][j]) for k in ("mu", "mu_star", "sigma", "mu_star_conf")}
        if not all(math.isfinite(v) for v in stats.values()):
            raise FloatingPointError("nonfinite elementary effects")
        indices[i].update(**stats, raw=stats["mu_star"], status="ok")
    _normalize_maximum(indices)
    return indices, info


def compute(parameters, bounds, evaluate, options, cancel=None):
    """Run one bounded sensitivity analysis and return a JSON-safe result."""
    parsed = _parse_options(options)
    if not callable(evaluate):
        raise TypeError("evaluate must be callable")
    if cancel is not None and not callable(cancel):
        raise TypeError("cancel must be callable or None")
    problem = _build_problem(parameters, bounds, parsed)

    dimension = len(problem.names)
    extra = {}
    if parsed.method == "salibmorris":
        varying = _morris_domain(problem)
        planned = 1 + (parsed.samples * (len(varying) + 1) if varying else 0)
    elif dimension == 0:
        planned = 1
    elif parsed.method in ("sobol", "scipysobol"):
        planned = 1 + parsed.samples * (dimension + 2)
    else:
        planned = 1 + parsed.samples * dimension
    if planned > MAX_EVALUATIONS:
        raise ValueError(
            f"planned evaluations exceed the limit of {MAX_EVALUATIONS}"
        )

    run = _Run(problem, parsed, evaluate, cancel)
    run.evaluate_center()
    run.check_cancel()

    if parsed.method == "salibmorris":
        indices, extra = _salib_morris(problem, parsed, run, varying)
    elif dimension == 0:
        indices = []
    elif parsed.method in ("sobol", "scipysobol"):
        matrix_a, matrix_b, mixed = _sobol_design(problem, parsed, run)
        if parsed.method == "sobol":
            indices = _sobol_indices(
                problem, parsed, run, matrix_a, matrix_b, mixed
            )
        else:
            indices = _scipysobol_indices(
                problem, parsed, run, matrix_a, matrix_b, mixed
            )
    else:
        axes = _local_axes(problem, parsed, run)
        indices = _local_indices(problem, parsed, run, axes)
        _normalize_maximum(indices)

    samples = [
        {
            "parameters": dict(zip(problem.names, key, strict=True)),
            "objective": run.cache[key],
        }
        for key in run.sample_keys
    ]
    zero_center = [
        problem.names[index]
        for index, center in enumerate(problem.center)
        if center == 0.0 and parsed.absolute is None
    ]
    degenerate = [
        entry["name"]
        for entry in indices
        if entry["status"] in ("zero_center", "degenerate")
    ]
    result = {
        "method": parsed.method,
        **extra,
        "count": run.count,
        "center": run.center_objective,
        "samples": samples,
        "indices": indices,
        "validity": {
            "center_valid": run.center_objective is not None,
            "fixed": [
                problem.names[index]
                for index, is_fixed in enumerate(problem.fixed)
                if is_fixed
            ],
            "zero_center_without_absolute": zero_center,
            "degenerate": degenerate,
        },
        "budget": {
            "planned": planned,
            "used": run.count,
            "limit": MAX_EVALUATIONS,
        },
    }
    log.debug(
        "parameter sensitivity complete method=%s evaluations=%d indices=%d",
        parsed.method,
        run.count,
        len(indices),
    )
    return result
