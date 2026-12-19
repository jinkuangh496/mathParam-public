"""Internal metered model service. Desktop and developer adapters authorize their own operations."""
import json
from hashlib import sha256
from time import perf_counter
from contextlib import nullcontext

from . import ADAPTIVE_FE, DEFAULT_FE, DEFAULT_SEED
from .language import book_blocks, parse_expression, split_blocks
from .logging_api import get_logger
from .method_ids import method_id
from .model import Diagnostic, Model, RunStopped, fingerprint

log = get_logger(__name__)
VERSION = 1
MAX_TEXT = 2_000_000
_ALLOWED = {"version", "action", "source", "mode", "max_fe", "seed", "confirm", "missing", "method",
            "block", "trace", "max_rhs", "max_analysis", "restart", "analysis", "base_dir", "probe", "trial_at"}


def rejection(issue):
    return dict(version=VERSION, ok=False, status="rejected", fe=0, diagnostic=issue.as_dict(), blocks=[])


def _options(data):
    if type(data) is not dict or data.keys() - _ALLOWED:
        raise Diagnostic("E052")
    if type(data.get("version")) is not int or data["version"] != VERSION:
        raise Diagnostic("E035")
    if data.get("action") not in ("check", "run", "analyze"):
        raise Diagnostic("E052", detail="action")
    if ("probe" in data and (data["probe"] not in ("once", "step") or data["action"] == "analyze")
            or "trial_at" in data and ("probe" not in data or type(data["trial_at"]) is not list)):
        raise Diagnostic("E052", detail="probe")
    if (data["action"] == "analyze") != ("analysis" in data):
        raise Diagnostic("E052", detail="analysis")
    if type(data.get("source")) is not str:
        raise Diagnostic("E052", detail="source")
    if "base_dir" in data:
        d = data["base_dir"]
        if type(d) is not str or not d or len(d)>2048 or d.startswith(("\\\\","//")) or "\0" in d:
            raise Diagnostic("E035",detail="path")
    if len(data["source"]) > MAX_TEXT:
        raise Diagnostic("E053")
    if data.get("mode", "script") not in ("script", "expression"):
        raise Diagnostic("E052", detail="mode")
    if data.get("missing", "error") not in ("error", "drop_row", "mask_response"):
        raise Diagnostic("E052", detail="missing")
    if type(data.get("trace", False)) is not bool:
        raise Diagnostic("E052", detail="trace")
    if "block" in data and (type(data["block"]) is not int or data["block"] < 1):
        raise Diagnostic("E060")
    if "confirm" in data and type(data["confirm"]) is not str:
        raise Diagnostic("E052", detail="confirm")
    if "method" in data and (type(data["method"]) is not str or not data["method"]):
        raise Diagnostic("E052", detail="method")
    seed = data.get("seed", DEFAULT_SEED)
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise Diagnostic("E052", detail="seed")
    for key in ("max_rhs", "max_analysis"):
        if key in data and (type(data[key]) is not int or not 0 < data[key] < 2**53):
            raise Diagnostic("E052", detail=key)
    from .execution import positive_limit
    return positive_limit(data.get("max_fe", DEFAULT_FE)), seed


def _reject_block(row, issue):
    row.update(status="rejected", diagnostic=issue.as_dict(row["line"] - 1), reason=issue.code)


