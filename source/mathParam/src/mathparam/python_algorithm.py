"""Explicit, trusted Python optimizers. The host alone evaluates and charges the model."""
from dataclasses import replace
from hashlib import sha256
import json
from math import isfinite
from time import monotonic

from .logging_api import get_logger
from .model import Diagnostic, InvalidTrial, RunStopped, fingerprint
from .python_process import _Run, MAX_FRAME
from .solvers import Outcome

log = get_logger(__name__)


def _invalid():
    return Diagnostic("E052", detail="custom_invalid")


def _checked_point(row, limits):
    if type(row) is not list or len(row) != len(limits):
        raise _invalid()
    for value, (lo, hi) in zip(row, limits, strict=True):
        if (type(value) not in (float, int) or (type(value) is int and abs(value) > 2**53)
                or not isfinite(value) or (lo is not None and value < lo)
                or (hi is not None and value > hi)):
            raise _invalid()
    return tuple(map(float, row))


def _message(raw):
    def pairs(entries):
        if len(entries) != len(dict(entries)):
            raise _invalid()
        return dict(entries)
    try:
        from .documents import _finite_decimal
        packet = json.loads(raw, object_pairs_hook=pairs, parse_float=_finite_decimal)
    except (ValueError, RecursionError):
        raise _invalid() from None
    if type(packet) is not dict:
        raise _invalid()
    return packet


class _Algorithm(_Run):
    def solve(self, model, method, evaluate, *, max_fe, seed):
        limits = [(p.lower, p.upper) for p in model.expanded_parameters]
        direction = -1 if model.task == "maximize" else 1
        config = dict(mode="algorithm", names=model.parameter_names, task=model.task,
                      bounds=limits, x0=method.initial, max_fe=max_fe, seed=seed)
        # Stored snapshots let the user choose an earlier candidate at zero extra FE.
        points = {}
        count = 0
        invalid = 0
        chosen = best = None
        success = False
        finished = False
        try:
            with self.process(config) as child:
                while True:
                    self.poll()
                    raw = child.stdout.readline(MAX_FRAME + 1)
                    self.poll()
                    if not raw:
                        break
                    if len(raw) > MAX_FRAME or not raw.endswith(b"\n") or finished:
                        raise _invalid()
                    packet = _message(raw)
                    if packet.keys() == {"done", "success"}:
                        if type(packet["success"]) is not bool:
                            raise _invalid()
                        candidate = packet["done"]
                        if candidate is None:
                            chosen = best
                        else:
                            chosen = points.get(_checked_point(candidate, limits))
                        # Returning None after only rejected trials means there is no
                        # valid candidate, not an unmeasured successful result.
                        if chosen is None and not (candidate is None and invalid and count == invalid):
                            raise _invalid()
                        success = packet["success"] and chosen is not None
                        finished = True
                        child.stdin.close()
                        continue
                    if packet.keys() != {"points"}:
                        raise _invalid()
                    rows = packet["points"]
                    if type(rows) is not list or not 1 <= len(rows) <= 256 or len(rows)*len(limits) > 4096:
                        raise _invalid()
                    queries = [_checked_point(x, limits) for x in rows]
                    costs = []
                    self.result.frames += 1
                    for key in queries:
                        self.poll()
                        try:
                            item = evaluate(key)
                        except InvalidTrial:
                            # JSON null distinguishes rejection from a genuine
                            # float64 maximum on both sides of the bridge.
                            count += 1
                            invalid += 1
                            costs.append(None)
                            continue
                        count += 1
                        if not item.feasible:
                            raise _invalid()
                        points.setdefault(key, item)
                        costs.append(direction * item.objective)
                        if best is None or direction*item.objective < direction*best.objective:
                            best = item
                    child.stdin.write((json.dumps(costs, allow_nan=False)+"\n").encode("ascii"))
                    child.stdin.flush()
        except (OSError, BrokenPipeError):
            self.poll()
            log.exception("Python optimizer pipe failed")
            raise Diagnostic("E057", detail="script_error") from None
        self.poll()
        if self.result.returncode != 0 or not finished:
            raise Diagnostic("E057", detail="script_error")
        return Outcome(chosen, success, "completed" if success else "not_converged", nfev=count)


def run_algorithm(env, source, *, trusted, payload, confirmed, timeout=60, cancel=None, progress=None,
                  disabled_toolboxes=()):
    """Run via a Python workspace action only, never via a JSON field or model keyword."""
    from .execution import Budget, execute
    from ._service import _check_blocks, _options
    started = monotonic()
    runner = _Algorithm(env, source, trusted, timeout, cancel, progress)
    if type(payload) is not dict or "action" in payload or "confirm" in payload or "analysis" in payload:
        raise Diagnostic("E052", detail="custom_input")
    data = dict(payload, action="check")
    max_fe, seed = _options(data)
    from .toolbox import list_toolboxes
    list_toolboxes(disabled=disabled_toolboxes)
    rows, tasks, signature = _check_blocks(data, max_fe, seed, tuple(disabled_toolboxes))
    if any(row.get("diagnostic", {}).get("detail") == "toolbox_disabled" for row in rows):
        raise Diagnostic("E050", detail="toolbox_disabled")
    if type(confirmed) is not str or confirmed != signature:
        raise Diagnostic("E041", detail="custom_input")
    if len(rows) != 1 or len(tasks) != 1:
        raise Diagnostic("E050", detail="single_block")
    row = rows[0]
    normal = tasks[row["index"]]
    model = normal.model
    if (model.task not in ("fit", "minimize", "maximize") or model.constraints or model.dynamics or
            model.strategy.stages or model.sweeps or not model.parameters or len(model.expanded_parameters) > 256 or
            any(p.kind != "real" or p.binding != "global" for p in model.parameters)):
        raise Diagnostic("E050", detail="continuous_only")
    plan = {**normal.plan, "algorithm": "python.optimize", "script_sha256": runner.result.sha256,
            "checked_plan_id": normal.plan_id}
    method = replace(normal.method, algorithm="python.optimize", oscillation=None)
    evaluator = normal.evaluator
    if normal.method.oscillation:
        # The accelerator's auxiliary terms have no role in the user's cost callback.
        from .evaluation import Evaluator
        evaluator = Evaluator(model)
    prepared = replace(normal, method=method, plan=plan, evaluator=evaluator,
                       plan_id=fingerprint({"model": model.fingerprint, "plan": plan}))
    budget = Budget(plan["max_fe"], cancel)
    log.info("custom optimizer start dimensions=%d budget=%d", len(model.parameters), budget.limit)
    row.update(prepared.preview())
    row.update(execute(prepared, budget, progress, trace=data.get("trace", False), _adapter=runner.solve))
    for field in ("diagnostic", "first_numeric_error"):
        if field in row:
            for key in ("line", "end_line"):
                row[field][key] += row["line"] - 1
    report = dict(version=1, action="run", source_sha256=sha256(data["source"].encode("utf-8")).hexdigest(),
                  ok=row["status"]=="completed", status=row["status"], fe=budget.used,
                  seed=plan["seed"], max_fe=budget.limit, blocks=[row], analysis_count=0, rhs_count=0)
    if "diagnostic" in row:
        report["diagnostic"] = row["diagnostic"]
    runner.result.model_result = json.loads(json.dumps(report, allow_nan=False))
    runner.result.status = row["status"]
    log.info("custom optimizer end status=%s fe=%d frames=%d elapsed=%.4f",
             row["status"], budget.used, runner.result.frames, monotonic()-started)
    return runner.result
