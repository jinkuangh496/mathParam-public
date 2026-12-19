"""Explicit, reproducible trials through the same checked model SDK as the desktop."""
from dataclasses import replace
from hashlib import sha256
import json
from time import perf_counter

from . import ADAPTIVE_FE, DEFAULT_FE, DEFAULT_SEED, _service as sdk
from .language import book_blocks
from .logging_api import get_logger
from .method_ids import method_id
from .model import Diagnostic, RunStopped, fingerprint
from .toolbox import list_toolboxes


log = get_logger(__name__)
VERSION = 1
MAX_REPEATS = 32
MAX_TRIALS = 64
_ALLOWED = {"version", "action", "source", "block", "methods", "repeats", "seed", "max_fe",
            "total_fe", "trace", "missing", "confirm", "base_dir"}
_RANKED = {"fit", "minimize", "maximize"}
_STATIC = _RANKED | {"solve", "feasible"}


def _poll(cancel):
    if cancel is not None and cancel.is_set():
        raise RunStopped("cancelled")


def _external_input(source, block=None, base_dir=None):
    """Bind the selected external inputs once per request and freeze every trial's native text."""
    if type(source) is not str:
        raise Diagnostic("E052", detail="source_or_missing")
    if len(source) > sdk.MAX_TEXT:
        raise Diagnostic("E053", detail="source")
    if base_dir is not None and (type(base_dir) is not str or not base_dir.strip()):
        raise Diagnostic("E052", detail="base_dir")
    if "tablefile" not in source.lower() and "文件表" not in source:
        if base_dir is not None:
            raise Diagnostic("E052", detail="base_dir")
        return source, None
    from .tablefile import expand_tables, has_tables
    blocks = book_blocks(source)
    if block is None:
        if len(blocks) != 1:
            raise Diagnostic("E052", detail="single_block")
        block = 1
    if type(block) is not int or not 1 <= block <= len(blocks):
        raise Diagnostic("E060")
    first, text = blocks[block-1]
    if not has_tables(text):
        if base_dir is not None and not has_tables(source):
            raise Diagnostic("E052", detail="base_dir")
        return source, None
    try:
        frozen = expand_tables(text, base_dir=base_dir)
    except Diagnostic as exc:
        def move(span):
            return replace(span, line=span.line+first-1, end_line=span.end_line+first-1)
        raise Diagnostic(exc.code, move(exc.span), exc.detail,
                         related=move(exc.related) if exc.related else None) from exc
    native = frozen.source
    if block < len(blocks) and not native.endswith(("\n", "\r")):
        native += "\n"
    expanded = "".join(native if i == block else part for i, (_, part) in enumerate(blocks, 1))
    if len(expanded) > sdk.MAX_TEXT:
        raise Diagnostic("E053", detail="source")
    files = [dict(item, line=item["line"]+first-1) for item in frozen.files]
    try:
        raw_hash = sha256(source.encode("utf-8")).hexdigest()
    except UnicodeEncodeError:
        raise Diagnostic("E001") from None
    return expanded, dict(source_sha256=raw_hash, table_files=files,
                           first_line=first, lines=frozen.lines)


def _origin(line, external):
    if not external:
        return line
    index = line-external["first_line"]
    if 0 <= index < len(external["lines"]):
        return external["lines"][index]+external["first_line"]-1
    return line


def _model(source, block, missing, disabled):
    from .ode_input import compile_model
    if type(source) is not str or type(missing) is not str or missing not in ("error", "drop_row", "mask_response"):
        raise Diagnostic("E052", detail="source_or_missing")
    if len(source) > sdk.MAX_TEXT:
        raise Diagnostic("E053", detail="source")
    try:
        encoded = source.encode("utf-8")
    except UnicodeEncodeError:
        raise Diagnostic("E001") from None
    blocks = book_blocks(source)
    if block is None:
        if len(blocks) != 1:
            raise Diagnostic("E052", detail="single_block")
        block = 1
    if type(block) is not int or not 1 <= block <= len(blocks):
        raise Diagnostic("E060")
    line, text = blocks[block-1]
    try:
        model = compile_model(text, missing=missing, disabled_toolboxes=disabled)
    except Diagnostic as exc:
        def shift(span):
            return replace(span, line=span.line + line-1, end_line=span.end_line + line-1)
        raise Diagnostic(exc.code, shift(exc.span), exc.detail,
                         related=shift(exc.related) if exc.related else None) from exc
    if model.task not in _STATIC or model.dynamics is not None or model.sweeps:
        raise Diagnostic("E050", detail="static_experiment")
    return model, block, encoded


