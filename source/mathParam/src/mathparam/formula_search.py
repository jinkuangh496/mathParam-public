"""Bounded symbolic structure search and numerical fitting for mathParam."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import cached_property
from itertools import combinations, islice, zip_longest
from math import comb as math_comb, isqrt
from operator import index
import re
from time import perf_counter

import numpy as np
from scipy.special import expit

from .logging_api import get_logger
from .method_ids import method_id
from .model import Diagnostic
from .formula_search_features import (
    ALGEBRA_OPERATORS, DEFAULT_OPERATORS, Term, discover_features, standardize,
)


log = get_logger(__name__)

DEFAULT_CANDIDATE_COUNT = 500
MAX_CANDIDATE_COUNT = 10_000
DEFAULT_MAX_COMPLEXITY = 80
_SCREEN_ROWS = 768
_MAX_TERM_COMPLEXITY = 11
_MAX_ADDITIVE_TERMS = 6
_LEGACY_SHAPE_CEILING = 480
_SHAPE_BUDGET_SCALE = 4
_FE_TIER_MULTIPLIERS = {"fast": 1, "balanced": 3, "deep": 8}
FORMULA_FE_TIERS = tuple(_FE_TIER_MULTIPLIERS)
_INVALID_SHAPE_COST = 1e10
_NEAR_EXACT_MSE = 1e-28
ALGORITHM = "mpde"
BUILTIN_ENGINE = "builtin"
PYSR_ENGINE = "pysr"
AI_FEYNMAN_ENGINE = "ai_feynman"
FORMULA_ENGINES = (BUILTIN_ENGINE, PYSR_ENGINE, AI_FEYNMAN_ENGINE)
_ADVANCED_OPTIMIZERS = {
    "jso": "JSO",
    "lshade": "LSHADE",
    "shade": "SHADE",
    "nl_shade_lbc": "NLSHADE_LBC",
    "l_srtde": "LSRTDE",
    "cma_es_ipop": "CMAES",
}
_MODE_OPTIMIZERS = {"fast": "jso", "robust": ALGORITHM}
FORMULA_OPTIMIZERS = (ALGORITHM, *_ADVANCED_OPTIMIZERS)
# fit_target, per-candidate FE ceiling, total FE ceiling; retained for mathParam's
# existing five-level difficulty selector and its compatibility API.
_PRESETS = (
    (12, 192, 4_096),
    (24, 320, 10_240),
    (40, 512, 24_576),
    (60, 768, 49_152),
    (80, 1_200, 96_000),
)
_DIFFICULTY_TIERS = ("fast", "balanced", "balanced", "deep", "deep")
DIFFICULTY_LABELS = ("快速", "标准", "均衡", "深入", "精细")


@dataclass(frozen=True)
class FormulaFitDiagnostics:
    fe_tier: str
    nonlinear_parameters: int
    fe_limit: int
    evaluations: int
    initial_rmse: float | None
    parameter_improved: bool
    at_shape_bound: bool
    assessment: str

    @property
    def budget_exhausted(self):
        return 0 < self.fe_limit <= self.evaluations


@dataclass(frozen=True)
class FormulaSearchDiagnostics:
    """Actual evaluations across all structures, including discarded fits."""

    max_evaluations: int
    screening_evaluations: int
    fitting_evaluations: int
    cancelled: bool

    @property
    def evaluations(self):
        return self.screening_evaluations + self.fitting_evaluations

    @property
    def budget_exhausted(self):
        return 0 < self.max_evaluations <= self.evaluations


@dataclass
class _EvaluationBudget:
    limit: int = 0
    screening_limit: int | None = None
    screening: int = 0
    fitting: int = 0

    @property
    def screening_exhausted(self):
        return self.screening_limit is not None and self.screening >= self.screening_limit

    @property
    def remaining(self):
        return None if self.limit == 0 else self.limit - self.screening - self.fitting


@dataclass(frozen=True)
class FormulaFit:
    formula: str
    parameters: dict[str, float]
    metrics: dict[str, float | None]
    complexity: int
    _predict: Callable[[], np.ndarray] = field(repr=False, compare=False)
    _expanded_formula: str | None = field(default=None, repr=False, compare=False)
    diagnostics: FormulaFitDiagnostics | None = field(default=None, compare=False)
    status: str = "completed"
    algorithm: str = ALGORITHM
    engine: str = BUILTIN_ENGINE
    _bounds: dict[str, tuple[float, float]] = field(default_factory=dict, repr=False, compare=False)

    @cached_property
    def value_formula(self):
        """The complete DSL equation with full-precision numeric values."""
        if self._expanded_formula is not None:
            return self._expanded_formula
        return re.sub(r"\bp[1-9]\d*\b",
                      lambda match: f"({self.parameters[match[0]]!r})", self.formula)

    @property
    def expanded_formula(self):
        return self.value_formula

    @property
    def fe(self):
        # Every completed built-in fit at least scores its affine coefficients,
        # even though diagnostics.evaluations tracks nonlinear solver probes.
        return 0 if self.diagnostics is None else max(1, self.diagnostics.evaluations)

    @property
    def fe_limit(self):
        return 0 if self.diagnostics is None else self.diagnostics.fe_limit

    @cached_property
    def predictions(self):
        """Calculated values in the original data order, generated when viewed."""
        with np.errstate(all="ignore"):
            values = self._predict()
        values.setflags(write=False)
        return values

    def to_dict(self):
        return dict(
            formula=self.formula,
            value_formula=self.value_formula,
            parameters=dict(self.parameters),
            metrics=dict(self.metrics),
            complexity=self.complexity,
            fe=self.fe,
            fe_limit=self.fe_limit,
            status=self.status,
            algorithm=self.algorithm,
            engine=self.engine,
        )


@dataclass(frozen=True)
class FormulaCandidate:
    formula: str
    complexity: int
    operators: tuple[str, ...]
    variables: tuple[str, ...]
    screen_rmse: float


@dataclass(frozen=True)
class FormulaPreview:
    candidates: tuple[FormulaCandidate, ...]
    screened_count: int
    cancelled: bool


@dataclass(frozen=True)
class _Shape:
    family: str
    term: Term
    offset: float
    scale: float
    lower: tuple[float, ...]
    upper: tuple[float, ...]
    seeds: tuple[tuple[float, ...], ...]

    @cached_property
    def complexity(self):
        return self.term.complexity + 1 + len(self.lower) + int(self.family == "periodic")

    def operator_ids(self, operators):
        if self.family == "periodic":
            return operators.intersection(("sin", "cos"))
        return {{"exponential": "exp", "power": "power", "logistic": "logistic",
                 "rational": "reciprocal"}[self.family]}

    def normalized(self, inputs):
        return self.term.evaluate(inputs) / self.scale - self.offset

    def columns(self, normalized, point):
        if self.family == "exponential":
            return (np.exp(point[0] * normalized),)
        if self.family == "power":
            return (np.power(normalized, point[0]),)
        if self.family == "periodic":
            angle = point[0] * normalized
            return np.sin(angle), np.cos(angle)
        if self.family == "logistic":
            return (expit(point[0] * (normalized - point[1])),)
        return (np.reciprocal(normalized - point[0]),)

    def render(self, names, parameter_names, operators):
        argument = self.term.render(names)
        if self.scale != 1.0:
            argument = f"({argument}/{self.scale!r})"
        if self.offset:
            operator = "-" if self.offset > 0 else "+"
            argument = f"({argument} {operator} {abs(self.offset)!r})"
        first = parameter_names[0]
        if self.family == "exponential":
            return (f"exp({first}*{argument})",)
        if self.family == "power":
            return (f"({argument})^{first}",)
        if self.family == "periodic":
            angle = f"{first}*{argument}"
            sine = f"sin({angle})" if "sin" in operators else f"cos({angle} - 1.5707963267948966)"
            cosine = f"cos({angle})" if "cos" in operators else f"sin({angle} + 1.5707963267948966)"
            return sine, cosine
        if self.family == "logistic":
            return (f"(1/(1 + exp(-{first}*({argument} - {parameter_names[1]}))))",)
        return (f"(1/({argument} - {first}))",)


@dataclass(frozen=True)
class _Candidate:
    terms: tuple[Term, ...]
    shape: _Shape | None = None
    start: tuple[float, ...] = ()
    error: float = np.inf

    @cached_property
    def complexity(self):
        return 1 + sum(2 + term.complexity for term in self.terms) + (
            0 if self.shape is None else 2 + self.shape.complexity
        )

    @property
    def parameter_count(self):
        return 1 + len(self.terms) + (
            0 if self.shape is None else 1 + len(self.start) + int(self.shape.family == "periodic")
        )

    def labels(self, names, operators):
        labels = [term.render(names) for term in self.terms]
        free_names = ()
        if self.shape is not None:
            linear_count = 2 + len(self.terms) + int(self.shape.family == "periodic")
            free_names = tuple(f"p{linear_count + index + 1}" for index in range(len(self.start)))
            labels.extend(self.shape.render(names, free_names, operators))
        return labels, free_names


def _sample_indexes(length, limit):
    if length <= limit:
        return slice(None)
    return np.linspace(0, length - 1, limit, dtype=np.intp)


def _shapes(terms, inputs, operators, stop):
    for term in terms:
        if stop():
            return
        values = term.evaluate(inputs)
        if not np.isfinite(values).all():
            continue
        magnitude = float(np.max(np.abs(values)))
        if not magnitude:
            continue
        scaled = values / magnitude
        lower, upper = float(np.min(scaled)), float(np.max(scaled))
        half_width = (upper - lower) / 2
        if half_width <= 8 * np.finfo(float).eps:
            continue
        scale = magnitude * half_width
        if not scale:
            continue
        offset = ((upper + lower) / 2) / half_width
        if "exp" in operators:
            rates = (-12., -8., -6., *np.arange(-4., 4.25, 0.25), 6., 8., 12.)
            yield _Shape("exponential", term, offset, scale, (-22.,), (22.,),
                         tuple((float(value),) for value in rates if value))
        if "power" in operators and lower >= 0:
            minimum = -6. if lower > 0 else 0.02
            seeds = tuple((value,) for value in (-4., -2., -1., -0.5, 0.35, 0.65, 1.3, 2.4, 4.)
                          if value > minimum)
            yield _Shape("power", term, 0., magnitude, (minimum,), (7.,), seeds)
        levels = len(np.unique(values)) if operators.intersection(("sin", "cos")) else 0
        if levels >= 5:
            max_frequency = min(38., levels * np.pi / 2.)
            seeds = tuple((float(frequency),) for frequency in np.linspace(0.3, max_frequency, 32))
            yield _Shape("periodic", term, offset, scale, (0.12,), (max_frequency,), seeds)
        if "logistic" in operators:
            seeds = tuple((slope, center) for slope in (1., 3., 7., 15.) for center in (-0.65, 0., 0.65))
            yield _Shape("logistic", term, offset, scale, (0.05, -2.5), (35., 2.5), seeds)
        if "reciprocal" in operators:
            poles = (1.05, 1.15, 1.4, 2., 3., 6.)
            yield _Shape("rational", term, offset, scale, (1.0001,), (12.,), tuple((p,) for p in poles))
            yield _Shape("rational", term, offset, scale, (-12.,), (-1.0001,), tuple((-p,) for p in poles))


def _least_squares(columns, target):
    if len(columns) + 1 > len(target):
        return None
    design = np.column_stack((np.ones(len(target)), *columns))
    coefficients, _, rank, _ = np.linalg.lstsq(design, target, rcond=1e-11)
    if rank < design.shape[1]:
        return None
    residual = target - design @ coefficients
    return coefficients, residual, float(np.mean(residual ** 2))


def _screen_shape(shape, inputs, columns, target, stop, evaluations):
    normalized = shape.normalized(inputs)
    best = None
    for point in shape.seeds:
        if stop():
            break
        evaluations.screening += 1
        transformed = [standardize(column) for column in shape.columns(normalized, point)]
        if any(column is None for column in transformed):
            continue
        fit = _least_squares([*columns, *(column[0] for column in transformed)], target)
        if fit is not None and (best is None or fit[2] < best[0]):
            best = (fit[2], point, fit[1])
    return best


def _screen_candidates(inputs, target, operators, budget, max_complexity, stop, evaluations):
    def stop_screening():
        return stop() or evaluations.screening_exhausted

    if stop_screening():
        return []
    feature_limit = min(1200, max(100, 12 * isqrt(budget)))
    variable_terms, shape_inputs, features = discover_features(
        inputs, target, operators, feature_limit, min(_MAX_TERM_COMPLEXITY, max_complexity - 1), stop,
    )
    candidates = {}
    attempted = set()
    order = {term: index for index, term in enumerate(features)}

    def finished():
        return stop_screening() or len(candidates) >= budget or len(attempted) >= 4 * budget

    def add_affine(terms):
        signature = tuple(sorted(terms, key=order.get))
        key = signature, None
        if key in attempted or finished():
            return None
        attempted.add(key)
        candidate = _Candidate(signature)
        if candidate.complexity > max_complexity or candidate.parameter_count > len(target):
            return None
        evaluations.screening += 1
        result = _least_squares([features[term] for term in signature], target)
        if result is None:
            return None
        candidate = _Candidate(signature, error=result[2])
        candidates[key] = candidate
        return candidate, result[1]

    add_affine(())
    if finished():
        return list(candidates.values())
    linear = tuple(term for term in variable_terms if term in features)
    if len(linear) > 1:
        add_affine(linear)
    quadratic = tuple(
        term for term in features
        if (term.operator == "integer_power" and term.argument == 2 and term.children[0].operator == "variable")
        or (term.operator == "*" and term.complexity == 3)
    )
    if quadratic:
        add_affine((*linear, *quadratic))
    for variable in linear:
        if finished():
            return list(candidates.values())
        powers = [variable]
        for degree in range(2, 7):
            power = Term("integer_power", (variable,), degree)
            if power in features:
                powers.append(power)
                add_affine(powers)

    singles = []
    feature_names = tuple(features)
    for term in feature_names[:max(12, min(feature_limit, budget // 3))]:
        if finished():
            return list(candidates.values())
        fit = add_affine((term,))
        if fit is not None:
            singles.append(fit)

    compact_terms = tuple(term for term in feature_names if term.complexity <= 4)
    compact_singles = [fit for fit in singles if fit[0].terms[0].complexity <= 4]
    for term in compact_terms[:min(32, max(8, budget // 12))]:
        if finished():
            return list(candidates.values())
        fit = add_affine((term,))
        if fit is not None:
            compact_singles.append(fit)

    def best_fits(fits, count):
        return sorted(fits, key=lambda fit: _screen_order(fit[0]))[:count]

    def residual_rank(residual, matrix, names, used, limit, *, project=False):
        coverage = np.abs(np.einsum("i,ij->j", residual, matrix))
        if project and used:
            basis = np.column_stack([features[term] for term in used])
            orthogonal, _ = np.linalg.qr(basis)
            projection = np.einsum("ik,ij->kj", orthogonal, matrix)
            variance = len(target) - np.einsum("kj,kj->j", projection, projection)
            coverage = np.divide(coverage, np.sqrt(np.maximum(variance, 0.)),
                                 out=np.zeros_like(coverage), where=variance > len(target) * 1e-10)
        ranked = np.argsort(-coverage, kind="stable")
        return islice((names[index] for index in ranked if names[index] not in used), limit)

    def expand(beam, matrix, names, breadth, *, project=False):
        expanded = []
        for candidate, residual in beam:
            if finished():
                break
            for term in residual_rank(residual, matrix, names, candidate.terms, breadth, project=project):
                fit = add_affine((*candidate.terms, term))
                if fit is not None:
                    expanded.append(fit)
        return expanded

    max_terms = min(_MAX_ADDITIVE_TERMS, len(target) - 1, (max_complexity - 1) // 3)
    if compact_singles:
        compact_matrix = np.column_stack([features[term] for term in compact_terms])
        beam = best_fits(compact_singles, 12)
        for _ in range(1, min(4, max_terms)):
            beam = best_fits(expand(beam, compact_matrix, compact_terms, 3, project=True), 12)
            if not beam:
                break

    shape_groups = {}
    for shape in _shapes(shape_inputs, inputs, operators, stop):
        shape_groups.setdefault((shape.family, shape.term), []).append(shape)

    def add_shape(shapes, terms):
        signature = tuple(sorted(terms, key=order.get))
        shape = shapes[0]
        key = signature, (shape.family, shape.term)
        if key in attempted or finished():
            return None
        candidate = _Candidate(signature, shape, shape.seeds[0])
        if candidate.complexity > max_complexity or candidate.parameter_count > len(target):
            return None
        attempted.add(key)
        columns = tuple(features[term] for term in signature)
        best = None
        for shape in shapes:
            if stop():
                return None
            if evaluations.screening_exhausted:
                break
            result = _screen_shape(shape, inputs, columns, target, stop_screening, evaluations)
            if result is not None and (best is None or result[0] < best[0].error):
                best = _Candidate(signature, shape, result[1], result[0]), result[2]
        if best is not None:
            candidates[key] = best[0]
        return best

    seeds = []
    for shapes in shape_groups.values():
        if finished():
            return list(candidates.values())
        fit = add_shape(shapes, ())
        if fit is not None:
            seeds.append(fit)

    feature_matrix = np.column_stack(tuple(features.values())) if features else np.empty((len(target), 0))

    def additions(residual, used, limit):
        return residual_rank(residual, feature_matrix, feature_names, used, limit)

    # Refine the strongest nonlinear seeds alongside independent linear terms.
    # Evaluate these early enough to survive the budget for small searches.
    for candidate, residual in best_fits(seeds, min(24, max(8, budget // 20))):
        if finished():
            return list(candidates.values())
        shape = candidate.shape
        shapes = shape_groups[(shape.family, shape.term)]
        for term in additions(residual, (shape.term,), 3):
            mixed = add_shape(shapes, (term,))
            if mixed is not None:
                for extra in additions(mixed[1], (shape.term, term), 1):
                    add_shape(shapes, (term, extra))

    width = min(24, max(8, isqrt(budget) // 2))
    beam = best_fits(singles, width)
    for _ in range(1, max_terms):
        beam = best_fits(expand(beam, feature_matrix, feature_names, 4), width)
        if not beam:
            break

    # Each successive layer introduces one more feature. Interleave model sizes
    # so that large budgets explore distinct structures of several complexities.
    for index, term in enumerate(feature_names):
        if finished():
            break
        add_affine((term,))
        groups = (combinations(feature_names[:index], count)
                  for count in range(1, min(max_terms, index + 1)))
        for combinations_by_size in zip_longest(*groups):
            if finished():
                return list(candidates.values())
            for base in combinations_by_size:
                if base is not None:
                    add_affine((*base, term))

    return list(candidates.values())


def _shortlist(candidates, count):
    ranked = sorted(candidates, key=_screen_order)
    diversity, simple_shapes = {}, {}
    for candidate in ranked:
        if candidate.shape is not None:
            diversity.setdefault((candidate.shape.family, bool(candidate.terms)), candidate)
            if not candidate.terms and candidate.shape.term.operator == "variable":
                simple_shapes.setdefault(candidate.shape.family, candidate)
        elif len(candidate.terms) <= 1:
            diversity.setdefault(len(candidate.terms), candidate)
    # Some nonlinear families have a poor grid seed but improve during fitting.
    leading = ranked[:max(1, count // 2)]
    alternatives = sorted(diversity.values(), key=_screen_order)
    return list(dict.fromkeys((*leading, *simple_shapes.values(), *alternatives, *ranked)))[:count]


def _screen_order(candidate):
    return max(candidate.error, _NEAR_EXACT_MSE), candidate.complexity


def _shape_fe_limit(candidate, tier, ceiling):
    if candidate.shape is None:
        return 0
    # Projected least squares handles the affine coefficients. Allocate extra
    # evaluations for coupled shape parameters, nested terms, and periodic minima.
    base = (160 + 80 * (len(candidate.start) - 1)
            + 16 * max(0, candidate.complexity - 6)
            + 120 * (candidate.shape.family == "periodic"))
    if ceiling is None:
        return _SHAPE_BUDGET_SCALE * base * _FE_TIER_MULTIPLIERS[tier]
    base = min(base, _LEGACY_SHAPE_CEILING)
    return min(ceiling, max(base, base * ceiling // _LEGACY_SHAPE_CEILING))


def _optimize(cost, bounds, start, optimizer, stop, seed, fe_limit, *, stop_at_exact):
    """Keep the best feasible shape across global search and local polishing."""
    from scipy.optimize import minimize, minimize_scalar

    started = perf_counter()
    lower, upper = np.asarray(bounds, dtype=float)
    best_point, best_error = tuple(start), _INVALID_SHAPE_COST
    evaluations = 0

    def evaluate(point):
        nonlocal best_point, best_error, evaluations
        if stop() or evaluations >= fe_limit:
            return _INVALID_SHAPE_COST
        evaluations += 1
        try:
            error = float(cost(point))
        except (FloatingPointError, OverflowError, ZeroDivisionError):
            return _INVALID_SHAPE_COST
        if not np.isfinite(error):
            return _INVALID_SHAPE_COST
        if error < best_error and np.all(lower <= point) and np.all(point <= upper):
            best_point, best_error = tuple(point), error
        return error

    def global_stop():
        return stop() or (stop_at_exact and best_error <= _NEAR_EXACT_MSE)

    start_error = evaluate(np.asarray(start, dtype=float))
    if not stop() and start_error > _NEAR_EXACT_MSE:
        # Reserve part of the same FE limit to polish the best basin found by
        # the selected optimizer. Count every local probe against the limit.
        remaining = fe_limit - evaluations - min(160, fe_limit // 4)
        if remaining > 0:
            if optimizer == ALGORITHM:
                from .solvers.adaptive_domain_core.adaptive_wid_domain_4m import minimize as adaptive_minimize
                adaptive_minimize(
                    evaluate, list(zip(lower, upper)), max_evaluations=remaining,
                    seed=seed, x0=np.asarray(start, dtype=float), cancel=global_stop,
                    target=_NEAR_EXACT_MSE if stop_at_exact else None,
                )
            else:
                from .solvers.advanced import minimize_named

                key = _ADVANCED_OPTIMIZERS[optimizer]
                minimize_named(key, evaluate, (lower, upper), max_fev=remaining, seed=seed,
                               population=None if key == "CMAES" else 16,
                               stop=global_stop, initial=np.asarray(start, dtype=float))

        if not stop() and evaluations < fe_limit and best_error > _NEAR_EXACT_MSE:
            # Search a small neighborhood so a local step cannot jump across
            # several periods or abandon the promising screened basin.
            radius = (upper - lower) / 32
            local_lower = np.maximum(lower, np.asarray(best_point) - radius)
            local_upper = np.minimum(upper, np.asarray(best_point) + radius)
            if len(start) == 1:
                center = best_point[0]
                minimize_scalar(lambda delta: evaluate(np.array([center + delta])),
                                bounds=(local_lower[0] - center, local_upper[0] - center), method="bounded",
                                options={"maxiter": fe_limit - evaluations, "xatol": 1e-12})
            else:
                minimize(evaluate, best_point, method="Powell",
                         bounds=list(zip(local_lower, local_upper)),
                         options={"maxfev": fe_limit - evaluations, "xtol": 1e-10, "ftol": 1e-12})
    log.debug("公式形状优化结束 optimizer=%s FE=%d start_mse=%.9g best_mse=%.9g cancelled=%s elapsed=%.3fs",
              optimizer, evaluations, start_error, best_error, stop(), perf_counter() - started)
    return best_point, evaluations


def _fit_candidate(candidate, inputs, raw_target, data_scale, names, operators, optimizer, stop, seed,
                   fe_tier, shape_max_evaluations, budget):
    def tagged(result):
        if result is None:
            return None
        return result[0], replace(result[1], algorithm=optimizer,
                                  engine=BUILTIN_ENGINE, status="completed")

    shape = candidate.shape
    initial = _finish_fit(candidate, inputs, raw_target, data_scale, names, operators,
                          candidate.start, stop, budget)
    fe_limit = _shape_fe_limit(candidate, fe_tier, shape_max_evaluations)
    remaining = budget.remaining
    if remaining is not None:
        # Keep one full-data evaluation available to score the best shape found.
        fe_limit = min(fe_limit, max(0, remaining - 1))
    if not fe_limit or stop():
        return tagged(_with_diagnostics(
            initial, initial, candidate.start, candidate, fe_tier, 0, 0, data_scale,
        ))

    training = _sample_indexes(len(raw_target), 4096)
    fit_inputs, fit_target = inputs[training], raw_target[training] / data_scale
    base = [standardize(term.evaluate(fit_inputs)) for term in candidate.terms]
    if any(item is None for item in base):
        return tagged(_with_diagnostics(
            initial, initial, candidate.start, candidate, fe_tier, fe_limit, 0, data_scale,
        ))
    fixed = [column[0] for column in base]
    normalized = shape.normalized(fit_inputs)

    def cost(trial):
        budget.fitting += 1
        columns = [standardize(values) for values in shape.columns(normalized, trial)]
        if any(column is None for column in columns):
            return _INVALID_SHAPE_COST
        fitted = _least_squares([*fixed, *(column[0] for column in columns)], fit_target)
        return _INVALID_SHAPE_COST if fitted is None else fitted[2]

    point, evaluations = _optimize(cost, (shape.lower, shape.upper), candidate.start, optimizer, stop, seed,
                                   fe_limit, stop_at_exact=shape_max_evaluations is None)
    if stop():
        return None
    fit = initial
    if point != candidate.start:
        refined = _finish_fit(candidate, inputs, raw_target, data_scale, names, operators, point, stop, budget)
        if refined is not None and (initial is None or refined[0] < initial[0]):
            fit = refined
        else:
            point = candidate.start
    return None if stop() else tagged(_with_diagnostics(
        fit, initial, point, candidate, fe_tier, fe_limit, evaluations, data_scale,
    ))


def _with_diagnostics(fit, initial, point, candidate, tier, fe_limit, evaluations, data_scale):
    if fit is None:
        return None
    squared, result = fit
    rmse = result.metrics["rmse"]
    initial_rmse = None if initial is None else initial[1].metrics["rmse"]
    improved = initial_rmse is not None and initial_rmse - rmse > data_scale * 1e-12
    at_bound = False
    if candidate.shape is not None:
        lower, upper = np.asarray((candidate.shape.lower, candidate.shape.upper))
        distance = np.minimum(np.asarray(point) - lower, upper - np.asarray(point))
        at_bound = bool(np.any(distance <= 1e-7 * (upper - lower)))
    if rmse <= data_scale * 1e-12:
        assessment = "near_exact"
    elif candidate.shape is None:
        assessment = "formula_or_data"
    elif at_bound:
        assessment = "shape_bound"
    elif improved:
        assessment = "parameter_improved"
    else:
        # A finite nonlinear search cannot determine whether the remaining
        # residual comes from the structure or an undiscovered parameter basin.
        assessment = "unresolved"
    return squared, replace(result, diagnostics=FormulaFitDiagnostics(
        tier, len(point), fe_limit, evaluations, initial_rmse, improved, at_bound, assessment,
    ))


def _finish_fit(candidate, inputs, raw_target, data_scale, names, operators, point, stop, budget):
    if stop() or budget.remaining == 0:
        return None
    budget.fitting += 1
    target = raw_target / data_scale
    shape = candidate.shape
    raw_features = [term.evaluate(inputs) for term in candidate.terms]
    if shape is not None:
        raw_features.extend(shape.columns(shape.normalized(inputs), point))

    standardized = [standardize(column) for column in raw_features]
    if any(item is None for item in standardized):
        return None
    prefit = _least_squares([column[0] for column in standardized], target)
    if prefit is None:
        return None
    fitted = prefit[0]
    if stop():
        return None
    labels, free_names = candidate.labels(names, operators)

    intercept = fitted[0]
    coefficients = []
    expressions = ["p1"]
    transforms = []
    for index, (label, (_, magnitude, center, spread)) in enumerate(zip(labels, standardized), 2):
        weight = fitted[index - 1] / spread
        raw_weight = (weight / magnitude) * data_scale
        raw_intercept = intercept - center * weight
        if spread < 1e-7 or not np.isfinite(raw_weight) or not np.isfinite(raw_intercept * data_scale):
            offset_operator = "-" if center >= 0 else "+"
            expressions.append(f"p{index}*(({label}/{magnitude!r} {offset_operator} {abs(center)!r})/{spread!r})")
            transforms.append((magnitude, center, spread))
            coefficient = fitted[index - 1] * data_scale
        else:
            intercept = raw_intercept
            expressions.append(f"p{index}*{label}")
            transforms.append(None)
            coefficient = raw_weight
        coefficients.append(float(coefficient))
    coefficients = [float(intercept * data_scale), *coefficients]
    if not all(np.isfinite(coefficients)):
        return None
    parameters = {f"p{index}": value for index, value in enumerate(coefficients, 1)}
    parameters.update(zip(free_names, map(float, point)))
    parameter_bounds = {}
    for name, value in zip(tuple(f"p{index}" for index in range(1, len(coefficients) + 1)),
                           coefficients, strict=True):
        limit = max(10.0 * abs(value), 10.0 * data_scale, 10.0)
        parameter_bounds[name] = (-limit, limit)
    if shape is not None:
        for name, lower, upper in zip(free_names, shape.lower, shape.upper, strict=True):
            parameter_bounds[name] = (float(lower), float(upper))

    def predict():
        columns = [term.evaluate(inputs) for term in candidate.terms]
        if shape is not None:
            columns.extend(shape.columns(shape.normalized(inputs), point))
        result = np.full(len(inputs), coefficients[0])
        for coefficient, values, transform in zip(coefficients[1:], columns, transforms):
            if transform is not None:
                magnitude, center, spread = transform
                values = (values / magnitude - center) / spread
            result += coefficient * values
        return result

    scored = _score_predictions(raw_target, data_scale, predict())
    if scored is None:
        return None
    squared, metrics = scored
    return squared, FormulaFit(
        "y = " + " + ".join(expressions), parameters, metrics, candidate.complexity, predict,
        _bounds=parameter_bounds,
    )


def _score_predictions(raw_target, data_scale, raw_calculated):
    target = raw_target / data_scale
    calculated = raw_calculated / data_scale
    if not np.isfinite(calculated).all():
        return None
    raw_error = raw_calculated - raw_target
    error = raw_error / data_scale if np.isfinite(raw_error).all() else calculated - target
    squared = float(error @ error)
    target_delta, calculated_delta = target - np.mean(target), calculated - np.mean(calculated)
    variation = float(target_delta @ target_delta) if target.min() < target.max() else 0.
    predicted_variation = float(calculated_delta @ calculated_delta) if calculated.min() < calculated.max() else 0.
    r = None
    if variation > 0. and predicted_variation > 0.:
        r = float(np.clip(((target_delta @ calculated_delta) / np.sqrt(variation)) / np.sqrt(predicted_variation), -1., 1.))
    metrics = {
        "sse": float(np.float64(squared) * data_scale * data_scale),
        "rmse": float(np.sqrt(squared / len(target)) * data_scale),
        "mae": float(np.mean(np.abs(error)) * data_scale),
        "max_abs": float(np.max(np.abs(error)) * data_scale),
        "r2": 1. - squared / variation if variation > 0. else None,
        "r": r,
    }
    return squared, metrics


def _search_data(data, input_names=None):
    table = np.array(data, dtype=float, copy=True)
    if table.ndim != 2 or table.shape[0] < 2 or table.shape[1] < 2 or not np.isfinite(table).all():
        raise ValueError("公式搜索需要至少两行、两列有限数值")
    inputs, target = table[:, :-1], table[:, -1]
    scale = float(np.max(np.abs(target))) or 1.
    names = (("x",) if inputs.shape[1] == 1 else tuple(f"x{i}" for i in range(1, table.shape[1]))) \
        if input_names is None else tuple(str(name) for name in input_names)
    if (len(names) != inputs.shape[1] or len(set(names)) != len(names) or "y" in names
            or any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) for name in names)):
        raise ValueError("公式搜索自变量名称无效或彼此重复")
    return inputs, target, scale, names


def _selected_operators(operators):
    if operators is None:
        return frozenset(DEFAULT_OPERATORS)
    selected = frozenset((operators,)) if isinstance(operators, str) else frozenset(operators)
    if selected.difference(DEFAULT_OPERATORS):
        raise ValueError("未识别的数学函数：" + ", ".join(sorted(selected.difference(DEFAULT_OPERATORS))))
    # The existing UI passes an empty tuple for its algebra-only preset.
    return selected or frozenset(ALGEBRA_OPERATORS)


def _positive_count(value):
    count = int(value)
    if count < 1:
        raise ValueError("候选公式数必须为正整数")
    return count


def _generate(inputs, target, scale, operators, budget, max_complexity, stop, evaluations):
    budget = min(_positive_count(budget), MAX_CANDIDATE_COUNT)
    indexes = _sample_indexes(len(target), _SCREEN_ROWS)
    with np.errstate(all="ignore"):
        return _screen_candidates(
            inputs[indexes], target[indexes] / scale, operators, budget, _positive_count(max_complexity),
            stop, evaluations,
        )


def preview_formula_candidates(
    data, *, candidate_count=DEFAULT_CANDIDATE_COUNT, limit=40, operators=None,
    max_complexity=DEFAULT_MAX_COMPLEXITY, cancel_event=None,
):
    """Screen templates against sampled data without invoking any nonlinear optimizer.

    `candidate_count` is the screening budget, and `limit=None` returns all
    successfully screened templates. The approximate RMSE is in response units.
    Operator IDs describe the symbolic terms, apart from the affine intercept and
    coefficients common to all models and the normalization of shape arguments.
    """
    started = perf_counter()
    stop = cancel_event.is_set if cancel_event is not None else lambda: False
    log.info("公式候选预览开始 candidate_count=%s limit=%s", candidate_count, limit)
    try:
        inputs, target, scale, names = _search_data(data)
        selected = _selected_operators(operators)
        limit = None if limit is None else _positive_count(limit)
        screened = _generate(inputs, target, scale, selected, candidate_count, max_complexity,
                             stop, _EvaluationBudget())
        rows = []
        for candidate in sorted(screened, key=_screen_order)[:limit]:
            terms = candidate.terms
            used_operators = set()
            if candidate.shape is not None:
                terms += (candidate.shape.term,)
                used_operators.update(candidate.shape.operator_ids(selected))
            used_operators.update(*(term.operators for term in terms))
            variables = frozenset().union(*(term.variables for term in terms))
            labels, _ = candidate.labels(names, selected)
            formula = "y = p1" + "".join(f" + p{index}*{label}" for index, label in enumerate(labels, 2))
            rows.append(FormulaCandidate(
                formula, candidate.complexity, tuple(sorted(used_operators)),
                tuple(names[index] for index in sorted(variables)), float(np.sqrt(candidate.error) * scale),
            ))
        cancelled = stop()
        log.info("公式候选预览结束 screened=%d returned=%d cancelled=%s elapsed=%.3fs",
                 len(screened), len(rows), cancelled, perf_counter() - started)
        return FormulaPreview(tuple(rows), len(screened), cancelled)
    except Exception:
        log.exception("公式候选预览失败 elapsed=%.3fs", perf_counter() - started)
        raise


def search_formulas(
    data, *, input_names=None, max_results=24, candidate_budget=None,
    operators=None, difficulty=2, seed=17, cancel_event=None, progress=None,
    mode=None, max_candidates=None, candidate_count=None,
    max_complexity=DEFAULT_MAX_COMPLEXITY, optimizer=None, fe_tier=None,
    shape_max_evaluations=None, on_candidate=None, max_evaluations=None,
    on_diagnostics=None,
):
    """Fit symbolic formulas with the final data column as the response.

    The public return value remains mathParam's result mapping with
    ``status``, ``results``, ``screened``, ``fe``, ``fe_limit``, ``elapsed``,
    ``algorithm`` and ``cancelled``. ``candidate_budget`` (also accepted as
    ``candidate_count``) controls screening and ``difficulty`` selects one of
    five FE tiers. ``optimizer`` selects any registered formula optimizer;
    the default is mathParam's ``mpde`` profile. ``mode="fast"`` remains an explicit shortcut to jSO.

    ``max_candidates`` caps complete fits, ``max_results`` caps returned fits
    and ``None`` keeps all completed fits. ``max_evaluations=0`` removes the
    overall FE ceiling; omission uses the legacy difficulty preset. Real-time
    callers receive each completed fit through ``on_candidate(fit)``.
    """
    started = perf_counter()
    stop = cancel_event.is_set if cancel_event is not None else lambda: False
    level = min(len(_PRESETS) - 1, max(0, int(difficulty)))
    fit_target, preset_per_candidate, preset_total = _PRESETS[level]
    log.info(
        "公式拟合搜索开始 optimizer=%s candidate_budget=%s max_candidates=%s difficulty=%d "
        "fe_tier=%s max_evaluations=%s",
        optimizer, candidate_budget if candidate_budget is not None else candidate_count,
        max_candidates, level, fe_tier, max_evaluations,
    )
    try:
        inputs, raw_target, data_scale, names = _search_data(data, input_names)
        if mode is not None and mode not in ("fast", "robust", "adaptive"):
            raise ValueError("公式搜索模式应为 fast、robust 或 adaptive")
        if optimizer is None:
            optimizer = _MODE_OPTIMIZERS.get(mode, ALGORITHM)
        optimizer = method_id(optimizer)
        if optimizer not in FORMULA_OPTIMIZERS:
            raise ValueError("不支持的公式参数优化算法：" + str(optimizer))
        selected_tier = _DIFFICULTY_TIERS[level] if fe_tier is None else fe_tier
        if selected_tier not in FORMULA_FE_TIERS:
            raise ValueError("fe_tier", selected_tier)
        seed = index(seed)
        if max_results is None:
            retained = None
        else:
            retained = _positive_count(max_results)
        screening_arg = candidate_count if candidate_count is not None else candidate_budget
        structure_count = (DEFAULT_CANDIDATE_COUNT if screening_arg is None
                           else min(MAX_CANDIDATE_COUNT, _positive_count(screening_arg)))
        if max_candidates is None:
            count = fit_target if retained is None else min(fit_target, retained)
        else:
            count = _positive_count(max_candidates)
        if max_evaluations is None:
            effective_total = preset_total
            effective_tier = selected_tier if fe_tier is not None else _DIFFICULTY_TIERS[level]
            if shape_max_evaluations is None:
                effective_shape_limit = preset_per_candidate
            else:
                effective_shape_limit = shape_max_evaluations
        else:
            effective_total = index(max_evaluations)
            if effective_total < 0:
                raise ValueError("max_evaluations", effective_total)
            effective_tier = selected_tier
            effective_shape_limit = shape_max_evaluations
        if effective_shape_limit is not None:
            effective_shape_limit = index(effective_shape_limit)
            if effective_shape_limit < 1:
                raise ValueError("shape_max_evaluations", effective_shape_limit)
        selected = _selected_operators(operators)
        screening_limit = None
        if effective_total:
            # Keep a useful share of the hard ceiling for complete fits.
            reserve = min(max(effective_shape_limit or 64, 2 * count), max(1, effective_total // 3))
            screening_limit = effective_total - reserve
        budget = _EvaluationBudget(effective_total, screening_limit)
        if progress is not None:
            progress(0, count)
        screened = _generate(
            inputs, raw_target, data_scale, selected, structure_count, max_complexity, stop, budget,
        )
        if stop():
            candidates = []
        elif effective_total and screening_limit == 0:
            # A one-FE cap answers with the constant model, as documented.
            candidates = [_Candidate(())]
        else:
            candidates = _shortlist(screened, count)
        log.info(
            "公式结构筛选完成 rows=%d predictors=%d screened=%d shortlist=%d FE=%d FE_limit=%s elapsed=%.3fs",
            len(raw_target), inputs.shape[1], len(screened), len(candidates), budget.screening,
            screening_limit, perf_counter() - started,
        )
        if progress is not None and len(candidates) != count:
            progress(0, len(candidates))
        fits = []
        with np.errstate(all="ignore"):
            for done, candidate in enumerate(candidates, 1):
                if stop() or budget.remaining == 0:
                    break
                fit = _fit_candidate(
                    candidate, inputs, raw_target, data_scale, names, selected,
                    optimizer, stop, seed + done, effective_tier, effective_shape_limit, budget,
                )
                if stop():
                    break
                if fit is not None:
                    fits.append(fit)
                    if on_candidate is not None:
                        on_candidate(fit[1])
                if progress is not None:
                    progress(done, len(candidates))
        fits.sort(key=lambda entry: (max(entry[0] / len(raw_target), _NEAR_EXACT_MSE), entry[1].complexity))
        assessments = [fit.diagnostics for _, fit in fits if fit.diagnostics is not None]
        diagnostics = FormulaSearchDiagnostics(effective_total, budget.screening, budget.fitting, stop())
        returned = fits if retained is None else fits[:retained]
        elapsed = perf_counter() - started
        log.info(
            "公式拟合搜索结束 optimizer=%s fitted=%d results=%d FE=%d screening_FE=%d fitting_FE=%d "
            "budget_exhausted=%s capped=%d improved=%d cancelled=%s elapsed=%.3fs",
            optimizer, len(fits), len(returned),
            diagnostics.evaluations, diagnostics.screening_evaluations, diagnostics.fitting_evaluations,
            diagnostics.budget_exhausted,
            sum(item.budget_exhausted for item in assessments),
            sum(item.parameter_improved for item in assessments), diagnostics.cancelled, elapsed,
        )
        if on_diagnostics is not None:
            on_diagnostics(diagnostics)
        return {
            "status": "cancelled" if diagnostics.cancelled else "completed",
            "results": [fit for _, fit in returned],
            "screened": len(screened),
            "fe": diagnostics.evaluations,
            "fe_limit": effective_total,
            "elapsed": elapsed,
            "algorithm": optimizer,
            "engine": BUILTIN_ENGINE,
            "cancelled": diagnostics.cancelled,
            "diagnostics": diagnostics,
        }
    except Exception:
        log.exception("公式拟合搜索失败 elapsed=%.3fs", perf_counter() - started)
        raise


def _format_expr_number(value):
    value = float(value)
    if not np.isfinite(value):
        raise ValueError("non-finite number in refinement script")
    return "0" if value == 0 else repr(value)


def build_formula_refinement_script(fit, data, title=None, *, input_names=None):
    """Build a native mathParam fit block with the selected formula's initials."""
    started = perf_counter()
    log.info("公式精修脚本生成开始 formula=%s parameters=%d", fit.formula, len(fit.parameters))
    try:
        inputs, target, _, names = _search_data(data, input_names)
        label = "公式参数精调" if title is None else " ".join(str(title).splitlines()).strip()
        label = label.translate(str.maketrans({'"': "”", "'": "’"}))
        if not label:
            label = "公式参数精调"
        rhs = fit.formula.partition("=")[2].strip()
        if not rhs:
            raise ValueError("invalid formula equation")
        lines = [f'question "{label}"']
        bounds = getattr(fit, "_bounds", {}) or {}
        parameters = list(fit.parameters.items())
        if not parameters:
            lines.append("real p1 in [0, 0] start 0")
            rhs = f"p1 + ({rhs})"
        else:
            for name, raw_value in parameters:
                if not re.fullmatch(r"p[1-9]\d*", name) or not np.isfinite(raw_value):
                    raise ValueError("invalid formula parameter", name)
                value = float(raw_value)
                lower, upper = bounds.get(name, (None, None))
                if lower is None or upper is None or not np.isfinite(lower) or not np.isfinite(upper):
                    span = max(10.0 * abs(value), 10.0)
                    lower, upper = value - span, value + span
                lower, upper = float(lower), float(upper)
                if lower > upper:
                    lower, upper = upper, lower
                if not lower <= value <= upper:
                    lower = min(lower, value)
                    upper = max(upper, value)
                lines.append(
                    f"real {name} in [{_format_expr_number(lower)}, {_format_expr_number(upper)}] "
                    f"start {_format_expr_number(value)}"
                )
        lines.append("table (" + ", ".join((*names, "y")) + ") [")
        lines.extend(
            " ".join(_format_expr_number(value) for value in (*row, observed))
            for row, observed in zip(inputs, target, strict=True)
        )
        lines.append("]")
        lines.append("fit y = " + rhs)
        lines.append("using " + ALGORITHM)
        log.info(
            "公式精修脚本生成结束 rows=%d parameters=%d elapsed=%.3fs",
            len(target), len(parameters), perf_counter() - started,
        )
        return "\n".join(lines) + "\n"
    except Exception:
        log.exception("公式精修脚本生成失败 elapsed=%.3fs", perf_counter() - started)
        raise


