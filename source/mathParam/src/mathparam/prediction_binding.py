"""Map registered predictor outputs onto the existing metered observation vector."""
import ast
import math
from contextlib import contextmanager
from dataclasses import asdict, replace
from time import perf_counter

import numpy as np

from .logging_api import get_logger
from .model import Diagnostic, Evaluation, RunStopped, fingerprint

log = get_logger(__name__)


def active_tables(model):
    """Keep original table IDs, but exclude unselected tables from both Python and scoring."""
    if not model.prediction or all(t.fits for t in model.data_blocks):
        return model, ()
    blocks = model.data_blocks
    needed = ({t.index for t in blocks} if model.prediction.use_mp
              else {a.table_id for c in model.prediction.calls for a in c.args if a.table_id})
    omitted = tuple(dict(id=t.index, name=t.name, rows=len(t.rows), auxiliary=t.index in needed)
                    for t in blocks if not t.fits)
    selected = tuple(t for t in blocks if t.fits)
    if not selected:
        raise Diagnostic("E031", detail="prediction_table")
    paired = tuple(zip(model.prediction.tables, blocks, strict=True))
    spec = replace(model.prediction, tables=tuple(s for s, t in paired if t.fits),
                   auxiliary=tuple((s, t) for s, t in paired if not t.fits and t.index in needed))
    columns = tuple(dict.fromkeys(c for t in selected for c in t.columns))
    rows = []
    for t in selected:
        indexes = {name: i for i, name in enumerate(t.columns)}
        rows.extend(tuple(row[indexes[c]] if c in indexes else None for c in columns) for row in t.rows)
    fits = selected[0].fits if len(selected) == 1 else model.fits
    return replace(model, tables=selected, prediction=spec, columns=columns, rows=tuple(rows), fits=fits), omitted


class MeasuredPrediction(Evaluation):
    """Keep the solver's original trajectory with its point, outside the public point JSON."""
    __slots__ = ("samples",)


def _static_source(source):
    root = ast.parse(source.code)
    imports = set()
    step = False
    role = getattr(source, "role", "entry")
    module = getattr(source, "module", "")
    for node in ast.walk(root):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])
    if role == "entry":
        for node in root.body:
            if isinstance(node, ast.FunctionDef) and node.name == source.name:
                step = any(k.arg == "step_scale" for k in node.args.kwonlyargs)
    return dict(entry=source.name, filename=source.filename, sha256=source.digest,
                first_line=source.first_line, imports=sorted(imports), step_scale=step,
                role=role, module=module)


def roles(model):
    """Describe all tables independently, including multi-response and unused columns."""
    from .language._expression import identifiers
    definitions = dict(model.definitions)
    output = []
    for i, part in enumerate(model.data_blocks):
        targets = [fit.column for fit in part.fits]
        weights = list(dict.fromkeys(f.weight for f in part.fits if f.weight))
        groups = list(dict.fromkeys(p.group for p in model.parameters if p.group))
        used = set()
        pending = [fit.expr for fit in part.fits if fit.expr.op != "prediction"]
        while pending:
            for node in identifiers(pending.pop()):
                if node.value not in used:
                    used.add(node.value)
                    if node.value in definitions:
                        pending.append(definitions[node.value])
        table_id = part.index
        if model.dynamics:
            used.add(model.dynamics.time)
        if model.prediction:
            table_id = model.prediction.tables[i].id
            if model.prediction.use_mp:
                used.update(part.columns)
            for call in model.prediction.calls:
                if table_id not in call.table_ids:
                    continue
                used.add(call.axis)
                for arg in call.args:
                    if arg.kind == "column" or (arg.kind == "slice" and arg.table_id == table_id):
                        used.add(arg.name)
                    if arg.kind == "tables" or (arg.kind in ("table", "slice")
                                               and arg.table_id == table_id and not arg.name):
                        used.update(part.columns)
        auxiliary = set(targets + weights + groups)
        available = [c for c in part.columns if c not in auxiliary]
        output.append(dict(id=table_id, name=part.name, responses=targets, weights=weights, groups=groups,
                           inputs=[c for c in available if c in used], unused=[c for c in available if c not in used]))
    return dict(tables=output, optimized=[p.name for p in model.expanded_parameters if not p.fixed],
                fixed=[p.name for p in model.expanded_parameters if p.fixed],
                constants={k: expr.value for k, expr in model.definitions if expr.op == "number"},
                derived=[k for k, expr in model.definitions if expr.op != "number"])