def available_methods(source, *, block=None, missing="error", seed=DEFAULT_SEED, disabled_toolboxes=(), base_dir=None):
    """Filter the registered choices after one bind. No objective probes or automatic run."""
    list_toolboxes(disabled=disabled_toolboxes)
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise Diagnostic("E052", detail="seed")
    source, _ = _external_input(source, block, base_dir)
    model, _, _ = _model(source, block, missing, disabled_toolboxes)
    return _methods_for(model, seed)


def _methods_for(model, seed):
    from . import solvers
    from .strategy import METHODS, resolve
    choices = {}
    for name in ("auto", *METHODS):
        try:
            base = solvers.prepare(model, requested=None if name == "auto" else name)
            method, stages = resolve(model, base, seed, requested=None if name == "auto" else name)
        except Diagnostic as issue:
            if issue.code not in ("E050", "E053"):
                raise
            continue
        choices[name] = "chain" if stages else method.algorithm
    return choices


def _options(payload):
    from .execution import positive_limit
    from .strategy import METHODS
    if type(payload) is not dict or any(type(k) is not str for k in payload) or payload.keys() - _ALLOWED:
        raise Diagnostic("E052", detail="experiment")
    if type(payload.get("version")) is not int or payload["version"] != VERSION:
        raise Diagnostic("E035")
    if type(payload.get("action")) is not str or payload["action"] not in ("check", "run"):
        raise Diagnostic("E052", detail="action")
    methods = payload.get("methods")
    if (type(methods) is not list or not methods or len(methods) > len(METHODS)+1 or
            any(type(m) is not str or not m for m in methods) or len(set(methods)) != len(methods)):
        raise Diagnostic("E052", detail="methods")
    methods = [method_id(name) for name in methods]
    if len(set(methods)) != len(methods):
        raise Diagnostic("E052", detail="methods")
    if any(m != "auto" and m not in METHODS for m in methods):
        raise Diagnostic("E050", detail="algorithm")
    repeats = payload.get("repeats", 1)
    if type(repeats) is not int or repeats < 1:
        raise Diagnostic("E052", detail="repeats")
    if repeats > MAX_REPEATS or repeats * len(methods) > MAX_TRIALS:
        raise Diagnostic("E053", detail="trials")
    if "seed" in payload and (type(payload["seed"]) is not int or not 0 <= payload["seed"] < 2**32):
        raise Diagnostic("E052", detail="seed")
    if "block" in payload and (type(payload["block"]) is not int or payload["block"] < 1):
        raise Diagnostic("E060")
    if type(payload.get("trace", False)) is not bool:
        raise Diagnostic("E052", detail="trace")
    if "confirm" in payload and type(payload["confirm"]) is not str:
        raise Diagnostic("E052", detail="confirm")
    if "base_dir" in payload and (type(payload["base_dir"]) is not str or not payload["base_dir"].strip()):
        raise Diagnostic("E052", detail="base_dir")
    # A script can select the adaptive method through "auto". Resolve omitted limits
    # only after binding the selected block, without parsing the source twice.
    limit = positive_limit(payload["max_fe"]) if "max_fe" in payload else None
    try:
        total = positive_limit(payload["total_fe"]) if "total_fe" in payload else None
    except Diagnostic as exc:
        raise Diagnostic("E052", detail="total_fe") from exc
    return {**payload, "methods": list(methods), "repeats": repeats, "max_fe": limit, "total_fe": total,
            "trace": payload.get("trace", False), "missing": payload.get("missing", "error")}


def _trial_limits(data, policy, count):
    from .solvers.advanced import ADVANCED

    selected = {policy.method if m == "auto" else m for m in data["methods"]}
    if "mpde" in selected:
        default = ADAPTIVE_FE
    elif selected.intersection(ADVANCED):
        default = 8192
    else:
        default = DEFAULT_FE
    per_trial = data["max_fe"] or policy.max_fe or default
    total = data["total_fe"] or per_trial * count
    ceiling = policy.max_fe or sum(stage[1] for stage in policy.stages) or per_trial
    return per_trial, total, min(ceiling, per_trial, total)


