"""Frozen numeric plans, a joint FE ledger and immutable point selection."""
from dataclasses import asdict, dataclass, replace
from math import fsum, isfinite, sqrt
from time import perf_counter

import numpy
import scipy

from . import ADAPTIVE_FE, DEFAULT_FE, DEFAULT_SEED, MAX_EXACT_INTEGER, solvers
from .calculus import AnalysisWork
from .dynamics import RhsBudget
from .evaluation import Evaluator
from .fit_metrics import raw_weighted_sse, report as fit_report
from .logging_api import get_logger
from .model import Diagnostic, Evaluation, InvalidTrial, Model, RunStopped, fingerprint
from .strategy import resolve, run_chain
from .solvers.extrema import GLOBAL, LOCAL
from .solvers.advanced import ADVANCED
from .solvers.planning import MPDE, MIXED_DE, OSCILLATORY

log = get_logger(__name__)
_DEFAULT_LIMIT = object()
_OTHER_AUTO_CEILING = 100_000


def _invalid_trial(issue):
    """Classify only point-dependent numerical failures of a metered call."""
    if not isinstance(issue, Diagnostic):
        return None
    if getattr(issue, "recoverable_prediction", False):
        return InvalidTrial("E056", issue.span, issue.detail, related=issue.related)
    if (issue.code == "E051" and issue.detail != "rhs_accounting") or (issue.code == "E056" and (
            issue.detail in ("", "ode_value", "ode_state", "quadrature", "root_interval",
                             "root_nonfinite", "root_bracket", "root_residual") or issue.detail.startswith((
                "prediction_output_nonfinite", "prediction_interpolation_nonfinite",
                "prediction_axis_nonfinite", "prediction_observation_below_grid",
                "prediction_observation_above_grid", "prediction_exact_miss")))):
        return InvalidTrial(issue.code, issue.span, issue.detail, related=issue.related)
    return None


def positive_limit(value):
    if type(value) is not int or not 0 < value <= MAX_EXACT_INTEGER:
        raise Diagnostic("E052", detail="max_fe")
    return value


class Budget:
    """Each run gets one ledger, shared by all its blocks and numeric callbacks."""

    def __init__(self, limit, cancel=None, *, max_rhs=200_000, max_analysis=20_000):
        self.limit = positive_limit(limit)
        self.used = 0
        self.cancel = cancel
        self.analysis = AnalysisWork(limit=max_analysis, cancel=cancel, rhs=RhsBudget(max_rhs, cancel))

    @property
    def remaining(self):
        return self.limit - self.used

    def check(self):
        if self.cancel is not None and self.cancel.is_set():
            raise RunStopped("cancelled")
        if not self.remaining:
            raise RunStopped("limit")

    def take(self):
        self.check()
        self.used += 1

    def take_batch(self, count):
        self.check()
        if not 0 < count <= self.remaining:
            raise RunStopped("limit")
        self.used += count