def _check_blocks(data, max_fe, seed, disabled_toolboxes, *, desktop_selection=False):
    from .execution import positive_limit, prepare, with_start
    from .ode_input import compile_model
    from .solvers.advanced import ADVANCED
    from .strategy import METHODS, compatible_methods
    source = data["source"]
    expression = data.get("mode") == "expression"
    select = book_blocks if "block" in data else split_blocks
    blocks = ((1, source),) if expression else select(source)
    if data.get("block", 1) > len(blocks):
        raise Diagnostic("E060")
    if "block" not in data and len(blocks) != 1 and any(k in data for k in ("restart", "analysis", "probe")):
        raise Diagnostic("E052", detail="single_block")
    rows, prepared, signatures = [], {}, []
    for i, (line, text) in enumerate(blocks, 1):
        if "block" in data and i != data["block"]:
            continue
        row = dict(index=i, line=line, status="ready", fe=0)
        rows.append(row)
        expanded = None
        omitted = ()
        try:
            if expression:
                model = Model("calculate", (), objective=parse_expression(text, phase="P7"))
            else:
                from .tablefile import expand_tables
                expanded = expand_tables(text, data.get("base_dir"))
                if expanded.files:
                    row["table_files"] = [dict(item, line=item["line"]+line-1) for item in expanded.files]
                model = compile_model(expanded.source, missing=data.get("missing", "error"),
                                      disabled_toolboxes=disabled_toolboxes, base_dir=data.get("base_dir"))
                from .data_blocks import locate_tables
                model = locate_tables(model,line,expanded.lines)
                if model.prediction:
                    from .prediction_binding import active_tables
                    model, omitted = active_tables(model)
            row.update(task=model.task, title=model.title, parameter_names=model.parameter_names,
                       inferred=model.inferred, columns=model.columns, rows=len(model.rows))
            if data["action"] == "check":
                row["available_methods"] = compatible_methods(model)
            tuning = model.strategy
            requested = tuning.max_fe or (sum(stage[1] for stage in tuning.stages) or max_fe)
            shared = len(blocks) > 1 and "block" not in data
            # The implicit shared budget is known only after all blocks have
            # been checked. The provisional DEFAULT_FE must not cap a tuned
            # block. execute() limits each block to the actual remaining FE.
            limit = min(max_fe, requested) if "max_fe" in data else positive_limit(requested)
            override = method_id(data.get("method","auto"))
            # A toolbar selection persists when navigating a book. A calculator
            # block has no search variables. Resolve this block independently,
            # leaving strict SDK requests and explicit script settings intact.
            if (desktop_selection and override in METHODS and model.task in ("calculate", "simulation")
                    and not model.expanded_parameters and not tuning.method and not tuning.stages):
                row["method_fallback"] = dict(code="E050", requested=override, selected="direct",
                                              line=line, column=1)
                log.info("direct calculation block=%d selected=%s reason=E050", i, override)
                override = "auto"
            selected = tuning.method if override == "auto" else override
            if shared and "max_fe" not in data and selected == "mpde":
                limit = positive_limit(tuning.max_fe or ADAPTIVE_FE)
            model_seed = seed if "seed" in data or tuning.seed is None else tuning.seed
            plan = prepare(model, limit, model_seed,
                           requested=None if override == "auto" else override,
                           auto_budget=((not shared or selected in ADVANCED) and "max_fe" not in data
                                        and tuning.max_fe is None and not tuning.stages),
                           max_rhs=min(data.get("max_rhs", 200_000 if shared else tuning.max_rhs or 200_000),
                                       tuning.max_rhs or 1_000_000),
                           max_analysis=min(data.get("max_analysis", 20_000 if shared else tuning.max_analysis or 20_000),
                                            tuning.max_analysis or 100_000))
            if "restart" in data:
                plan = with_start(plan, data["restart"])
            row.update(plan.preview())
            if omitted:
                row["prediction"]["omitted"] = omitted
            constants = {name: expr.value for name, expr in model.definitions if expr.op == "number"}
            if constants:
                row["memory_constants"] = constants
            if model.presentation:
                from .presentation import preview
                preview(row, model, show=data["action"] == "check")
            if "probe" in data:
                if not model.prediction or data["probe"] == "step" and not row["prediction"]["step_scale"]:
                    raise Diagnostic("E050", detail="step_scale" if data["probe"] == "step" else "predict")
                row["requested_probe"] = data["probe"]
            prepared[i] = plan
            signatures.append((i,plan.plan_id,expanded.files) if expanded and expanded.files else (i,plan.plan_id))
        except Diagnostic as issue:
            if expanded and expanded.lines:
                from .tablefile import original_issue
                issue = original_issue(issue, expanded.lines)
            _reject_block(row, issue)
            signatures.append((i, "error", issue.code, sha256(text.encode()).hexdigest()))
    return rows, prepared, fingerprint({"version": VERSION, "blocks": signatures})