def _check_size(model, count, byte_length, limit, total, trace, *, single_root=False):
    # Every trial retains an independently replayable payload and the full SDK response.
    dimensions = len(model.expanded_parameters)
    observations = model.response_cells
    equations = len(model.equations)
    choices = sum(len(p.choices) for p in model.expanded_parameters)
    values = 16*observations + 16*dimensions + 8*len(model.constraints) + 12*equations + choices
    values += sum(len(t.rows)*(len(t.columns)+2) + 25*(1+len(t.fits)) for t in model.data_blocks)
    if model.task == "solve":
        roots = min(limit, 3) if all(p.kind == "real" for p in model.parameters) else limit
        if single_root:
            roots = 1  # The adaptive adapter stops on the first verified root.
        values += roots * (dimensions + 4*equations + 2*len(model.constraints) + 1)
    if byte_length*count > 4*1024*1024 or values*count > 2_000_000:
        raise Diagnostic("E053", detail="experiment_size")
    if trace and min(limit*count, total)*(dimensions + 2*observations + equations + 1) > 500_000:
        raise Diagnostic("E053", detail="trace")


def _preview(data, disabled, cancel):
    from .execution import prepare
    model, block, encoded = _model(data.get("source"), data.get("block"), data["missing"], disabled)
    policy = model.strategy
    seed = data.get("seed", DEFAULT_SEED if policy.seed is None else policy.seed)
    count = data["repeats"]*len(data["methods"])
    per_trial, total, limit = _trial_limits(data, policy, count)
    from .solvers.advanced import ADVANCED
    single = all((policy.method if n == "auto" else n) in ("mpde", *ADVANCED)
                 for n in data["methods"])
    _check_size(model, count, len(encoded), limit, total, data["trace"], single_root=single)
    plans = []
    for repeat in range(1, data["repeats"]+1):
        trial_seed = (seed + repeat - 1) % 2**32
        for name in data["methods"]:
            _poll(cancel)
            prepared = prepare(model, limit, trial_seed, requested=None if name == "auto" else name)
            plan = json.loads(json.dumps(prepared.plan, allow_nan=False))
            plans.append(dict(index=len(plans)+1, repeat=repeat, method=name, algorithm=plan["algorithm"],
                              seed=plan["seed"], max_fe=plan["max_fe"], plan=plan, plan_id=prepared.plan_id))
    checked = dict(version=VERSION, source_sha256=sha256(encoded).hexdigest(), fingerprint=model.fingerprint,
                   task=model.task, title=model.title, block=block, parameter_names=list(model.parameter_names),
                   inferred=list(model.inferred), methods=data["methods"], repeats=data["repeats"], seed=seed,
                   max_fe=per_trial, total_fe=total, trace=data["trace"], missing=data["missing"],
                   plans=plans)
    return checked, None


def replay_options(run):
    """Build fresh check options. Reuse neither an experiment token nor a prior run confirmation."""
    fields = ("source", "block", "method", "max_fe", "seed", "trace", "missing")
    return {key: run["payload"][key] for key in fields}


def attach_result(source, trial, result, base_dir=None):
    """Return a display copy bound to the original file after checking its saved bytes."""
    query = trial["payload"]
    recorded = trial["response"]
    if not result.get("table_files"):
        if query["source"] != source:
            raise Diagnostic("E041", detail="source")
        return recorded
    expanded, info = _external_input(source, query["block"], base_dir)
    if (not info or expanded != query["source"] or result["source_sha256"] != info["source_sha256"]
            or result["table_files"] != info["table_files"]
            or recorded["source_sha256"] != result["expanded_source_sha256"]):
        raise Diagnostic("E041", detail="tablefile")
    row, = recorded["blocks"]
    tables = [dict(t, start_line=_origin(t["start_line"], info),
                   source_lines=[_origin(line,info) for line in t["source_lines"]])
              for t in row["plot_tables"]]
    log.info("trial reattached block=%d external_files=%d", query["block"],len(info["table_files"]))
    # The frozen experiment token is not a confirmation token for the current book.
    live = {k:v for k,v in recorded.items() if k != "confirm"}
    return dict(live, source_sha256=info["source_sha256"],
                blocks=[dict(row, table_files=info["table_files"], plot_tables=tables)])