def authorization(plans, confirm, data):
    """Only the local host can submit this digest. Never read consent from the document."""
    if not any(p.model.prediction for p in plans.values()):
        return None
    from app_paths import user_data_path
    from .python_env import default_runtime_dir
    root = default_runtime_dir()
    site = user_data_path() / "Python" / "site-packages"
    try:
        layers = sorted(p.name for p in site.glob("lib-*") if p.is_dir())
        manifest = (root / "runtime.json").read_bytes()
    except OSError as exc:
        raise Diagnostic("E055", detail="python_runtime") from exc
    from hashlib import sha256
    return fingerprint(dict(confirm=confirm, source=data["source"], base_dir=data.get("base_dir"),
                            runtime=sha256(manifest).hexdigest(), site=str(site), layers=layers))


class PredictionBinding:
    """Prepare masks once. No interpreter or user module is started by construction."""

    def __init__(self, evaluator, definitions=()):
        model = evaluator.model
        self.spec = model.prediction
        self.session = self.sampler = self.raw = None
        self.step_scale = 1.
        self.tables = []
        self.destinations = {}
        self.sources = [_static_source(s) for s in self.spec.sources]
        self.sources_by_name = {
            s["entry"]: s for s in self.sources if s.get("role", "entry") == "entry"
        }
        self.sampling_s = 0.
        self.elapsed_s = 0.
        self.evaluations = 0
        self.counts = {}
        responses = iter(evaluator._responses)
        self.row_slots = {}
        offset = 0
        for part, spec in zip(model.data_blocks, self.spec.tables, strict=True):
            array = np.asarray(part.rows, dtype=float)
            keep = (~np.isnan(array).any(axis=1) if model.missing == "drop_row"
                    else np.ones(len(array), dtype=bool))
            private = {f.column for f in part.fits} | {f.weight for f in part.fits}
            self.row_slots[spec.id] = np.flatnonzero(keep) + offset
            offset += len(array)
            observed = {c: np.ascontiguousarray(array[keep, j])
                        for j,c in enumerate(part.columns) if c in private} if self.spec.use_mp else {}
            columns = {c: np.ascontiguousarray(array[keep, j])
                       for j, c in enumerate(part.columns) if c not in private}
            active = {}
            for fit in part.fits:
                response = next(responses)
                if response.formula is not None:
                    continue
                mask = np.zeros(len(array), dtype=bool)
                mask[response.local_rows] = True
                active[fit.column] = mask[keep]
                self.destinations[spec.id, fit.column] = (response.destinations,
                                                          np.flatnonzero(active[fit.column]))
            self.tables.append(dict(id=spec.id, meta=dict(spec.meta), name=part.name,
                                    positions=np.arange(spec.start, spec.start + len(array))[keep],
                                    columns=columns, row_numbers=np.asarray(part.row_numbers)[keep], active=active,
                                    observed=observed, fit_mask=active))
        if set(self.destinations) != {(i, col) for c in self.spec.calls for i in c.table_ids for col in c.outputs}:
            raise Diagnostic("E052", detail="prediction_binding")
        self.runtime_spec = replace(self.spec, tables=self.spec.tables + tuple(s for s, _ in self.spec.auxiliary))
        self.runtime_tables = list(self.tables)
        for spec, part in self.spec.auxiliary:
            array = np.asarray(part.rows, dtype=float)
            invalid = np.isnan(array).any(axis=1)
            if (model.missing != "drop_row" and invalid.any()) or invalid.all():
                raise Diagnostic("E031", detail="prediction_input")
            columns = {c: np.ascontiguousarray(array[~invalid, j]) for j, c in enumerate(part.columns)}
            self.runtime_tables.append(dict(id=spec.id, name=part.name, meta=dict(spec.meta), columns=columns,
                                            positions=np.flatnonzero(~invalid) + spec.start,
                                            row_numbers=np.asarray(part.row_numbers)[~invalid]))
        if self.spec.use_mp:
            from .mp_context import Context
            self.context = Context(model, evaluator._bindings, definitions, self.tables, self.row_slots)
            self.runtime_spec = replace(self.runtime_spec, **self.context.metadata)
        log.info("prediction bound calls=%d tables=%d outputs=%d", len(self.spec.calls),
                 len(self.tables), len(self.destinations))

    def preview(self):
        dependencies = []
        seen = set()
        for source in self.sources:
            if source.get("role", "entry") != "dependency":
                continue
            module = source.get("module", "")
            if not module or source["filename"] == "<inline>":
                continue
            key = (module, source["filename"], source["sha256"])
            if key in seen:
                continue
            seen.add(key)
            dependencies.append(dict(
                module=module, filename=source["filename"], sha256=source["sha256"],
            ))
        entries = [source for source in self.sources
                   if source.get("role", "entry") == "entry"]
        return dict(sources=entries, dependencies=dependencies,
                    calls=[asdict(c) for c in self.spec.calls],
                    tables=[dict(id=t.id, name=data["name"], meta=dict(t.meta), start=t.start,
                                 stop=t.stop, total=t.total, input_rows=len(data["row_numbers"]))
                            for data, t in zip(self.tables, self.spec.tables, strict=True)],
                    step_scale=all(self.sources_by_name[c.name]["step_scale"] for c in self.spec.calls),
                    use_mp=self.spec.use_mp, strings=dict(self.spec.strings), loss_entry=self.spec.loss_entry,
                    status="static", runtime="mathParam Python")

    @contextmanager
    def authorized(self, cancel, debug=None):
        if self.session is not None or getattr(self, "_authorized", False):
            raise Diagnostic("E041", detail="prediction_session")
        self._authorized = True
        self.debug = debug
        self.cancel = cancel
        self.batch = None
        self.counts = {}
        self.sampling_s = self.elapsed_s = 0.
        self.evaluations = 0
        start = perf_counter()
        try:
            yield
        finally:
            self._authorized = False
            self.debug = None
            session, self.session = self.session, None
            self.raw = self.sampler = self.batch = None
            self.step_scale = 1.
            if session is not None:
                session.close()
            log.info("prediction session closed evaluations=%d elapsed=%.6f", self.evaluations, perf_counter()-start)

    def ensure_session(self):
        if not getattr(self, "_authorized", False):
            raise Diagnostic("E040", detail="trust_python")
        if self.cancel is not None and self.cancel.is_set():
            raise RunStopped("cancelled")
        if self.session is None:
            from .prediction_runtime import PredictionSession
            from .prediction_sampling import Sampler
            self.sampler = Sampler(self.spec, self.tables)
            self.session = PredictionSession(self.runtime_spec, self.runtime_tables, cancel=self.cancel,
                                             debug=self.debug)
        return self.session

    def fill(self, values, scope, vector, work):
        session = self.ensure_session()
        start = perf_counter()
        self.raw = None
        try:
            if self.batch is not None:
                raw = next(self.batch)
                if isinstance(raw, Diagnostic):
                    raise raw
            else:
                candidate = (self.context.values(scope, vector, work) if self.spec.use_mp
                             else {k: float(v) for k, v in scope.items()})
                raw = session.evaluate(candidate, step_scale=self.step_scale)
        except Diagnostic:
            self.elapsed_s += perf_counter() - start
            raise
        finally:
            self.evaluations += 1
        sample_start = perf_counter()
        self.raw = raw
        aligned, counts = self.sampler.sample(raw)
        for key, (dest, rows) in self.destinations.items():
            values[dest] = aligned[key][rows]
        for k, v in counts.items():
            if type(v) is int:
                self.counts[k] = self.counts.get(k, 0) + v
        self.sampling_s += perf_counter() - sample_start
        self.elapsed_s += perf_counter() - start

    def loss(self, observed, predicted, weights):
        start = perf_counter()
        result = self.session.loss(observed, predicted, weights)
        self.elapsed_s += perf_counter()-start
        if not math.isfinite(result) or result < 0:
            raise Diagnostic("E056", detail="python_loss")
        return result

    def measured(self, **fields):
        point = MeasuredPrediction(**fields)
        object.__setattr__(point, "samples", self.raw)
        self.raw = None
        return point

    def report(self, result, point):
        stats = dict(evaluations=self.evaluations, sampling_s=self.sampling_s,
                     elapsed_s=self.elapsed_s, counts=self.counts.copy())
        if self.session is not None:
            stats["runtime"] = dict(self.session.stats)
        result["prediction_stats"] = stats
        if isinstance(point, MeasuredPrediction):
            _, result["prediction_details"] = self.sampler.sample(point.samples, detail=True)
            if result.get("selection_stats"):
                from .selection_results import attach_samples, summarize
                attach_samples(self, result, point)
            self._attach_observations(result, point)
            if result.get("selection_stats"):
                summarize(result)

    @staticmethod
    def _attach_observations(result, point):
        """Use the already transformed residuals, including the global mean denominator."""
        by_id = {tab["index"]: tab for tab in result["plot_tables"]}
        rmse = result["fit_summary"]["loss"] == "rmse"
        for detail in result["prediction_details"]["table_details"]:
            table = by_id[detail["table_id"]]
            fields = {f["column"]: f for f in table["responses"]}
            numbers = table["row_numbers"]
            if list(numbers) != list(detail["row_numbers"]):
                # drop_row compressed the input, but the published diagnostics and
                # plots use the original rows, just like the normal fit report.
                positions = {v: i for i, v in enumerate(detail["row_numbers"])}
                def expand(seq, missing=None):
                    return [seq[positions[n]] if n in positions else missing for n in numbers]
                if detail["observed_axis"] is not None:
                    detail["observed_axis"] = expand(detail["observed_axis"])
                for channel in detail["responses"].values():
                    for key, values in channel.items():
                        if isinstance(values, list):
                            channel[key] = expand(values, False if key == "active" else None)
                if detail["trajectory"]["axis"] is None:
                    outputs = detail["trajectory"]["values"]
                    for name in outputs:
                        outputs[name] = expand(outputs[name])
                detail.update(row_numbers=numbers, rows=len(numbers))
            for name, channel in detail["responses"].items():
                field = fields[name]
                if "validation" in field:
                    from .selection_results import attach_channel
                    attach_channel(channel, field)
                contributions = []
                for p in field["point_indices"]:
                    if p is None or not point.weighted:
                        contributions.append(None)
                    else:
                        v = point.weighted[p-1]
                        contributions.append((v/point.objective)*v if rmse and point.objective else v*v)
                channel.update(observed=field["observed"], residuals=field["residuals"],
                               weights=field["weights"], scale=field["metrics"]["scale"],
                               contribution=contributions)