def _request(data, cancel, emit, ledgers, disabled_toolboxes, desktop_run, trust_python, debug,
             desktop_selection=False):
    max_fe, seed = _options(data)
    from .execution import Budget, execute
    action = data["action"]
    try:
        source_hash = sha256(data["source"].encode("utf-8")).hexdigest()
    except UnicodeEncodeError:
        raise Diagnostic("E001") from None
    emit("checking")
    rows, plans, confirmation = _check_blocks(data, max_fe, seed, disabled_toolboxes,
                                             desktop_selection=desktop_selection)
    from .prediction_binding import authorization
    digest = authorization(plans, confirmation, data)
    if desktop_run is not None and action == "run" and "confirm" not in data:
        # The explicit desktop Run command accepts this exact in-memory plan.
        # No second parse, second external-file read, or change to the SDK protocol.
        data = dict(data, confirm=confirmation)
    if len(rows) == len(plans) == 1:
        max_fe = rows[0]["plan"]["max_fe"]
        seed = rows[0]["plan"]["seed"]
    elif "max_fe" not in data and any("adaptive" in task.plan for task in plans.values()):
        max_fe = ADAPTIVE_FE
    emit("ready" if plans else "invalid", fe=0)
    active = rows[0]["plan"] if len(rows) == len(plans) == 1 else {}
    budget = Budget(max_fe, cancel, max_rhs=active.get("max_rhs", data.get("max_rhs", 200_000)),
                    max_analysis=min(active.get("max_analysis", data.get("max_analysis", 20_000)), 100_000))
    ledgers.append(budget)
    if desktop_run is not None:
        desktop_run.limit = max_fe
    stale = "confirm" in data and data["confirm"] != confirmation
    if action in ("run", "analyze"):
        for row in rows:
            index = row["index"]
            if index not in plans:
                continue
            if stale:
                _reject_block(row, Diagnostic("E041"))
            elif row["requires_confirmation"] and "confirm" not in data:
                _reject_block(row, Diagnostic("E040"))
            elif plans[index].model.prediction and (not digest or trust_python != digest):
                issue = "E040" if trust_python is None else "E041"
                _reject_block(row, Diagnostic(issue, detail="trust_python"))
                log.warning("prediction declined block=%d reason=%s", index, issue)
        for row in rows:
            if row["status"] != "ready":
                continue
            index = row["index"]
            emit("running", block=index, fe=budget.used)
            if action == "analyze":
                from .analysis import analyze as analyze_point
                try:
                    if isinstance(data["analysis"], dict) and data["analysis"].get("kind") == "parameter_sensitivity":
                        from .presentation import manual
                        output = manual(plans[index], data["analysis"], budget.analysis,
                                        lambda n: emit("analysis", block=index, analysis_count=n, fe=0))
                    else:
                        host = {"allow_prediction": True} if plans[index].model.prediction else {}
                        output = analyze_point(plans[index].model, data["analysis"], cancel=cancel,
                                               limit=budget.analysis.limit, **host)
                    row.update(status="completed", analysis_result=output)
                    budget.analysis.used = output["analysis_count"]
                except (Diagnostic, RunStopped) as exc:
                    budget.analysis.used = getattr(exc, "analysis_count", 0)
                    if isinstance(exc, RunStopped):
                        row.update(status=exc.code, reason=exc.code)
                    else:
                        _reject_block(row, exc)
                row["analysis_count"] = budget.analysis.used
                continue

            fe_trace = []
            plot_fe = any(s["kind"]=="historyplot" and s.get("x","generation").lower()=="fe"
                          for s in plans[index].model.presentation)

            def progress(used, best):
                if plot_fe and best is not None and best.feasible and best.objective is not None:
                    if len(fe_trace) >= 512:
                        del fe_trace[1::2]
                    fe_trace.append(dict(fe=used, objective=best.objective,
                                         parameters=list(best.parameters), stage="evaluation"))
                if desktop_run is not None:
                    desktop_run.offer(row, budget.used, used, best)
                    return
                emit("progress", block=index, fe=budget.used, block_fe=used,
                     objective=best.objective if best is not None and row["task"] != "feasible" else None,
                     feasible=best is not None and best.feasible)

            if desktop_run is not None:
                desktop_run.begin_case(None)
                progress.begin_case = desktop_run.begin_case
            predictor = plans[index].evaluator.predictor
            if debug is not None:
                if predictor is None or data.get("probe") != "once":
                    _reject_block(row, Diagnostic("E050", detail="python_debug"))
                    continue
                debug.bind(predictor.spec.sources)
            from .generation_history import capture
            model = plans[index].model
            charts = model.presentation
            with (predictor.authorized(cancel, debug) if predictor else nullcontext(),
                  capture() if any(d["kind"] == "historyplot" for d in charts) else nullcontext() as history):
                result = execute(plans[index], budget, progress, trace=data.get("trace", False),
                                 probe=data.get("probe"), trial_at=data.get("trial_at"))
                if charts:
                    from .presentation import finish
                    finish(row, result, plans[index], budget.analysis, history or fe_trace, data.get("probe"),
                           lambda n: emit("analysis", block=index, analysis_count=n, fe=budget.used))
            for record in (result, *result.get("scan", ())):
                for field in ("diagnostic", "first_numeric_error"):
                    issue = record.get(field)
                    if issue and not (predictor and issue["detail"].startswith(("prediction_", "python_"))):
                        for key in ("line", "end_line"):
                            issue[key] += row["line"] - 1
            row.update(result)
    statuses = {row["status"] for row in rows}
    if len(statuses) == 1:
        status = next(iter(statuses))
    elif "cancelled" in statuses:
        status = "cancelled"
    else:
        status = "partial"
    ok = status == ("ready" if action == "check" else "completed")
    response = dict(version=VERSION, action=action, ok=ok, status=status, source_sha256=source_hash,
                    seed=seed, max_fe=max_fe, fe=budget.used, blocks=rows,
                    rhs_count=budget.analysis.rhs.used, analysis_count=budget.analysis.used,
                    requires_confirmation=any(r.get("requires_confirmation", False) for r in rows))
    if plans:
        response["confirm"] = confirmation
    if digest:
        response["python_digest"] = digest
        response["requires_python"] = True
    for row in rows:
        if "diagnostic" in row:
            response["diagnostic"] = row["diagnostic"]
            break
    return response