def _trial_payload(data, result, item, disabled, group):
    # Shrinking the final budget changes the SDK's plan ID and confirmation. Recheck
    # the effective plan, allowing only that previously disclosed reduction.
    cap = min(item["max_fe"], result["total_fe"] - result["fe"])
    source = group["source"] if group is not None else data["source"]
    query = dict(version=sdk.VERSION, action="check", source=source, block=result["block"],
                 method=item["method"], max_fe=cap, seed=item["seed"], trace=data["trace"], missing=data["missing"])
    checked = sdk.request(query, disabled_toolboxes=disabled)
    plan = {**item["plan"], "max_fe": cap}
    expected = fingerprint({"model": item.get("fingerprint", result["fingerprint"]), "plan": plan})
    if (not checked["ok"] or len(checked["blocks"]) != 1
            or checked["blocks"][0]["plan_id"] != expected or checked["blocks"][0]["plan"] != plan):
        raise Diagnostic("E041", detail="trial_plan")
    return {**query, "action": "run", "confirm": checked["confirm"]}, expected


def _summary(result, item, query, response, plan_id):
    block = response["blocks"][0] if response["blocks"] else {}
    completed = response["ok"] and response["status"] == "completed"
    point = block.get("point") if completed else (
        block.get("best_feasible") or block.get("best_candidate") or block.get("point"))
    diagnostic = response.get("diagnostic")
    row = {k: item[k] for k in ("index", "repeat", "method", "algorithm", "seed")}
    if "group" in item:
        row.update(group=item["group"], source_rows=item["source_rows"].copy(), active=item["active"],
                   source_lines=item["source_lines"].copy(), fingerprint=item["fingerprint"])
        if "source_table_rows" in item:
            row["source_table_rows"] = item["source_table_rows"]
    row.update(max_fe=query["max_fe"] if plan_id else 0, plan_id=plan_id,
               fe=response["fe"], status=response["status"],
               reason=block.get("reason") or (diagnostic or {}).get("code") or response["status"],
               converged=completed, feasible=bool(point and point["feasible"]),
               objective=point["objective"] if point else None, parameters=list(point["parameters"]) if point else [],
               nfev=block.get("nfev"), njev=block.get("njev"), scipy_status=block.get("scipy_status"))
    if diagnostic:
        row["diagnostic"] = diagnostic.copy()
        result.setdefault("diagnostic", diagnostic.copy())
    if "group" not in item and result["task"] in _RANKED:
        direction = -1 if result["task"] == "maximize" else 1
        for key, candidate in (("best", point if completed else None), ("best_candidate", block.get("best_feasible"))):
            if not candidate or not candidate["feasible"] or candidate["objective"] is None:
                continue
            score = candidate["objective"]
            if result[key] is None or direction*score < direction*result[key]["objective"]:
                result[key] = dict(row, objective=score, parameters=list(candidate["parameters"]), feasible=True,
                                   converged=completed and candidate["parameters"] == point["parameters"])
    row.update(payload=query, response=response)
    return row


def _run(data, result, disabled, cancel, emit, groups):
    for item in result["plans"]:
        _poll(cancel)
        if result["fe"] >= result["total_fe"]:
            return "limit"
        info = {k: item[k] for k in ("index", "repeat", "method", "algorithm", "seed")}
        group = None if groups is None else groups[item["index"]-1]
        if group is not None:
            info.update(group=item["group"], source_rows=tuple(item["source_rows"]))

        def progress(event):
            if event["event"] == "progress":
                emit("progress", fe=result["fe"] + event["fe"], trial_fe=event["fe"],
                     objective=event["objective"], feasible=event["feasible"], **info)

        started = perf_counter()
        if group is not None and "rejected" in group:
            query, response = group["rejected"]
            plan_id = None
            info["max_fe"] = 0
        else:
            query, plan_id = _trial_payload(data, result, item, disabled, group)
            _poll(cancel)
            info["max_fe"] = query["max_fe"]
            emit("running", fe=result["fe"], **info)
            response = sdk.request(query, cancel=cancel, notify=progress, disabled_toolboxes=disabled)
        result["fe"] += response["fe"]
        row = _summary(result, item, query, response, plan_id)
        result["runs"].append(row)
        emit("trial_end", status=row["status"], trial_fe=row["fe"], fe=result["fe"],
             elapsed_s=perf_counter()-started, **info)
        if row["status"] == "cancelled":
            return "cancelled"
    statuses = {r["status"] for r in result["runs"]}
    if len(statuses) == 1:
        return statuses.pop()
    return "partial" if "completed" in statuses else "failed"