def trial(prepared, evaluate, probe, trial_at, remaining):
    """A separately requested model diagnostic. No optimiser or hidden extra calls."""
    predictor = prepared.evaluator.predictor
    count = 2 if probe == "step" else 1
    if not predictor or (count == 2 and not predictor.preview()["step_scale"]):
        raise Diagnostic("E050", detail="step_scale" if count == 2 else "predict")
    if remaining < count:
        raise RunStopped("limit")
    parameters = prepared.method.initial if trial_at is None else trial_at
    if (not isinstance(parameters, (list, tuple)) or len(parameters) != len(prepared.model.expanded_parameters)
            or any(type(x) not in (float, int) or (type(x) is int and abs(x) > 2**53)
                   or not math.isfinite(x) for x in parameters)):
        raise Diagnostic("E026", detail="trial_at")
    for x, p in zip(parameters, prepared.model.expanded_parameters, strict=True):
        if ((p.lower is not None and x < p.lower) or (p.upper is not None and x > p.upper)
                or (p.choices and x not in p.choices) or (p.kind in {"whole", "integer", "binary"} and x != int(x))):
            raise Diagnostic("E026", p.span, p.name)
    if not prepared.evaluator.parameter_check(prepared.evaluator.quantize(parameters))[0]:
        raise Diagnostic("E026", detail="trial_at")
    point = evaluate(parameters)
    summary = dict(mode=probe, fe=count, objective=point.objective, parameters=point.parameters)
    if count == 2:
        predictor.step_scale = .5
        refined = evaluate(parameters)
        delta = np.abs(np.asarray(refined.predictions)-np.asarray(point.predictions))
        if not np.isfinite(delta).all():
            raise Diagnostic("E056", detail="step_scale")
        by_response = [dict(table=k[0], column=k[1], max_abs=float(np.max(delta[dest])))
                       for k, (dest, _) in predictor.destinations.items()]
        summary.update(half_step_objective=refined.objective, max_abs=float(np.max(delta)),
                       responses=by_response)
    log.info("model probe completed kind=%s evaluations=%d", probe, count)
    return point, summary
