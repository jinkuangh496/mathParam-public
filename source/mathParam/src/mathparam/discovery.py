"""Compare a closed set of scalar fits. A comparison never edits or applies a model."""
import math
from time import perf_counter
from unicodedata import normalize

from . import analysis, execution, language
from .documents import Table
from .logging_api import get_logger
from .model import Diagnostic, RunStopped, fingerprint


log = get_logger(__name__)
MAX_ROWS = 4_000
MAX_FE = 4_096
# Fixed order also determines the last tie-breaker and the order of FE allocation.
_FAMILIES = {
    "linear": ("all_real", "{a}*{x} + {b}"),
    "quadratic": ("all_real", "{a}*{x}^2 + {b}*{x} + {c}"),
    "reciprocal": ("nonzero", "{a}/{x} + {b}"),
    "logarithm": ("positive", "{a}*log({x}) + {b}"),
    "square_root": ("nonnegative", "{a}*sqrt({x}) + {b}"),
}


def _split(table, x, y):
    if type(table) is not Table or type(x) is not str or type(y) is not str:
        raise Diagnostic("E052", detail="columns")
    if len(table.rows) > MAX_ROWS:
        raise Diagnostic("E053", detail="discovery_rows")
    if x not in table.columns or y not in table.columns:
        raise Diagnostic("E021", detail="column")
    if x == y:
        raise Diagnostic("E023", detail="response")
    # Names are quoted data only. In particular a preview must not add a line or close a name.
    if any(char in name for name in (x, y) for char in "`\r\n\u2028\u2029"):
        raise Diagnostic("E033", detail="column")
    xi, yi = table.columns.index(x), table.columns.index(y)
    groups, training, validation = {}, [], []
    for n, row in enumerate(table.rows, 1):
        if row[xi] is None or row[yi] is None:
            raise Diagnostic("E031", detail="discovery_missing")
        predictor, observed = float(row[xi]), float(row[yi])
        # Group before splitting. Replicates at a given x may not straddle the boundary.
        ordinal = groups.setdefault(predictor, len(groups) + 1)
        target = validation if ordinal % 5 == 0 else training
        target.append((n, predictor, observed))
    if len(groups) < 5:
        raise Diagnostic("E031", detail="distinct_x")
    return training, validation


def _check_domain(domain, values):
    if ((domain == "nonzero" and 0 in values)
            or (domain == "positive" and min(values) <= 0)
            or (domain == "nonnegative" and min(values) < 0)):
        raise Diagnostic("E051", detail=domain)


def _formula(family, x, y, training):
    # Only two row labels and numeric literals can enter the preview. No input expression is accepted.
    used = {normalize("NFC", x), normalize("NFC", y)}
    names = [f"p{i}" for i in range(1, 6) if f"p{i}" not in used]
    a, b, c = names[:3]
    template = _FAMILIES[family][1]
    formula = template.format(a=a, b=b, c=c, x=f"`{x}`")
    declared = ", ".join(names[:3 if family == "quadratic" else 2])
    lines = [f"real {declared}", f"fit `{y}` = {formula}", f"table (`{x}`, `{y}`) ["]
    lines.extend(f"  {u!r} {v!r}" for _, u, v in training)
    return formula, "\n".join([*lines, "]", ""])


def _predict(model, parameters, xs, budget):
    # Analysis accepts x and a fixed vector only. No validation response goes to the model.
    work = budget.analysis
    available = work.limit - work.used
    if available <= 0:
        raise RunStopped("analysis_limit")
    try:
        output = analysis.analyze(model, {"kind": "predict", "x": xs, "parameters": parameters},
                                  cancel=budget.cancel, limit=available)
    except (Diagnostic, RunStopped) as exc:
        work.used += getattr(exc, "analysis_count", 0)
        raise
    work.used += output["analysis_count"]
    return output


def _score(prepared, point, training, validation, budget):
    held_x = [x for _, x, _ in validation]
    held_y = [y for _, _, y in validation]
    report = _predict(prepared.model, point["parameters"], held_x, budget)
    predictions = [s["predictions"][0] for s in report["samples"]]
    residuals = [p - y for p, y in zip(predictions, held_y, strict=True)]
    scale = math.sqrt(len(residuals))
    validation_rmse = math.hypot(*(r / scale for r in residuals))
    if not math.isfinite(validation_rmse) or not math.isfinite(point["rmse"]):
        raise Diagnostic("E056", detail="rmse")
    outside = [row[0] for row, sample in zip(validation, report["samples"], strict=True)
               if sample["extrapolated"]]
    return dict(parameters=dict(zip(prepared.model.parameter_names, point["parameters"], strict=True)),
                complexity=len(point["parameters"]), train_rmse=point["rmse"],
                validation_rmse=validation_rmse, x_range=report["range"], extrapolation_rows=outside,
                train_rows=[n for n, _, _ in training], validation_rows=[n for n, _, _ in validation],
                train_curve=dict(x=[x for _, x, _ in training], observed=list(point["observed"]),
                                 predicted=list(point["predictions"])),
                validation_curve=dict(x=held_x, observed=held_y, predicted=predictions))