def _workflow(payload, options, preview, *, cancel, notify, disabled_toolboxes):
    """One event stream and FE ledger for repeated methods or independent groups."""
    started = perf_counter()
    result = dict(version=VERSION, ok=False, status="rejected", plans=[], runs=[], fe=0,
                  best=None, best_candidate=None)
    sequence = 0

    def emit(event, **fields):
        nonlocal sequence
        sequence += 1
        if callable(notify):
            try:
                notify(dict(seq=sequence, event=event, **fields))
            except Exception:
                log.exception("experiment observer failed event=%s", event)

    log.info("experiment check start")
    try:
        data = options(payload)
        if ((cancel is not None and not callable(getattr(cancel, "is_set", None)))
                or (notify is not None and not callable(notify))):
            raise Diagnostic("E052", detail="observer")
        result["action"] = data["action"]
        list_toolboxes(disabled=disabled_toolboxes)
        disabled = tuple(sorted(disabled_toolboxes))
        emit("checking", fe=0)
        _poll(cancel)
        source, external = _external_input(data.get("source"), data.get("block"), data.get("base_dir"))
        data.update(source=source, _external=external)
        _poll(cancel)
        try:
            checked, groups = preview(data, disabled, cancel)
        except Diagnostic as issue:
            if external:
                def origin(span):
                    return replace(span, line=_origin(span.line, external),
                                   end_line=_origin(span.end_line, external))
                raise Diagnostic(issue.code, origin(issue.span), issue.detail,
                                 related=origin(issue.related) if issue.related else None) from issue
            raise
        if external:
            checked.update(expanded_source_sha256=checked["source_sha256"],
                           source_sha256=external["source_sha256"], table_files=external["table_files"])
        checked["confirm"] = fingerprint({"experiment": checked, "disabled": disabled, "policy": "remaining-v1"})
        result.update(checked)
        _poll(cancel)
        if not any(item.get("status") != "rejected" for item in checked["plans"]):
            result.update(diagnostic=checked["plans"][0]["diagnostic"])
            result.pop("confirm")
            raise RunStopped("rejected")
        emit("ready", fe=0, count=len(result["plans"]), total_fe=result["total_fe"])
        log.info("experiment prepared trials=%d limit=%d", len(result["plans"]), result["total_fe"])
        if data["action"] == "check":
            result.update(ok=True, status="ready")
        else:
            if "confirm" not in data:
                raise Diagnostic("E040")
            if data["confirm"] != result["confirm"]:
                raise Diagnostic("E041")
            status = _run(data, result, disabled, cancel, emit, groups)
            result.update(status=status, ok=status == "completed")
    except Diagnostic as exc:
        result.update(status="failed" if result["runs"] else "rejected", diagnostic=exc.as_dict())
        log.info("experiment rejected code=%s", exc.code)
    except RunStopped as stop:
        result["status"] = stop.code
    except Exception:
        log.exception("experiment failed trials=%d fe=%d", len(result["runs"]), result["fe"])
        result.update(status="failed", diagnostic=Diagnostic("E057").as_dict())
    elapsed = perf_counter()-started
    emit("terminal", status=result["status"], fe=result["fe"], elapsed_s=elapsed)
    log.info("experiment end status=%s trials=%d fe=%d elapsed_s=%.6f",
             result["status"], len(result["runs"]), result["fe"], elapsed)
    return result


def _request(payload, *, cancel=None, notify=None, disabled_toolboxes=()):
    """Check one selected model or run its confirmed set of independent SDK trials."""
    return _workflow(payload, _options, _preview, cancel=cancel, notify=notify,
                     disabled_toolboxes=disabled_toolboxes)


def request(payload, *, cancel=None, notify=None, disabled_toolboxes=()):
    from .sdk import experiment as submit
    return submit(payload, cancel=cancel, notify=notify, disabled_toolboxes=disabled_toolboxes)