@dataclass(frozen=True)
class Prepared:
    model: Model
    evaluator: Evaluator
    method: solvers.Method
    plan: dict
    plan_id: str

    def preview(self):
        m = self.model
        parameters = [dict(name=p.name, kind=p.kind, lower=p.lower, upper=p.upper,
                           start=p.start, search=p.search, choices=p.choices, inferred=p.inferred,
                           decimals=p.decimals, fixed=p.fixed)
                      for p in m.expanded_parameters]
        plot = None
        details = {}
        if m.fits:
            # The preview contains observations only. Results refer to already counted points.
            table = m.data_blocks[0]
            excluded = {f.column for f in table.fits} | {f.weight for f in table.fits}
            column = next((i for i, name in enumerate(table.columns) if name not in excluded), None)
            if m.dynamics is not None:
                column = table.columns.index(m.dynamics.time)
            indices = [(idx, row) for idx, (row, response) in enumerate(self.evaluator.observations)
                       if response == 0]
            stride = max(1, (len(indices) + 1999) // 2000)
            sample = indices[::stride]
            if sample and sample[-1] != indices[-1]:
                sample.append(indices[-1])
            plot = dict(x_name=table.columns[column] if column is not None else "",
                        y_name=table.fits[0].column, indices=[idx for idx, _ in sample],
                        x=[table.rows[row-1][column] if column is not None else table.row_numbers[row-1]
                           for _, row in sample],
                        observed=[self.evaluator.observed[idx] for idx, _ in sample])
            details = dict(loss=m.loss, table_count=len(m.data_blocks), **fit_report(self.evaluator))
            from .prediction_binding import roles
            details["roles"] = roles(m)
            if self.evaluator.predictor:
                details["prediction"] = self.evaluator.predictor.preview()
        return dict(task=m.task, title=m.title, fingerprint=m.fingerprint, plan_id=self.plan_id,
                    parameter_names=m.parameter_names, domains=parameters, inferred=m.inferred,
                    columns=m.columns, rows=len(m.rows), responses=tuple(f.column for f in m.fits),
                    mask=self.evaluator.mask, active=len(self.evaluator.observed), plot=plot,
                    zero_weight=self.evaluator.zero_weight, constraints=len(m.constraints),
                    parameter_constraints=len(m.parameter_constraints),
                    equations=len(m.equations), plan=self.plan, requires_confirmation=bool(m.inferred),
                    warnings=[dict(code=code, detail=detail, **span.as_dict()) if hasattr(span, "as_dict")
                              else dict(code=code, detail=detail, line=span.line, column=span.column,
                                        end_line=span.end_line, end_column=span.end_column)
                              for code, span, detail in m.warnings],
                    **details)


def prepare(model: Model, max_fe=_DEFAULT_LIMIT, seed=DEFAULT_SEED, *, max_rhs=200_000, max_analysis=20_000,
            requested=None, auto_budget=False):
    """Compile input and select the registered method without calling the objective."""
    started = perf_counter()
    limit = positive_limit(DEFAULT_FE if max_fe is _DEFAULT_LIMIT else max_fe)
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise Diagnostic("E052", detail="seed")
    if numpy.__version__ != "2.5.5" or scipy.__version__ != "1.18.1":
        raise Diagnostic("E055", detail="backend_version")
    if len(model.expanded_parameters) > 4096:
        raise Diagnostic("E053", detail="parameters")
    if model.strategy.polish is not None and type(model.strategy.polish) is not bool:
        raise Diagnostic("E052", detail="polish")
    if model.strategy.fast_refine is not None and (
            model.strategy.fast_fit is None or model.strategy.fast_refine not in ("local", "population", "hybrid")):
        raise Diagnostic("E052", detail="fast_refine")
    if (model.strategy.fast_fit is not None and model.strategy.fast_refine != "local"
            and not (requested or model.strategy.method or model.strategy.stages)):
        requested = "mpde"
    method, stages = resolve(model, solvers.prepare(model, requested), seed, requested=requested)
    if model.strategy.fast_refine in ("population", "hybrid") and (stages or method.algorithm not in (MPDE, *ADVANCED.values())):
        raise Diagnostic("E050", detail="fast_refine")
    if method.algorithm == MPDE:
        if model.strategy.max_fe is not None:
            tuned = positive_limit(model.strategy.max_fe)
            limit = tuned if auto_budget or max_fe is _DEFAULT_LIMIT else min(limit, tuned)
        elif auto_budget or max_fe is _DEFAULT_LIMIT:
            limit = ADAPTIVE_FE
        if limit > ADAPTIVE_FE:
            raise Diagnostic("E052", detail="max_fe")
    elif auto_budget:
        if method.algorithm == "scipy.multistart":
            limit = 8192
        elif method.algorithm == "scipy.least_squares.trf.scaled":
            limit = min(_OTHER_AUTO_CEILING, max(1024, 64*(1+2*len(method.free))))
        elif method.algorithm == "scipy.lattice":
            limit = max(8192, min(_OTHER_AUTO_CEILING, method.candidates or 0))
        elif (method.algorithm in (OSCILLATORY, MIXED_DE)
              or method.algorithm in GLOBAL.values() or method.algorithm in ADVANCED.values()):
            limit = 8192
        elif method.algorithm in LOCAL.values():
            limit = 1024
    evaluator = Evaluator(model, oscillation=method.oscillation)
    # Dense differentiation needs a Jacobian. Reject excessive work before allocating it.
    width = len(method.free)
    height = max(len(evaluator.observed), len(model.equations),
                 len(model.constraints) + len(model.parameter_constraints), 1)
    if (method.algorithm not in (MPDE, *ADVANCED.values())
            and (width * height > 4_000_000 or width > 1024)):
        raise Diagnostic("E053", detail="jacobian")
    plan = dict(algorithm=method.algorithm, initial=method.initial, starts=method.starts,
                candidates=method.candidates, seed=seed, max_fe=limit, precision="binary64",
                scipy=scipy.__version__, numpy=numpy.__version__, policy=1)
    if any(p.decimals is not None for p in model.expanded_parameters):
        plan["quantized"] = True
    if model.strategy.rounding is not None or any(p.decimals is not None for p in model.expanded_parameters):
        plan["rounding"] = model.strategy.rounding or "round"
    if model.strategy.eq_atol is not None or model.strategy.eq_rtol is not None:
        plan.update(eq_atol=evaluator.eq_atol, eq_rtol=evaluator.eq_rtol)
        log.debug("explicit equality tolerances atol=%g rtol=%g", evaluator.eq_atol, evaluator.eq_rtol)
    if model.parameter_constraints:
        plan["parameter_constraints"] = len(model.parameter_constraints)
    if method.algorithm == MPDE:
        from .solvers.adaptive_domain import settings
        plan["adaptive"] = settings(model, method, batch=evaluator.batch_objective)
    if method.algorithm in ADVANCED.values():
        plan["stopping"] = dict(patience=model.strategy.patience or 100,
                                min_delta=model.strategy.min_delta or 0., target=model.strategy.target)
    if model.fits and (model.loss != "sse" or len(model.data_blocks) > 1):
        plan.update(loss=model.loss, table_count=len(model.data_blocks))
    if model.dynamics is not None:
        plan.update(integrator=model.dynamics.algorithm, max_rhs=max_rhs,
                    step=model.dynamics.step, interval=(model.dynamics.start, model.dynamics.stop),
                    states=evaluator.system.names, time=model.dynamics.time, samples=len(evaluator.times))
        if evaluator.system.rates:
            plan["implicit_method"] = "scipy.optimize.root.hybr"
    if method.oscillation and method.oscillation.enclosure:
        plan.update(search_enclosure=method.oscillation.enclosure, enclosure_rule="quadratic_minorant")
    if model.task == "calculate" or evaluator.uses_integral:
        plan["max_analysis"] = max_analysis
    if model.readouts:
        plan.update(readout_names=tuple(k for k, _ in model.readouts), readout_width=evaluator.readout_width)
    if stages:
        plan.update(algorithm="chain", stages=stages)
    if model.sweeps:
        from .sweeps import prepare_scan
        prepare_scan(model, plan, auto_budget)
        if auto_budget and method.algorithm != MPDE:
            plan["max_fe"] = min(plan["max_fe"], _OTHER_AUTO_CEILING)
    if model.toolbox:
        plan.update(toolbox=model.toolbox, toolbox_version=1)
    if model.strategy.fast_fit is not None:
        from .fast_fit import describe
        plan["fast_fit"] = describe(model, evaluator, method, plan.get("per_case", limit))
    elif not stages:
        from .global_polish import describe
        spec = describe(model, method, evaluator)
        if spec:
            plan["polish"] = spec
    plan_id = fingerprint({"model": model.fingerprint, "plan": plan})
    log.info("prepared task=%s method=%s dimension=%d budget=%d elapsed=%.6f",
             model.task, method.algorithm, len(method.initial), limit, perf_counter() - started)
    return Prepared(model, evaluator, method, plan, plan_id)


def with_start(prepared, value):
    """A caller may supply a checked point, never an executable optimizer state."""
    if type(value) is not dict or value.keys() != {"model", "plan", "names", "point"}:
        raise Diagnostic("E052", detail="restart")
    if (value["model"] != prepared.model.fingerprint or value["plan"] != prepared.plan_id or
            value["names"] != list(prepared.model.parameter_names)):
        raise Diagnostic("E041", detail="restart")
    method = prepared.method
    restartable = {"scipy.least_squares.trf", "scipy.least_squares.trf.scaled", "scipy.minimize.slsqp", OSCILLATORY,
                   MPDE,
                   *GLOBAL.values(), *LOCAL.values(), *ADVANCED.values()}
    if prepared.model.sweeps or prepared.plan.get("stages") or method.algorithm not in restartable or method.grid:
        raise Diagnostic("E050", detail="restart")
    numbers = value["point"]
    if type(numbers) is not list or len(numbers) != len(method.initial):
        raise Diagnostic("E026", detail="restart")
    for p, number in zip(prepared.model.expanded_parameters, numbers, strict=True):
        if (type(number) not in (float, int) or (type(number) is int and abs(number) > 2**53)
                or not isfinite(number) or p.kind != "real"
                or (p.lower is not None and number < p.lower)
                or (p.upper is not None and number > p.upper)):
            raise Diagnostic("E026", p.span, p.name)
    checked = prepared.evaluator.quantize(numbers)
    domain_ok, *_ = prepared.evaluator.parameter_check(checked)
    if not domain_ok:
        raise Diagnostic("E026", detail="parameter_constraint")
    initial = tuple(map(float, checked))
    plan = {**prepared.plan, "initial": initial, "restart_of": prepared.plan_id}
    explicit = (True,) * len(initial)
    return replace(prepared, method=replace(method, initial=initial, explicit=explicit),
                   plan=plan, plan_id=fingerprint({"model": prepared.model.fingerprint, "plan": plan}))


def _point(point: Evaluation, model: Model):
    row = asdict(point)
    row.pop("components", None)
    if model.fits:
        row["sse"] = (point.objective if model.loss == "sse"
                      else raw_weighted_sse(point.residuals, point.weights))
        scale = max(map(abs, point.residuals)) or 1.0
        row["rmse"] = scale * sqrt(fsum((r/scale)**2 for r in point.residuals) / len(point.residuals))
    elif model.task == "feasible":
        row["objective"] = None
    return row


def _rank(point, task):
    # Candidate ranking is separate from proof of convergence.
    value = -point.objective if task == "maximize" else point.objective
    return (not point.feasible, 0. if point.feasible else sum(point.violations), value)


def execute(prepared: Prepared, budget: Budget, on_progress=None, *, trace=False, _adapter=None,
            probe=None, trial_at=None):
    """Apply block-local limits inside the shared ledger, including nested stages and sweeps."""
    work = budget.analysis
    before, rhs_before = work.limit, work.rhs.limit
    if "max_analysis" in prepared.plan:
        work.limit = min(before, work.used + prepared.plan["max_analysis"])
    if "max_rhs" in prepared.plan:
        work.rhs.limit = min(rhs_before, work.rhs.used + prepared.plan["max_rhs"])
    try:
        return _execute(prepared, budget, on_progress, trace=trace, _adapter=_adapter,
                        probe=probe, trial_at=trial_at)
    finally:
        work.limit, work.rhs.limit = before, rhs_before


def _execute(prepared: Prepared, budget: Budget, on_progress=None, *, trace=False, _adapter=None,
             probe=None, trial_at=None, _continuation=None):
    """Solver callbacks are the only path to evaluating a candidate in a run."""
    if _adapter is not None and (prepared.method.algorithm != "python.optimize"
                                 or prepared.plan.get("stages") or prepared.plan.get("fast_fit")):
        raise Diagnostic("E050", detail="custom_adapter")
    start = perf_counter()
    model = prepared.model
    remaining = min(prepared.plan["max_fe"], budget.remaining)
    initial_used = budget.used
    # Only full-data passes share a measured candidate. Sampling has its own
    # ledger of scores. A late local step must not displace a better full fit.
    best = _continuation.best if _continuation is not None else None
    trace_rows = []
    valid_count = 0
    invalid_count = 0
    first_numeric_error = None
    numeric_rejections = 0
    # A calculator, a standalone simulation and an explicit probe have no
    # alternative candidate. Keep the original exception for those requests.
    can_reject = not probe and model.task in {"fit", "solve", "minimize", "maximize", "feasible"}
    work = budget.analysis
    first_call, first_note, first_rhs = work.used, len(work.notes), work.rhs.used
    result = dict(status="failed", reason="not_converged", proven=False, roots=(),
                  nfev=None, njev=None, scipy_status=None, cache_hits=0)
    stages = prepared.plan.get("stages")
    if stages:
        result["stages"] = []
    log.info("run start task=%s method=%s remaining=%d", model.task, prepared.method.algorithm, remaining)
    relation_cache = (prepared.evaluator.relation_cache() if isinstance(prepared.evaluator, Evaluator)
                      and prepared.method.algorithm == "scipy.minimize.slsqp" else None)

    # The scalar check is also the entire relation set for these fits. Other
    # models retain the general two-stage constraint and analysis accounting.
    screen_prediction = bool(
        type(prepared.evaluator) is Evaluator and model.prediction
        and model.task == "fit" and model.parameter_constraints
        and not (model.equations or model.constraints or model.dynamics or prepared.evaluator.uses_integral)
    )

    def record_rejection(issue, count=1):
        nonlocal numeric_rejections, first_numeric_error
        numeric_rejections += count
        if first_numeric_error is None:
            first_numeric_error = issue.as_dict()
            log.info("first rejected numeric trial task=%s fe=%d code=%s line=%d column=%d",
                     model.task, budget.used-initial_used, issue.code, issue.span.line, issue.span.column)

    def evaluate(values, *, counted=False):
        nonlocal best, valid_count, invalid_count
        if not counted:
            budget.check()
            if budget.used - initial_used >= remaining:
                raise RunStopped("limit")
            budget.take()
        evaluator = prepared.evaluator
        quantize = getattr(evaluator, "quantize", None)
        needs_quantization = bool(getattr(evaluator, "needs_quantization", False))
        candidate = values
        try:
            if needs_quantization and callable(quantize):
                candidate = quantize(values)
            domain_ok = True
            if not screen_prediction and (
                    needs_quantization or getattr(evaluator, "_parameter_constraint_count", 0)
            ) and callable(getattr(evaluator, "parameter_check", None)):
                domain_ok, margins, violations, total = evaluator.parameter_check(candidate)
            if screen_prediction:
                # Only parameter relations exist in this branch. Infeasible
                # candidates still take the normal E026 trace and ledger path.
                point = evaluator(candidate, screen_prediction=True)
                domain_ok = point.feasible
            elif not domain_ok:
                point = evaluator.synthetic_parameter_failure(candidate, margins, violations, total)
            elif model.dynamics is not None or "max_analysis" in prepared.plan:
                point = evaluator(candidate, work=work)
            elif relation_cache is not None:
                point = evaluator(candidate, relation_cache=relation_cache)
            else:
                point = evaluator(candidate)
        except RunStopped as stop:
            if trace:
                trace_rows.append(dict(parameters=[float(x) if isfinite(x) else None for x in candidate],
                                       predictions=None, residuals=None, sse=None, failure=stop.code))
            raise
        except Exception as exc:
            invalid_count += 1
            rejected = _invalid_trial(exc) if can_reject else None
            if trace:
                trace_rows.append(dict(parameters=[float(x) if isfinite(x) else None for x in candidate],
                                       predictions=None, residuals=None, sse=None,
                                       failure=getattr(rejected or exc, "code", "E057")))
            if rejected is not None:
                record_rejection(rejected)
                if on_progress is not None:
                    on_progress(budget.used - initial_used, best)
                raise rejected from None
            raise
        if not domain_ok:
            invalid_count += 1
            if trace:
                trace_rows.append(dict(parameters=[float(x) for x in candidate],
                                       predictions=None, residuals=None, sse=None, failure="E026"))
            if on_progress is not None:
                on_progress(budget.used - initial_used, best)
            return point
        if (_continuation is not None and _continuation.strict_margins and point.feasible
                and any(m < 0 for m in point.margins)):
            # Integral differential evolution admits only nonnegative margins.
            # Keep its feasibility rule during the final mesh search as well.
            point = replace(point, feasible=False)
        valid_count += int(point.feasible)
        if (prepared.plan.get("_refining") and budget.used - initial_used == 1 and point.feasible):
            result["_initial_objective"] = point.objective
        if best is None or _rank(point, model.task) < _rank(best, model.task):
            best = point
        if trace:
            item = dict(parameters=point.parameters, predictions=point.predictions,
                        residuals=point.residuals, sse=point.objective)
            if model.fits and model.loss != "sse":
                item.update(sse=raw_weighted_sse(point.residuals, point.weights),
                            objective=point.objective, loss=model.loss)
            trace_rows.append(item)
        if on_progress is not None:
            on_progress(budget.used - initial_used, best)
        return point

    def screen(values):
        """One FE per trial, including nonfinite trials. Batches never cross a stage limit."""
        nonlocal best, valid_count, invalid_count
        if budget.used - initial_used + len(values) > remaining:
            raise RunStopped("limit")
        budget.take_batch(len(values))
        waves = prepared.method.algorithm == OSCILLATORY
        evaluator = prepared.evaluator
        try:
            raw = numpy.asarray(values, dtype=float)
            adjusted = (numpy.vstack([evaluator.quantize(vector) for vector in raw])
                        if evaluator.needs_quantization else raw)
            feasible_mask = numpy.ones(len(raw), dtype=bool)
            numeric_failures = {}
            if evaluator._parameter_constraint_count:
                for i, vector in enumerate(adjusted):
                    try:
                        feasible_mask[i] = evaluator.parameter_check(vector)[0]
                    except Diagnostic as issue:
                        rejected = _invalid_trial(issue) if can_reject else None
                        if rejected is None:
                            raise
                        feasible_mask[i] = False
                        numeric_failures[i] = rejected
            indexes = numpy.flatnonzero(feasible_mask)
            if len(indexes) == len(raw):
                bundle = evaluator.screen(adjusted, waves=waves)
            elif len(indexes):
                selected = evaluator.screen(adjusted[indexes], waves=waves)
                if waves:
                    full_waves = tuple(numpy.full((len(raw),), numpy.nan) for _ in selected)
                    for slot, part in enumerate(selected):
                        full_waves[slot][indexes] = part
                    bundle = full_waves
                else:
                    full = numpy.full((len(raw),), numpy.nan)
                    full[indexes] = selected
                    bundle = full
            else:
                bundle = (tuple(numpy.full((len(raw),), numpy.nan) for _ in range(3))
                          if waves else numpy.full((len(raw),), numpy.nan))
            scores = bundle[0] if waves else bundle
        except Exception as exc:
            invalid_count += len(values)
            if trace:
                trace_rows.extend(dict(parameters=[float(x) for x in vector],
                                       predictions=None, residuals=None,
                                       sse=None, failure=getattr(exc, "code", "E057"))
                                  for vector in numpy.asarray(values, dtype=float))
            raise
        active = numpy.isfinite(scores) & feasible_mask
        if waves:
            for part in bundle[1:]:
                active &= numpy.isfinite(part)
        valid = int(active.sum())
        valid_count += valid
        invalid_count += len(scores) - valid
        if valid != len(scores):
            # Keep bad coordinates out of the winner calculation even for
            # maximization, where a positive infinity would otherwise win.
            if waves:
                bundle = tuple(numpy.where(active, part, numpy.nan) for part in bundle)
                scores = bundle[0]
            else:
                bundle = scores = numpy.where(active, scores, numpy.nan)
            bad = numpy.flatnonzero(feasible_mask & ~active)
            if len(bad):
                issue = Diagnostic("E056", model.objective.span) if model.objective else Diagnostic("E056")
                numeric_failures.update(dict.fromkeys(bad, issue))
            if numeric_failures:
                record_rejection(numeric_failures[min(numeric_failures)], len(numeric_failures))
        if trace:
            for i, (vector, score, ok) in enumerate(zip(adjusted, scores, active, strict=True)):
                item = dict(parameters=vector.tolist(), predictions=() if ok else None,
                            residuals=() if ok else None, sse=float(score) if ok else None)
                if not ok:
                    item["failure"] = numeric_failures[i].code if i in numeric_failures else "E026"
                trace_rows.append(item)
        if valid:
            costs = -scores if model.task == "maximize" else scores
            which = int(numpy.nanargmin(costs))
            zeros = (0.,) if evaluator.permutation_levels else ()
            point = Evaluation(tuple(adjusted[which].tolist()), float(scores[which]),
                               margins=zeros, violations=zeros)
            if best is None or _rank(point, model.task) < _rank(best, model.task):
                best = point
        if on_progress is not None:
            on_progress(budget.used - initial_used, best)
        return bundle

    if (model.prediction and not (model.prediction.use_mp or model.prediction.loss_entry)
            and prepared.method.algorithm in ADVANCED.values()
            and not model.parameter_constraints and not model.constraints
            and not prepared.method.grid and all(p.kind == "real" for p in model.parameters)):
        def population(vectors):
            # The optimiser has committed to this population. Count every submitted
            # candidate, including an incomplete last generation, exactly once.
            predictor = prepared.evaluator.predictor
            width = max(1, min(32, 200_000 // max(1, model.response_cells)))
            for start_at in range(0, len(vectors), width):
                chunk = vectors[start_at:start_at + width]
                if budget.used - initial_used + len(chunk) > remaining:
                    raise RunStopped("limit")
                params = [dict(zip(model.parameter_names, map(float, prepared.evaluator.quantize(v)), strict=True))
                          for v in chunk]
                budget.check()
                session = predictor.ensure_session()
                budget.take_batch(len(params))
                started = perf_counter()
                predictor.batch = iter(session.evaluate_batch(params, allow_invalid=True))
                predictor.elapsed_s += perf_counter() - started
                try:
                    for vector in chunk:
                        try:
                            yield evaluate(vector, counted=True)
                        except InvalidTrial:
                            yield None
                finally:
                    predictor.batch = None
        evaluate.population = population
    if prepared.method.algorithm == OSCILLATORY and getattr(prepared.evaluator, "batch_objective", False):
        evaluate.waves = screen

    if prepared.method.algorithm == "scipy.multistart" and getattr(prepared.evaluator, "batch_objective", False):
        evaluate.screen = screen
    if prepared.method.algorithm == "scipy.lattice" and getattr(prepared.evaluator, "permutation_levels", ()):
        evaluate.permutations = screen
    if prepared.method.algorithm == MPDE:
        # The optimizer can revisit cached trials without invoking evaluate().
        # Check the same cancellation signal even on those visits. A batch
        # winner must be the actual point recorded by screen(), never a replay.
        evaluate.cancelled = lambda: budget.cancel is not None and budget.cancel.is_set()
        evaluate.backend = dict(prepared.plan["adaptive"], generations=0, cache_hits=0,
                                complete_finite_check=False, batches=0)
        if prepared.plan["adaptive"]["batch"]:
            evaluate.screen = screen
            evaluate.best = lambda: best

    chosen = None
    readouts = None
    try:
        budget.check()
        if model.sweeps:
            from .sweeps import run_scan
            return run_scan(prepared, budget, on_progress, trace)
        trace_width = (len(model.expanded_parameters) + 2*model.response_cells
                       + len(model.equations) + 1)
        # Bound the combined trace before starting the first stage. Independent
        # per-stage limits alone could admit up to eight times the normal cap.
        size = min(remaining, sum(s["max_fe"] for s in stages)) if stages else remaining
        if trace and size * trace_width > 500_000:
            raise Diagnostic("E053", detail="trace")
        if probe:
            from .prediction_binding import trial
            chosen, summary = trial(prepared, evaluate, probe, trial_at, remaining)
            # Half-step predictions belong to the diagnostic, not the fitted problem.
            best = chosen
            result["probe"] = summary
            from .solvers.scipy_adapter import Outcome
            outcome = Outcome(chosen, chosen.feasible, "evaluated", nfev=summary["fe"])
        elif prepared.plan.get("fast_fit"):
            from .fast_fit import run
            return run(prepared, budget, on_progress, trace, _execute)
        elif prepared.plan.get("polish", {}).get("enabled") and _adapter is None:
            from .global_polish import run
            return run(prepared, budget, on_progress, trace, _execute)
        elif prepared.plan.get("_refining"):
            from .local_refine import solve as refine
            outcome = refine(prepared, evaluate, remaining)
        elif stages:
            return run_chain(prepared, budget, on_progress, trace, execute)
        else:
            adapter = solvers.solve if _adapter is None else _adapter
            allowance = prepared.plan.get("_search_horizon", remaining)
            if _continuation is not None and _continuation.sample_winner is not None:
                # A partial final generation can produce a winner outside the
                # last complete population. Score it on the new data as well.
                try:
                    evaluate(_continuation.sample_winner)
                except InvalidTrial:
                    pass
                allowance -= 1
            outcome = adapter(model, prepared.method, evaluate, max_fe=allowance, seed=prepared.plan["seed"])
        # Cover cancellation while HiGHS is inside its native call or the
        # adaptive backend is finalizing its last generation.
        if ((prepared.method.algorithm in ("scipy.milp", MPDE) or prepared.plan.get("_refining"))
                and budget.cancel is not None
                and budget.cancel.is_set()):
            if prepared.method.algorithm == MPDE:
                # The core finished, but the host has not accepted a point.
                # Keep its stop code separately from the cancellation seen by
                # consumers, including the target indicator in the report.
                state = evaluate.backend
                state["core_termination"] = state.pop("termination", outcome.reason)
                state.pop("target_met", None)
            raise RunStopped("cancelled")
        chosen = outcome.point
        if (_continuation is not None and best is not None and best.feasible and outcome.converged
                and (model.task != "solve" or best.is_root)):
            chosen = best
        ok = (outcome.converged and chosen is not None and chosen.feasible
              and (model.task != "solve" or chosen.is_root))
        if (not ok and prepared.plan.get("_prior_success") and best is not None and best.feasible
                and outcome.reason in ("not_converged", "no_feasible")):
            # A failed descent at a constrained boundary cannot revoke an
            # already successful run. Keep the local exit in the phase report.
            result["_local_stop"] = outcome.reason
            chosen, ok = best, True
            outcome = replace(outcome, reason="converged")
        if ok and model.task == "solve" and prepared.plan.get("_refining"):
            outcome = replace(outcome, roots=(chosen,))
        if ok and model.readouts and not prepared.plan.get("_sampling"):
            readouts = prepared.evaluator.readouts(chosen)
            log.debug("derived outputs ready fields=%d", len(readouts))
        result.update(status="completed" if ok else "failed", reason=outcome.reason,
                      roots=[_point(p, model) for p in outcome.roots], proven=bool(outcome.proven),
                      nfev=outcome.nfev, njev=outcome.njev, scipy_status=outcome.scipy_status,
                      cache_hits=outcome.cache_hits, feasible_count=outcome.feasible_count)
        if outcome.backend:
            result["backend"] = outcome.backend
    except RunStopped as stopped:
        result.update(status=stopped.code, reason=stopped.code)
        if getattr(stopped, "backend", None):
            result.update(backend=stopped.backend, nfev=stopped.backend["nfev"])
        if model.task == "solve":
            result["roots"] = [_point(root, model) for root in stopped.roots]
    except Diagnostic as issue:
        result.update(reason=issue.code, diagnostic=issue.as_dict())
        log.warning("evaluation stopped code=%s fe=%d", issue.code, budget.used - initial_used)
    except Exception:
        log.exception("solver callback failed fe=%d", budget.used - initial_used)
        result.update(reason="E057", diagnostic=Diagnostic("E057").as_dict())

    used = budget.used - initial_used
    if prepared.method.algorithm == MPDE:
        backend = evaluate.backend
        backend.setdefault("termination", result["reason"])
        if backend.get("target") is not None:
            backend.setdefault("target_met", False)
        backend.update(nfev=used, invalid=invalid_count)
        result.update(backend=backend, nfev=used, cache_hits=backend["cache_hits"])
    if relation_cache is not None:
        result["reused_constraints"] = relation_cache.hits
        log.debug("static constraints reused=%d calls=%d", relation_cache.hits, used)
    if invalid_count:
        result["invalid_evaluations"] = invalid_count
    if numeric_rejections:
        result.update(numeric_rejections=numeric_rejections, first_numeric_error=first_numeric_error)
        log.info("numeric rejections=%d evaluated=%d", numeric_rejections, used)
        # A domain hole is not evidence of global optimality or infeasibility.
        result["proven"] = False
        # A penalty cannot become a fitted value or a proof of infeasibility.
        # Cancellation, engine failures and user programming errors take precedence.
        if best is None and result["status"] in ("failed", "limit") and (
                "diagnostic" not in result or result["reason"] in ("E051", "E056")):
            result.update(status="failed", reason=first_numeric_error["code"], proven=False,
                          diagnostic=first_numeric_error.copy())
    if _continuation is not None:
        _continuation.best = best if best is not None and best.feasible else None
    chosen_row = _point(chosen, model) if chosen is not None else None
    if readouts is not None:
        chosen_row["readouts"] = readouts
    best_row = chosen_row if best is chosen else (_point(best, model) if best is not None else None)
    if (best_row is not None and best.feasible and model.readouts and "readouts" not in best_row
            and not prepared.plan.get("_sampling")
            and result["status"] in ("limit", "failed") and not result.get("diagnostic")):
        try:
            best_row["readouts"] = prepared.evaluator.readouts(best)
        except (Diagnostic, FloatingPointError, OverflowError):
            # An optional projection must not discard an already measured solution.
            log.warning("readouts unavailable for retained candidate", exc_info=True)
    result.update(fe=used, feasible_evaluations=valid_count,
                  analysis_count=work.used - first_call, analysis=work.notes[first_note:],
                  rhs_count=work.rhs.used - first_rhs,
                  point=chosen_row, best_candidate=best_row,
                  best_feasible=best_row if best is not None and best.feasible else None)
    if model.fits and isinstance(prepared.evaluator, Evaluator) and not prepared.plan.get("_sampling"):
        reported = chosen if result["status"] == "completed" else best
        if reported is not None:
            kind = ("point" if result["status"] == "completed"
                    else "best_feasible" if reported.feasible else "best_candidate")
            result.update(fit_report(prepared.evaluator, reported, basis=kind))
        if prepared.evaluator.predictor:
            prepared.evaluator.predictor.report(result, reported)
    if trace:
        result["trace"] = trace_rows
    log.info("run end status=%s reason=%s fe=%d elapsed=%.6f",
             result["status"], result["reason"], used, perf_counter() - start)
    return result