def _rank(rows):
    # Anchor each tolerance band at its smallest error, avoiding a non-transitive comparator.
    pending = sorted(rows, key=lambda row: row["validation_rmse"])
    ordered = []
    while pending:
        low = pending[0]["validation_rmse"]
        tied = [r for r in pending if r["validation_rmse"] - low <= 1e-12 + 1e-10*r["validation_rmse"]]
        ordered.extend(sorted(tied, key=lambda r: (r["complexity"], list(_FAMILIES).index(r["family"]))))
        pending = pending[len(tied):]
    return ordered


def _compare(table, x, y, max_fe, seed, cancel):
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise Diagnostic("E052", detail="seed")
    if type(max_fe) is not int or max_fe <= 0:
        raise Diagnostic("E052", detail="max_fe")
    if max_fe > MAX_FE:
        raise Diagnostic("E053", detail="max_fe")
    if cancel is not None and not callable(getattr(cancel, "is_set", None)):
        raise Diagnostic("E052", detail="cancel")
    training, validation = _split(table, x, y)
    budget = execution.Budget(max_fe, cancel)
    candidates, failures = [], []
    stopped = None
    for family, (domain, _) in _FAMILIES.items():
        before, previous = budget.used, budget.analysis.used
        row = dict(family=family, domain=domain)
        stage = "skipped"
        try:
            if stopped:
                raise RunStopped(stopped)
            budget.check()
            stage = "training"
            _check_domain(domain, [p[1] for p in training])
            formula, source = _formula(family, x, y, training)
            model = language.parse(source)
            prepared = execution.prepare(model, max_fe=budget.remaining, seed=seed)
            row.update(algorithm=prepared.method.algorithm, plan_id=prepared.plan_id,
                       train_max_fe=prepared.plan["max_fe"])
            result = execution.execute(prepared, budget)
            if result["status"] in ("limit", "cancelled"):
                raise RunStopped(result["status"])
            if result["status"] != "completed" or result["point"] is None:
                row.update(reason=result["reason"], stage=stage)
                failures.append(row)
                continue
            stage = "validation"
            _check_domain(domain, [p[1] for p in validation])
            row.update(_score(prepared, result["point"], training, validation, budget))
            row.update(formula=formula, model_source=source)
            candidates.append(row)
        except (Diagnostic, RunStopped) as issue:
            if isinstance(issue, RunStopped):
                stopped = issue.code
            row.update(reason=issue.code, stage=stage)
            failures.append(row)
        finally:
            row.update(fe=budget.used - before, analysis_count=budget.analysis.used - previous)

    status = stopped or ("failed" if not candidates else "partial" if failures else "completed")
    return dict(version=1, status=status, split="every_fifth_distinct_x", scope="single_input_unweighted",
                x=x, y=y, seed=seed, max_fe=max_fe, fe=budget.used, analysis_count=budget.analysis.used,
                input_digest=fingerprint([x, y, training, validation]),
                train_rows=[n for n, _, _ in training], validation_rows=[n for n, _, _ in validation],
                candidates=_rank(candidates), failures=failures)


def discover(table: Table, x: str, y: str, *, max_fe=256, seed=17, cancel=None) -> dict:
    """Fit registered families on training rows only. Return previews without applying a change."""
    started = perf_counter()
    log.info("discovery start families=%d", len(_FAMILIES))
    try:
        result = _compare(table, x, y, max_fe, seed, cancel)
    except Diagnostic as issue:
        log.debug("discovery rejected code=%s elapsed=%.4f", issue.code, perf_counter()-started)
        raise
    except Exception:
        log.exception("discovery failed elapsed=%.4f", perf_counter()-started)
        raise
    log.info("discovery end status=%s candidates=%d failures=%d fe=%d analysis=%d elapsed=%.4f",
             result["status"], len(result["candidates"]), len(result["failures"]),
             result["fe"], result["analysis_count"], perf_counter()-started)
    return result