def request(payload, *, cancel=None, notify=None, disabled_toolboxes=(), desktop_run=None, trust_python=None,
            debug=None, desktop_selection=False, output_dir=None, output_language="zh_CN",
            allow_absolute_output=False):
    """Submit JSON values. Optional trusted host hooks never come from the payload."""
    started = perf_counter()
    serial = 0
    ledgers = []
    log.info("model request start")

    def emit(kind, **fields):
        nonlocal serial
        serial += 1
        if notify is not None:
            try:
                notify({"seq": serial, "event": kind, **fields})
            except Exception:
                log.exception("observer failed event=%s", kind)

    try:
        from .toolbox import list_toolboxes
        list_toolboxes(disabled=disabled_toolboxes)
        if trust_python is not None and type(trust_python) is not str:
            raise Diagnostic("E052", detail="trust_python")
        result = _request(payload, cancel, emit, ledgers, tuple(disabled_toolboxes), desktop_run,
                          trust_python, debug, desktop_selection)
        # Do not return aliases to internal objects or non-finite tokens.
        result = json.loads(json.dumps(result, ensure_ascii=False, allow_nan=False))
        if (payload["action"] == "run" and not payload.get("probe") and debug is None
                and any(row.get("presentation") for row in result["blocks"])):
            from .output_commands import export_run
            export_run(result, payload["source"], output_dir, output_language,
                       allow_absolute=allow_absolute_output)
    except Diagnostic as issue:
        result = rejection(issue)
    except Exception:
        log.exception("request failed")
        result = rejection(Diagnostic("E057"))
        result["status"] = "failed"
    if ledgers:
        ledger = ledgers[0]
        result.update(fe=ledger.used, analysis_count=ledger.analysis.used, rhs_count=ledger.analysis.rhs.used)
    emit("terminal", status=result["status"], fe=result["fe"])
    log.info("model request end status=%s fe=%d elapsed=%.6f", result["status"], result["fe"],
             perf_counter() - started)
    return result


def experiment(payload, *, cancel=None, notify=None, disabled_toolboxes=()):
    """Explicit experiment channel. A normal request never launches a group of solves."""
    from .experiments import _request as compare
    return compare(payload, cancel=cancel, notify=notify, disabled_toolboxes=disabled_toolboxes)


def group_fit(payload, *, cancel=None, notify=None, disabled_toolboxes=()):
    """Independently fit groups of a single table with one total FE ledger."""
    from .group_fits import _request as fit_groups
    return fit_groups(payload, cancel=cancel, notify=notify, disabled_toolboxes=disabled_toolboxes)


def restart_from(block):
    if block.get("status") != "completed" or not block.get("point"):
        raise Diagnostic("E055", detail="restart")
    return dict(model=block["fingerprint"], plan=block["plan"].get("restart_of", block["plan_id"]),
                names=list(block["parameter_names"]), point=list(block["point"]["parameters"]))