def _compile_external_equation(expanded, names, inputs):
    """Compile a rendered external expression through mathParam's own parser."""
    from .evaluation import _compile
    from .language import parse

    columns = ", ".join((*names, "y"))
    zero_row = " ".join("0" for _ in (*names, "y"))
    source = (
        f"table ({columns}) [\n{zero_row}\n{zero_row}\n]\n"
        f"fit y = {expanded}"
    )
    model = parse(source, phase="P10")
    if len(model.fits) != 1:
        raise ValueError("external equation did not bind to one response")
    program, variables = _compile(model.fits[0].expr)
    if variables.difference(names):
        raise ValueError("external equation used an unknown symbol")
    scope = dict(zip(names, inputs.T))
    return lambda: program(scope)


def formula_fits_from_pysr(
    data, equations, *, variable_names=None, max_results=None, cancel_event=None,
    engine=PYSR_ENGINE, input_names=None,
):
    """Score PySR or AI Feynman equations with mathParam's DSL evaluator.

    Each mapping supplies ``complexity`` and ``sympy_format`` or ``equation``.
    ``PySRCandidate`` objects are accepted directly. Source variables default
    to the engines' zero-based ``x0``, ``x1``... names and are rendered as
    mathParam variables (``x`` or ``x1``, ``x2``...). The concrete metrics are
    recomputed on every original row, while the symbolic equation retains pN
    names for editing and a later native fit.
    """
    from .formula_search_pysr import pysr_parameterized_expression

    started = perf_counter()
    stop = cancel_event.is_set if cancel_event is not None else lambda: False
    log.info("外部公式结果转换开始 engine=%s max_results=%s", engine, max_results)
    try:
        inputs, target, scale, names = _search_data(data, input_names)
        retained = None if max_results is None else _positive_count(max_results)
        source_names = (
            tuple(f"x{index}" for index in range(len(names)))
            if variable_names is None else tuple(str(value) for value in variable_names)
        )
        if len(source_names) != len(names) or len(set(source_names)) != len(names):
            raise ValueError("PySR variable_names must identify each input column once")
        variables = dict(zip(source_names, names))
        records = equations.to_dict("records") if hasattr(equations, "to_dict") else equations
        if isinstance(records, dict):
            records = [records]
        results = {}
        seen = skipped = duplicates = 0
        for record in records:
            if stop():
                break
            seen += 1
            try:
                if hasattr(record, "expression"):
                    record = {"equation": record.expression, "complexity": record.complexity}
                complexity = int(record["complexity"])
                if complexity < 1:
                    raise ValueError("invalid external formula complexity")
                symbolic, expanded, parameters = pysr_parameterized_expression(record, variables)
                if expanded in results:
                    duplicates += 1
                    squared, previous = results[expanded]
                    if complexity < previous.complexity:
                        results[expanded] = squared, replace(
                            previous, complexity=complexity, engine=engine,
                        )
                    continue
                compiled = _compile_external_equation(expanded, names, inputs)

                def predict(compiled=compiled):
                    with np.errstate(all="ignore"):
                        values = compiled()
                    if np.iscomplexobj(values):
                        raise ValueError("complex formula predictions")
                    return np.broadcast_to(np.asarray(values, dtype=float), target.shape).copy()

                with np.errstate(all="ignore"):
                    scored = _score_predictions(target, scale, predict())
                if scored is None:
                    skipped += 1
                    continue
            except (
                ArithmeticError, SyntaxError, AttributeError, KeyError, TypeError, ValueError,
                RecursionError, Diagnostic,
            ):
                skipped += 1
                log.debug("外部公式结果行跳过", exc_info=True)
                continue
            squared, metrics = scored
            parameter_bounds = {}
            for name, value in parameters.items():
                if not np.isfinite(value):
                    continue
                limit = max(10.0 * abs(float(value)), 10.0)
                parameter_bounds[name] = (-limit, limit)
            results[expanded] = squared, FormulaFit(
                "y = " + symbolic, parameters, metrics, complexity, predict,
                _expanded_formula="y = " + expanded,
                status="completed", algorithm=engine, engine=engine,
                _bounds=parameter_bounds,
            )
        ranked = sorted(
            results.values(),
            key=lambda pair: (max(pair[0] / len(target), _NEAR_EXACT_MSE), pair[1].complexity),
        )
        selected = ranked if retained is None else ranked[:retained]
        fits = [fit for _, fit in selected]
        log.info(
            "外部公式结果转换结束 engine=%s seen=%d unique=%d results=%d duplicates=%d skipped=%d "
            "cancelled=%s elapsed=%.3fs",
            engine, seen, len(ranked), len(fits), duplicates, skipped, stop(),
            perf_counter() - started,
        )
        return fits
    except Exception:
        log.exception("外部公式结果转换失败 engine=%s elapsed=%.3fs", engine, perf_counter() - started)
        raise


def _feynman_polynomial_degree(requested, predictors, rows):
    degree = min(int(requested), 3)
    term_limit = min(int(rows), 512)
    while degree < int(requested):
        try:
            terms = math_comb(predictors + degree + 1, degree + 1)
        except ValueError:
            break
        if terms > term_limit:
            break
        degree += 1
    return degree


def _pysr_operator_ids(operators):
    from .pysr_formula_backend import PYSR_OPERATORS

    if operators is None:
        return tuple(PYSR_OPERATORS)
    mapping = {"log": "ln", "+": "+", "-": "-", "*": "*", "/": "/"}
    chosen = []
    for operator in operators:
        name = mapping.get(operator, operator)
        if name not in chosen:
            chosen.append(name)
    unsupported = set(chosen).difference(PYSR_OPERATORS)
    if unsupported:
        raise ValueError("PySR 不支持所选函数：" + ", ".join(sorted(unsupported)))
    return tuple(chosen)


def search_formulas_with_engine(
    data, *, engine=BUILTIN_ENGINE, input_names=None, optimizer=None, budget=None,
    operators=None, difficulty=2, seed=17, max_results=24, cancel_event=None,
    progress=None, on_candidate=None, on_phase=None, on_diagnostics=None,
    max_evaluations=None, max_candidates=None, candidate_budget=None,
    timeout_seconds=None, bf_try_time=60, polyfit_deg=3, nn_epochs=500,
):
    """Run builtin, PySR or AI Feynman discovery and return one result mapping."""
    if engine not in FORMULA_ENGINES:
        raise ValueError("未知公式引擎：" + str(engine))
    if engine == BUILTIN_ENGINE:
        selected = candidate_budget if candidate_budget is not None else budget
        return search_formulas(
            data, input_names=input_names, optimizer=optimizer,
            candidate_budget=selected, operators=operators, difficulty=difficulty,
            seed=seed, max_results=max_results, cancel_event=cancel_event, progress=progress,
            max_candidates=max_candidates, max_evaluations=max_evaluations,
            on_candidate=on_candidate, on_diagnostics=on_diagnostics,
        )

    started = perf_counter()
    stop = cancel_event.is_set if cancel_event is not None else lambda: False
    inputs, target, _, names = _search_data(data, input_names)
    table = np.column_stack((inputs, target))
    source_names = tuple(f"x{index}" for index in range(inputs.shape[1]))
    collected = {}
    candidate_count = 0

    def score(records):
        nonlocal candidate_count
        candidate_count += len(records)
        fits = formula_fits_from_pysr(
            table, records, variable_names=source_names, max_results=None,
            cancel_event=cancel_event, engine=engine,
        )
        fresh = []
        for fit in fits:
            key = (fit.formula, tuple(fit.parameters.items()))
            if key not in collected:
                collected[key] = fit
                fresh.append(fit)
                if on_candidate is not None:
                    on_candidate(fit)
        return fresh

    phase = on_phase or (lambda _value: None)
    budget_unit = "iterations" if engine == PYSR_ENGINE else "seconds"
    cancelled = False
    log.info("外部公式搜索开始 engine=%s budget=%s predictors=%d rows=%d", engine, budget, inputs.shape[1], len(target))
    try:
        if engine == PYSR_ENGINE:
            from .pysr_formula_backend import PySRBackendError, PySRSettings, search_pysr

            iterations = int(budget if budget is not None else 320)
            chosen = _pysr_operator_ids(operators)
            timeout = float(timeout_seconds) if timeout_seconds is not None else min(2400.0, max(120.0, iterations * 0.6))
            candidates = search_pysr(
                inputs, target,
                settings=PySRSettings(operators=chosen, niterations=iterations, timeout_seconds=timeout),
                should_stop=stop, on_progress=phase, on_candidates=score,
            )
            score(candidates)
            budget_unit = "iterations"
        else:
            from .ai_feynman_formula_backend import AIFeynmanBackendError, search_ai_feynman

            seconds = int(budget if budget is not None else 900)
            degree = _feynman_polynomial_degree(polyfit_deg, inputs.shape[1], len(target))
            if degree != int(polyfit_deg):
                log.info(
                    "AI Feynman 根据样本行数和多项式项数调低最高阶数 requested=%d effective=%d",
                    int(polyfit_deg), degree,
                )
            candidates = search_ai_feynman(
                inputs, target, time_limit=seconds, bf_try_time=bf_try_time,
                polyfit_deg=degree, nn_epochs=nn_epochs, should_stop=stop,
                on_progress=phase, on_candidates=score,
            )
            score(candidates)
            budget_unit = "seconds"
    except Exception as exc:
        if getattr(exc, "code", None) != "cancelled":
            log.exception("外部公式搜索失败 engine=%s elapsed=%.3fs", engine, perf_counter() - started)
            raise
        cancelled = True
        log.info("外部公式搜索取消 engine=%s elapsed=%.3fs", engine, perf_counter() - started)
    elapsed = perf_counter() - started
    fits = sorted(
        collected.values(),
        key=lambda fit: (
            fit.metrics.get("rmse") if fit.metrics.get("rmse") is not None else np.inf,
            fit.complexity,
        ),
    )
    retained = fits if max_results is None else fits[:max_results]
    cancelled = cancelled or bool(stop())
    result = {
        "status": "cancelled" if cancelled else "completed",
        "results": retained,
        "screened": candidate_count,
        "fe": 0,
        "fe_limit": 0,
        "elapsed": elapsed,
        "algorithm": engine,
        "engine": engine,
        "cancelled": cancelled,
        "budget_unit": budget_unit,
        "diagnostics": None,
    }
    log.info(
        "外部公式搜索结束 engine=%s candidates=%d results=%d cancelled=%s elapsed=%.3fs",
        engine, candidate_count, len(retained), cancelled, elapsed,
    )
    return result
