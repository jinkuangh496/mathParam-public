"""Present already recorded results without creating or calling an evaluator."""
from .algorithm_display import algorithm_list_label
from .i18n import has_message, tr
from .logging_api import get_logger
from .postprocess import metrics_lines, observations, score_records
from .solvers.advanced import ADVANCED, DISPLAY_NAMES

log = get_logger(__name__)


def method_title(name, lang):
    label = algorithm_list_label(name, lang)
    if label is not None:
        return label
    labels = {"auto": "auto_method", "oscillatory": "method_osc", "de": "method_de",
              "annealing": "method_anneal", "roots": "method_roots", "grid": "method_grid",
              "mixed": "method_mixed", "profile": "method_profile", "mixed_de": "method_mixed_de",
              "python": "custom_method", "scout": "method_scout", "root_once": "method_once",
              "lattice": "method_lattice", "milp": "method_milp", "trf_scaled": "method_trf_scaled"}
    if name in labels:
        return tr(lang, labels[name])
    if name in DISPLAY_NAMES:
        return DISPLAY_NAMES[name]
    return {"slsqp": "SLSQP", "trf": "TRF", "powell": "Powell", "direct_search": "DIRECT",
            "nelder_mead": "Nelder–Mead", "lbfgsb": "L-BFGS-B"}.get(name, name)


def _choice_hint(algorithm):
    if algorithm == "mathparam.mpde":
        return "why_adaptive"
    if algorithm == "scipy.differential_evolution.integral":
        return "mixed_de_hint"
    if algorithm in ("scipy.differential_evolution", "scipy.dual_annealing", "scipy.direct"):
        return "plan_global"
    if algorithm in ADVANCED.values():
        return "plan_global"
    if algorithm in ("scipy.brute+least_squares.trf", "scipy.differential_evolution+least_squares.trf"):
        return "plan_mixed"
    return {"scipy.lattice": "why_lattice", "scipy.milp": "why_milp",
            "scipy.least_squares.trf.scaled": "why_trf_scaled",
            "scipy.least_squares.trf.single": "why_once", "scipy.multistart": "why_scout",
            "chain": "plan_stages", "scipy.least_squares.trf": "plan_trf", "scipy.oscillatory": "osc_hint",
            "scipy.minimize.slsqp": "plan_slsqp", "scipy.least_squares.trf.multistart": "plan_roots",
            "scipy.brute": "plan_grid", "direct": "plan_direct"}.get(algorithm, "plan_local")


def number(value, digits=12):
    if value is None:
        return "—"
    if isinstance(value, dict):
        imag = value["imaginary"]
        return f'{number(value["real"], digits)} {"+" if imag >= 0 else "−"} {number(abs(imag), digits)}i'
    if isinstance(value, (tuple, list)):
        sep = ",\n " if value and isinstance(value[0], (tuple, list)) else ", "
        return "[" + sep.join(number(v, digits) for v in value) + "]"
    if value == 0:
        return "0"
    return format(value, f".{digits}g")


_REASON_ALIASES = {
    "rejected": "invalid_input",
    "evaluated": "completed",
    "evaluation budget exhausted": "budget_exhausted",
    "user stops": "user_stopped",
    "cma-es convergence reached": "cma_convergence",
    "cma-es restart population limit reached": "cma_restart_limit",
    "target_reached": "reached_target",
    "polished": "converged",
    "satisfied": "completed",
    "population_limit": "not_converged",
    "evaluation_limit": "limit",
}


def _reason_label(value):
    return "" if value is None else str(value).strip()


def reason_key(status):
    """Map a recorded status or termination reason to a registered message key."""
    value = _reason_label(status)
    if not value:
        return "unknown"
    if has_message(value, plain=True):
        return value
    alias = _REASON_ALIASES.get(value.casefold())
    return alias if alias and has_message(alias) else "unknown"


def reason_text(language, reason, status=None):
    """Localize known reasons; unknown reasons fall back to status plus raw reason."""
    raw = _reason_label(reason)
    key = reason_key(raw)
    if key != "unknown":
        return tr(language, key)
    status_raw = _reason_label(status)
    if not raw:
        status_key = reason_key(status_raw)
        return tr(language, status_key) if status_key != "unknown" else (status_raw or tr(language, "unknown"))
    if status_raw:
        status_key = reason_key(status_raw)
        base = tr(language, status_key) if status_key != "unknown" else status_raw
    else:
        base = tr(language, "unknown")
    if raw == status_raw or raw == base:
        return base
    return f"{base} · {raw}"


def termination_text(language, termination):
    """Localize a recorded backend termination, preserving unknown text verbatim."""
    raw = _reason_label(termination)
    key = reason_key(raw)
    if key != "unknown":
        return tr(language, key)
    return raw or tr(language, "unknown")


def _binding_lines(row, t, lang, details):
    roles = row["roles"]
    for label, key in (("pred_free", "optimized"), ("inferred", "inferred"), ("pred_fixed", "fixed")):
        items = row["inferred"] if key == "inferred" else roles[key]
        if items or key == "optimized":
            yield f'{t(label)}   {", ".join(items) or "—"}', "body"
    prediction = row.get("prediction")
    if roles.get("constants"):
        constants = list(roles["constants"].items())
        display = constants if details else constants[:12]
        yield "given   " + ", ".join(f"{k}={number(v)}" for k, v in display) + (
            "  …" if len(display) < len(constants) else ""), "muted"
    if roles.get("derived"):
        yield "let   " + ", ".join(roles["derived"]), "muted"
    if prediction:
        from .prediction_views import text
        yield text(lang, "prediction_calls"), "heading"
        if prediction.get("strings"):
            yield "given   " + ", ".join(f'{k}={v!r}' for k,v in prediction["strings"].items()), "muted"
        if prediction.get("use_mp"):
            yield "import mp    ·    mp.params   mp.given   mp.derived   mp.table   mp.meta   mp.obs", "muted"
        if prediction.get("loss_entry"):
            yield "loss python " + prediction["loss_entry"], "formula"
    for i, table in enumerate(roles["tables"]):
        if len(roles["tables"]) > 1 or table["name"]:
            yield f'{t("table")} {table["id"]}   {table["name"]}', "heading"
        for key, label in (("inputs", "pred_inputs"), ("responses", "pred_targets"),
                           ("weights", "weights"), ("groups", "group_input"), ("unused", "pred_unused")):
            if table[key]:
                yield f'{t(label)}   {", ".join(table[key])}', "body"
        if prediction:
            item = prediction["tables"][i]
            stop = item["stop"] or item["total"]
            yield (f'{t("pred_slots")}   {item["input_rows"]} / {item["total"]}  '
                   f'[{item["start"]}:{stop}]   ' +
                   ", ".join(f'{k}={v!r}' if isinstance(v, str) else f'{k}={v:g}'
                             for k,v in item["meta"].items())), "muted"
            for field in row["plot_tables"][i]["responses"]:
                counts = field["metrics"]
                yield (f'{field["column"]}   n = {counts["n"]}    '
                       f'NA = {len(field["active"])-counts["n"]}    w=0 × {counts["n"]-counts["positive_weight"]}'
                       f'    {t("scale_factor")} = {number(counts["scale"])} '
                       f'{counts.get("scale_fallback") or ""}'), "muted"
    if not prediction:
        return
    for tab in prediction.get("omitted", []):
        yield f'{t("table")} {tab["id"]}   {tab["name"]}    {t("pred_slots")}   0 / {tab["rows"]}', "muted"
    for source in prediction["sources"]:
        yield f'Python   {source["entry"]}   ·   {source["filename"]}   {", ".join(source["imports"])}', "formula"
        yield "SHA-256   " + (source["sha256"] if details else source["sha256"][:16]+"…"), "muted"
    for call in prediction["calls"]:
        method = (call["axis"] + " · " + call["method"]) if call["axis"] else t("pred_direct")
        args = []
        for arg in call["args"]:
            if arg["kind"] in ("tables", "table", "slice"):
                label = "table" + (f'[{arg["table_id"]}]' if arg["table_id"] else "")
                if arg["kind"] == "slice":
                    label += f'[{arg["start"]}:{arg["stop"] or ""} {arg["name"]}]'
            else:
                label = arg["name"] or str(arg["value"])[:80]
            args.append(label)
        yield f'{call["name"]}({", ".join(args)}) → {", ".join(call["outputs"])}   ·   {method}', "body"
    stats = row.get("prediction_stats")
    if not stats:
        yield t("pred_static"), "muted"
        return
    counts = stats["counts"]
    yield t("pred_overlap") + "   " + "    ".join(
        f"{k}={counts[k]}" for k in ("nodes", "direct", "exact", "linear", "pchip", "previous", "nearest")
        if counts.get(k)), "muted"
    elapsed = stats["elapsed_s"]
    if stats["evaluations"]:
        runtime = stats["runtime"]
        backend = runtime.get("curve_backend", "python")
        engine = ("Python + " + t("curve_optimized") + " (x64)" if backend == "soil-x64-v1"
                  else t("curve_fallback") if backend == "python-fallback" else "Python")
        yield f'{t("curve_engine")}   {engine}    ·    {t("curve_calls")} {stats["evaluations"]}', "body"
        phases = "predict + align" + (" + loss" if runtime.get("loss_requests") else "")
        yield f'{phases}   {elapsed:.6g} s    {1e3*elapsed/stats["evaluations"]:.4g} ms × {stats["evaluations"]}', "body"
        yield f'{text(lang, "prediction_runtime")}   {runtime["startup_seconds"]:.5g} s', "muted"
        if details:
            predict_s = runtime.get("evaluate_seconds", 0) + runtime.get("batch_seconds", 0)
            yield (f'predict   {predict_s:.5g} s    {t("curve_alignment")}   {stats["sampling_s"]:.5g} s'
                   f'    {t("curve_score")}   {runtime.get("loss_requests", 0)}'
                   f'   {runtime.get("loss_seconds", 0):.5g} s'), "muted"
    if row.get("probe"):
        probe = row["probe"]
        yield f'{t("pred_"+probe["mode"])}   {probe["fe"]} FE', "heading"
        if probe["mode"] == "step":
            yield f'J(h) = {probe["objective"]:.10g}   J(h/2) = {probe["half_step_objective"]:.10g}', "answer"
            for part in probe["responses"]:
                yield f'{t("table")} {part["table"]}   {part["column"]}   max |Δ| = {part["max_abs"]:.8g}', "body"
        estimate = elapsed * row["plan"]["max_fe"] / probe["fe"]
        yield f'{t("pred_estimate")}   ≈ {estimate:.4g} s', "muted"


def describe_issue(issue, lang):
    pos = tr(lang, "error_location", line=issue["line"], column=issue["column"])
    hints = {
        ("E035", "base_dir"): "start_save_first",
        ("E035", "output_path"): "output_path",
        ("E035", "saveresult"): "output_filename",
        ("E035", "saveplot"): "output_filename",
        ("E035", "savetable"): "output_filename",
        ("E041", "exists"): "output_exists",
        ("E041", "created"): "output_exists",
        ("E052", "needs_input"): "needs_input",
        ("E050", "reference_note"): "reference_note",
        ("E013", "whole_book"): "first_only",
        ("E026", "omit_real_domain"): "missing_bound",
        ("E026", "whole_negative_use_integer"): "whole_negative_integer",
        ("E050", "chain"): "algorithm_conflict",
        ("E050", "finite_bounds"): "bounded_hint",
        ("E050", "adaptive_options"): "why_adaptive",
        ("E050", "adaptive_target"): "adaptive_goal",
        ("E052", "target"): "adaptive_goal",
        ("E052", "patience"): "adaptive_rounds",
        ("E050", "continuous_only"): "algorithm_incompatible",
        ("E050", "toolbox_disabled"): "toolbox_missing",
        ("E050", "mixed_equality_unsupported"): "mixed_de_hint",
        ("E050", "mixed_domains"): "mixed_de_hint",
        ("E050", "oscillatory_structure"): "algorithm_incompatible",
        ("E050", "algorithm"): "algorithm_incompatible",
        ("E052", "custom_invalid"): "custom_invalid",
        ("E057", "script_error"): "script_error",
    }
    hint = hints.get((issue["code"], issue.get("detail")))
    detail = issue.get("detail", "")
    if detail in ("loss","mae_method","table_fit","table_name","table_rows","multitable"):
        hint = "metric_invalid"
    if detail == "plot_columns":
        hint = "invalid_plot_spec"
    if detail.startswith(("tablefile","file_","xlsx_")):
        hint = "base_dir_missing"
    message = tr(lang, hint or issue["code"])
    if issue["code"] == "E055" and detail in ("python_missing","python_manifest","python_runtime","python_version"):
        message += "   " + tr(lang,"parts_python") + "   " + tr(lang,"parts_missing")
    if detail.startswith(("python_", "prediction_", "align_", "step_scale", "trust_python", "response")):
        message += "    " + detail
        if detail == "response":
            message += "    fit y = a*x + b    ·    fit z = a*x + b*y + c"
        elif detail == "step_scale":
            message += "    def decay(x, k, *, step_scale=1.0)"
        elif detail == "trust_python":
            message += "    F4 → F5    ·    --trust-python <python_digest>"
    if detail.startswith("tablefile_cell:"):
        message += "    "+detail.split(":",1)[1]
    return f'{issue["code"]}   {pos}\n{message}'


def _numeric_rejection_lines(row, t, lang, details):
    count = row.get("numeric_rejections")
    if not count:
        return
    summary = (f'{t("numeric_rejections_prefix")} {count} '
               f'{t("numeric_rejections_suffix")}')
    yield summary, "body"
    issue = row.get("first_numeric_error")
    if not isinstance(issue, dict) and hasattr(issue, "as_dict"):
        issue = issue.as_dict()
    if not isinstance(issue, dict):
        return
    code = issue.get("code")
    line = issue.get("line")
    column = issue.get("column")
    if not code or line is None or column is None:
        return
    position = tr(lang, "error_location", line=line, column=column)
    yield f'{t("numeric_first_error")}   {code}   {position}', "muted"
    detail = issue.get("detail")
    if details and detail:
        yield str(detail), "muted"


def _method_fallback_lines(row, t, lang):
    fallback = row.get("method_fallback")
    if not isinstance(fallback, dict):
        return
    code = fallback.get("code") or "E050"
    line = fallback.get("line")
    column = fallback.get("column")
    if line is not None and column is not None:
        notice = {"code": code, "line": line, "column": column, "detail": ""}
        yield describe_issue(notice, lang), "muted"
    else:
        yield f"{code}\n{tr(lang, code)}", "muted"
    requested = fallback.get("requested") or ""
    selected = fallback.get("selected") or ""
    selected_label = t("method_direct") if selected == "direct" else method_title(selected, lang)
    yield (f'{t("method_fallback_algorithm")}   {requested}    ·    '
           f'{t("method_fallback_reason")}    ·    '
           f'{t("method_fallback_selected")}   {selected_label}'), "body"


def _polish_lines(row, t, lang):
    spec = row["plan"]["polish"]
    if not spec["enabled"]:
        yield "polish = off", "muted"
        return
    yield "polish = on", "muted"
    info = row.get("polish")
    if not info:
        if row["status"] == "ready":
            yield f'{t("global_search")}   →   {t("local_polish")}   {spec["local_algorithm"]}', "muted"
        return
    for key, label in (("global", "global_search"), ("local", "local_polish")):
        record = info[key]
        if record is None:
            yield t("polish_skipped"), "muted"
            continue
        fields = [t(label), record["algorithm"], f'{t("evaluations")} {record["fe"]}']
        if record["objective"] is not None:
            metric = "loss_value" if row["task"] == "fit" else "plot_objective"
            fields.append(f'{t(metric)} = {number(record["objective"], 12)}')
        if record["status"] != "completed":
            fields.append(reason_text(lang, record["reason"], record["status"]))
        yield "   ·   ".join(fields), "muted"


def _fast_fit_lines(row, t, details):
    spec = row["plan"]["fast_fit"]
    info = row.get("fast_fit")
    mode = spec.get("mode")
    header = f'fast_fit = {spec["step"]}'
    if mode:
        header += f'    fast_refine = {mode}'
    yield header, "muted"
    if not info:
        full = f'{t("observation_count")} {spec["full"]}'
        if spec["enabled"]:
            sampled = f'{t("quick_sample")}   {t("observation_count")} {spec["sampled"]}'
            if mode in ("population", "hybrid"):
                stages = f'{sampled}   →   {t("quick_population")}   {full}'
                if mode == "hybrid":
                    stages += f'   →   {t("quick_local")}   {spec["local_algorithm"]}   {full}'
                yield stages, "muted"
            elif mode:
                yield f'{sampled}   →   {t("quick_local")}   {spec["local_algorithm"]}   {full}', "muted"
            else:
                yield f'{sampled}   →   {t("quick_refit")}   {full}', "muted"
        else:
            yield t("quick_refit") + "   " + full, "muted"
        return
    for key, label in (("sampled", "quick_sample"), ("full", "quick_refit"), ("polish", "quick_local")):
        record = info.get(key)
        if not record:
            continue
        if key == "full" and info.get("sampled") and spec.get("local_algorithm"):
            label = "quick_population" if "population_size" in record else "quick_local"
            if info.get("fallback"):
                yield t("quick_fallback"), "muted"
        fields = [t(label), record.get("algorithm", ""), f'{t("observation_count")} {record["active"]}',
                  f'{t("evaluations")} {record["fe"]} / {record["max_fe"]}']
        if record.get("initial_objective") is not None:
            fields.append(f'{t("quick_initial_loss")} = {number(record["initial_objective"], 12)}')
        if record["objective"] is not None:
            fields.append(f'{t("loss_value")} = {number(record["objective"], 12)}')
        if "population_size" in record:
            fields.append(f'{t("quick_members")} {record["population_size"]}')
        elif key == "full":
            fields.append(t("quick_inherit" if info["inherited"] else "quick_original"))
        yield "   ·   ".join(fields), "muted"
        if details and record.get("initial"):
            yield t("initial") + "   " + _names(record["initial"], row["parameter_names"]), "body"


def _names(values, names, digits=12):
    return "   ".join(f"{name} = {number(value, digits)}" for name, value in zip(names, values, strict=True))


def _detail_lines(row, point, t, max_rows):
    if not point:
        return
    if point["equation_sides"]:
        for i, (left, right) in enumerate(point["equation_sides"], 1):
            yield f"{i}    {number(left)} = {number(right)}    Δ {number(left-right)}"
    if point["violations"]:
        yield f'{t("violations")}   ' + "   ".join(map(number, point["violations"]))
    trajectory = point.get("trajectory")
    if trajectory:
        yield "    ".join([row["plan"]["time"], *trajectory["names"]])
        for i, (time, values) in enumerate(zip(trajectory["times"], trajectory["values"], strict=True)):
            if max_rows is not None and i >= max_rows:
                yield f'…   {i} / {len(trajectory["times"])}'
                break
            yield "    ".join(number(x, 10) for x in (time, *values))
    if row.get("plot_tables"):
        yield "    ".join(t(k) for k in ("table_number","source_row","variable","observed","predicted","residual","weights"))
        for i,(idx,_,_,line,name,y,estimate,err,w,_) in enumerate(observations(row)):
            if max_rows is not None and i >= max_rows:
                yield "…"
                break
            yield f"{idx}    {line}    {name}    " + "    ".join(number(v, 12) for v in (y,estimate,err,w))
    elif point["observed"]:
        yield "    ".join(t(k) for k in ("row", "variable", "observed", "predicted", "residual", "weights"))
        response_count = len(row["responses"])
        j = 0
        for i, active in enumerate(row["mask"]):
            if not active:
                continue
            if max_rows is not None and j >= max_rows:
                yield f"…   {j} / {row['active']}"
                break
            ordinal, response = divmod(i, response_count)
            values = "    ".join(number(point[key][j], 10)
                                 for key in ("observed", "predictions", "residuals", "weights"))
            yield f'{ordinal+1}    {row["responses"][response]}    {values}'
            j += 1


def _parameter_lines(names, point, t, details):
    yield t("parameters"), "heading"
    for j, (key, value) in enumerate(zip(names, point["parameters"], strict=True)):
        if not details and j >= 32:
            yield f'…    {t("result_table")}    {len(names)}', "muted"
            break
        yield f"{key} = {number(value,17)}", "answer"


def lines(result, lang, *, details=False, max_rows=250):
    """Return text with optional emphasis tags, in the original response order."""
    def t(key):
        return tr(lang, key)

    for i, row in enumerate(result["blocks"]):
        if i:
            yield "", "body"
        if row.get("session_notice"):
            kind, text = row["session_notice"]
            yield t(kind), "heading"
            if max_rows is not None and len(text) > 4096:
                text = text[:4096] + "…    ·    " + t("variables_table")
            yield text, "answer"
            if row.get("session_only"):
                continue
        label = row.get("title") or t(row.get("task", "model"))
        if len(result["blocks"]) > 1:
            label = f'{row["index"]}   {label}'
        if row.get("diagnostic"):
            yield label, "heading"
            yield describe_issue(row["diagnostic"], lang), "error"
            if row["diagnostic"]["code"] == "E050" and row.get("available_methods"):
                names = [method_title(k, lang) for k in row["available_methods"]]
                yield t("plan_choices") + "    " + " · ".join(names), "muted"
            if row.get("parameter_names"):
                yield t("parameters") + "   " + ", ".join(row["parameter_names"]), "body"
            yield f'{t("evaluations")}   {row["fe"]}', "muted"
            yield from _method_fallback_lines(row, t, lang)
            yield from _numeric_rejection_lines(row, t, lang, details)
            if row.get("rhs_count"):
                yield f'{t("rhs_count")}   {row["rhs_count"]}', "muted"
            continue
        info = row["plan"]
        digits = 17 if row["task"] in ("minimize", "maximize") else 12
        names = row["parameter_names"]
        state = row["status"]
        title = f'{label}    ·    {reason_text(lang, row.get("reason"), state)}'
        yield title, "heading" if state in ("ready", "completed") else "error"
        if state == "ready":
            for spec in row.get("presentation", ()):
                if spec["kind"] in ("saveresult", "saveplot", "savetable"):
                    folder = spec.get("path", "")
                    target = folder.rstrip("/\\") + "/" + spec["title"] if folder else spec["title"]
                    yield f'{t("export")}   {target}   ·   onExists={spec.get("onexists", "error")}', "muted"
        for path in row.get("saved_files", ()):
            yield f'{t("saved")}   {path}', "answer"
        for issue in row.get("output_issues", ()):
            yield describe_issue(issue, lang) + "    " + issue.get("filename", ""), "error"
        point = row.get("point")
        yield from _method_fallback_lines(row, t, lang)
        if row.get("task") == "calculate" and point is not None:
            yield f'{t("value")}   {number(point["value"])}', "answer"
        if row.get("curve_report") or row.get("sensitivities") or row.get("presentation_issues"):
            from .analysis_summary import lines as summary_lines
            yield from summary_lines(row, lang, details)
        if row.get("roles") and (state == "ready" or row.get("prediction") or details):
            yield from _binding_lines(row, t, lang, details)
        if info["algorithm"] != "direct":
            yield f'{t("algorithm")}   {info["algorithm"]}', "muted"
        if info.get("fast_fit") and (state == "ready" or row.get("fast_fit")):
            yield from _fast_fit_lines(row, t, details)
        elif info.get("polish") and (state == "ready" or row.get("polish") or not info["polish"]["enabled"]):
            yield from _polish_lines(row, t, lang)
        if "eq_atol" in info:
            yield f'eq_atol = {info["eq_atol"]:.12g}   ·   eq_rtol = {info["eq_rtol"]:.12g}', "muted"
        if info.get("adaptive") or info.get("stopping"):
            options = info.get("adaptive") or info["stopping"]
            phrases = [f'patience = {options["patience"]}', f'min_delta = {options.get("min_delta",0):g}']
            if options.get("target") is not None:
                phrases.append("target = " + number(options["target"],17))
            yield "     ".join(phrases), "muted"
        yield (f'{t("evaluations")}   {row["fe"]} / {info["max_fe"]}'
               f'      {t("seed")}   {info["seed"]}'), "muted"
        yield from _numeric_rejection_lines(row, t, lang, details)
        if row.get("elapsed_seconds") is not None:
            yield f'{t("trial_timing")} = {row["elapsed_seconds"]:.6f}', "muted"
        if row.get("model_text"):
            yield t("model_text"), "heading"
            lines_ = row["model_text"].splitlines()
            yield "\n".join(lines_ if details else [v[:300] for v in lines_[:4]]), "formula"
            if len(lines_)>4 and not details:
                yield "…", "muted"
            if row.get("estimated_text") and (details or len(row["estimated_text"]) <= 450):
                yield t("output_formula"), "muted"
                yield row["estimated_text"], "body"
        for file in row.get("table_files", ()):
            if file.get("resolved_range"):
                area = file["resolved_range"]
                detect = "    detect " + file["detect"] if file.get("detect") else ""
                yield f'tablefile    {file.get("sheet") or ""}    {area}{detect}    {t("row")} = {file["rows"]}', "body"
        if row.get("selection_stats"):
            yield t("selection_stats"), "heading"
            last = None
            for record in row["selection_stats"]:
                if record["index"] != last:
                    last = record["index"]
                    yield f'{t("table")} {last}    {record["name"]}    {record["selection"]}', "muted"
                line = [record["column"]]
                for key in ("fit", "validation"):
                    stats = record[key]
                    part = f'{t(key)} {stats["n"]}'
                    if stats["sse"] is not None:
                        part += "    " + "    ".join(
                            f"{label.upper()}={number(stats[label], 8)}" for label in ("sse", "rmse", "mae"))
                    if point and stats["predicted"] != stats["n"]:
                        part += f'    {t("selection_predicted")} {stats["predicted"]}/{stats["n"]}'
                    line.append(part)
                if record["excluded"]:
                    line.append(f'{t("selection_excluded")} {record["excluded"]}')
                yield "    ·    ".join(line), "body"
        summary = row.get("fit_summary")
        headline = None
        if summary and point:
            weighted = any(r["weight_column"] for tab in row["plot_tables"] for r in tab["responses"])
            headline = summary["loss"].upper()
            if weighted:
                headline = t("loss_value") + " · " + headline
            yield f'{headline} = {number(summary["objective"], 16)}', "answer"
        if point and names:
            yield from _parameter_lines(names,point,t,details)
        if summary:
            if not headline:
                yield t("loss_function")+" = "+summary["loss"], "body"
            for table_id, table_title, column, fields in score_records(row, t):
                if column and not details:
                    continue
                if table_id and not details and summary["tables"] == 1:
                    continue
                title_ = (f'{t("table")} {table_id}   {table_title}' if table_id else table_title)
                if column:
                    title_ += "    ·    "+column
                yield title_, "heading"
                if fields.get("objective") is not None and (table_id or not headline):
                    yield f'{t("loss_value")} = {number(fields["objective"], 16)}', "answer"
                yield f'{t("observation_count")} = {fields["n"]}', "body"
                if fields.get("sse") is not None and (not table_id or details):
                    for k,v in metrics_lines(fields,t):
                        if not table_id and k == headline:
                            continue
                        if k in ("SSE","RMSE","MAE","R","R²") or details:
                            yield f"{k} = {number(v, 15)}", "body"
            if details:
                yield t("no_fit_metric"), "muted"
        if info.get("search_enclosure"):
            yield t("search_box") + "    " + number(info["search_enclosure"]), "muted"
        if info.get("scan_count"):
            yield f'{t("scan_values")}   {len(row.get("scan",()))} / {info["scan_count"]}', "body"
            yield t("scan_info"), "muted"
            for n,sample in enumerate(row.get("scan",())):
                if max_rows is not None and n >= (max_rows if details else 8):
                    yield "…", "muted"
                    break
                values = sample["values"]
                p = sample.get("point") or sample.get("best_feasible") or sample.get("best_candidate")
                sample_status = sample.get("status", "failed")
                label = (_names(values.values(), values)
                         + f'   ·   {reason_text(lang, sample.get("reason"), sample_status)}')
                if p and p.get("parameters"):
                    label += "   " + _names(p["parameters"],names)
                elif p and p.get("value") is not None:
                    label += "   " + number(p["value"])
                if p and p.get("objective") is not None and p.get("value") is None:
                    label += "   " + number(p["objective"])
                readouts = p.get("readouts") if isinstance(p, dict) else None
                if not readouts:
                    feasible = sample.get("best_feasible")
                    if isinstance(feasible, dict):
                        readouts = feasible.get("readouts")
                if isinstance(readouts, dict) and readouts:
                    label += "    " + _names(readouts.values(), readouts, digits)
                yield label, "body"
        if row.get("invalid_evaluations"):
            yield f'{t("invalid_points")}   {row["invalid_evaluations"]}', "muted"
        backend = row.get("backend")
        if backend and info["algorithm"] in ADVANCED.values() and "iterations" in backend:
            stop = termination_text(lang, backend.get("stop_reason", row.get("reason", state)))
            if backend.get("polish"):
                yield f'{backend["polish"]}    ·    {backend["polish_fe"]} FE', "muted"
            if backend.get("target_met"):
                yield t("reached_target"), "answer"
            yield f'{t("generation_count")}   {backend["iterations"]}    ·    {t("stop_reason")}   {stop}', "muted"
        if backend and info["algorithm"] == "mathparam.mpde":
            yield f'{t("generation_count")}   {backend.get("generations",0)}    ·    {backend["entry"]}', "muted"
            if backend.get("domain_stages"):
                yield (f'final_stale = {backend.get("final_stale",0)}'
                       f'    ·    patience = {info["adaptive"]["patience"]}'
                       f'    ·    domain_stages = {len(backend["domain_stages"])}'), "muted"
                if backend.get("final_stale", 0) > info["adaptive"]["patience"]:
                    yield t("adaptive_rounds"), "muted"
            if backend.get("target_met"):
                yield t("reached_target"), "answer"
            termination = backend.get("termination", row.get("reason", state))
            yield f'{t("stop_reason")}   {termination_text(lang, termination)}', "muted"
        if backend and info["algorithm"] == "scipy.milp":
            yield (f'{t("mip_nodes")}   {number(backend.get("mip_node_count"))}'
                   f' / {number(backend.get("node_limit"))}    '
                   f'{t("mip_time")}   {number(backend.get("time_limit_s"))} s'), "muted"
            if backend.get("mip_dual_bound") is not None or backend.get("mip_gap") is not None:
                yield (f'{t("mip_bound")}   {number(backend.get("mip_dual_bound"), digits)}    '
                       f'{t("mip_gap")}   {number(backend.get("mip_gap"), digits)}'), "muted"
        if state == "ready":
            if info.get("readout_names"):
                yield t("derived_values") + "   " + ", ".join(info["readout_names"]), "muted"
            if row["task"] != "calculate":
                yield t(_choice_hint(info["algorithm"])), "muted"
            if details and row.get("available_methods"):
                methods = [method_title(k, lang) for k in row["available_methods"]]
                yield t("plan_choices") + "    " + " · ".join(methods), "muted"
            if row["task"] == "fit":
                free = sum(1 for p in row["domains"] if p["kind"] == "real"
                           and (p["lower"] is None or p["lower"] != p["upper"]))
                if free and row["active"] - row["zero_weight"] <= free:
                    yield t("plan_fit_warning"), "error"
            if row["rows"]:
                yield (f'{t("rows")}   {row["rows"]}      {t("columns")}   {len(row["columns"])}'
                       f'      {t("observed")}   {row["active"]}'), "body"
                yield "   ·   ".join(row["columns"]), "muted"
            if names:
                yield f'{t("parameters")}   {len(names)}', "heading"
            for p, initial in zip(row["domains"], info["initial"], strict=True):
                source = t("inferred") if p["inferred"] else t("declared")
                if p["choices"]:
                    bounds = "{" + ", ".join(number(n) for n in p["choices"]) + "}"
                else:
                    lo = number(p["lower"]) if p["lower"] is not None else "−∞"
                    hi = number(p["upper"]) if p["upper"] is not None else "+∞"
                    bounds = f"{lo} … {hi}"
                    if p.get("search"):
                        left, right = p["search"]
                        bounds = f'in [{lo}, {hi}]    search [{number(left)}, {number(right)}]'
                yield f'{p["name"]}    {source}    {t("initial")} {number(initial)}    {bounds}', "body"
            if row["requires_confirmation"]:
                yield t("run_to_confirm"), "muted"
            if row["constraints"] or row["equations"]:
                yield f'{t("equations")}   {row["equations"]}      {t("constraints")}   {row["constraints"]}', "body"
            if info["candidates"]:
                yield f'{t("candidates")}   {info["candidates"]}', "body"
        else:
            if point is None:
                fallback = row.get("best_feasible") or row.get("best_candidate")
                if isinstance(fallback, dict):
                    yield t("candidates"), "heading"
                    point = fallback
            if point:
                readouts = point.get("readouts") if isinstance(point, dict) else None
                if not readouts:
                    feasible = row.get("best_feasible")
                    if isinstance(feasible, dict):
                        readouts = feasible.get("readouts")
                if isinstance(readouts, dict) and readouts:
                    yield t("derived_values"), "heading"
                    for key, value in readouts.items():
                        yield key + " = " + number(value, digits), "answer"
                if names and row.get("point") is None:
                    yield from _parameter_lines(names,point,t,details)
                if row["task"] == "fit":
                    if not row.get("fit_summary"):
                        yield f'SSE = {number(point["sse"])}\nRMSE = {number(point["rmse"])}', "body"
                    if row["zero_weight"]:
                        yield f'{t("weights")} = 0    × {row["zero_weight"]}', "muted"
                elif row["task"] == "solve":
                    yield f'{t("solution_count")}   {len(row["roots"])}', "body"
                    for n, root in enumerate(row.get("roots", ()), 1):
                        if len(row["roots"]) == 1 or (not details and n > 5):
                            break
                        yield f'#{n}', "heading"
                        for name,value in zip(names,root["parameters"],strict=True):
                            yield f"{name} = {number(value, 17)}", "body"
                    if not row.get("proven"):
                        yield t("no_certificate"), "muted"
                    yield t("residuals") + "   " + "   ".join(map(number, point["residuals"])), "body"
                elif row["task"] == "simulation":
                    path = point["trajectory"]
                    yield f'{info["time"]} = {number(path["times"][-1])}', "body"
                    yield _names(path["values"][-1], path["names"]), "answer"
                elif row["task"] == "calculate":
                    if row.get("point") is None:
                        yield f'{t("value")}   {number(point["value"])}', "answer"
                    if row.get("analysis_count"):
                        yield f'{t("analysis_count")}   {row["analysis_count"]}', "body"
                        for step in row["analysis"]:
                            yield f'{t(step["operation"])}   {step["method"]}', "muted"
                elif row["task"] != "feasible":
                    key = "target" if row.get("point") else "best_value"
                    yield f'{t(key)}   {number(point["objective"], digits)}', "answer"
                    if not row.get("proven"):
                        yield t("not_proven"), "muted"
                if row["constraints"]:
                    yield t("feasible_yes" if point["feasible"] else "feasible_no"), "body"
                if row.get("feasible_count") is not None:
                    yield f'{t("feasible")}   {row["feasible_count"]} / {row["fe"]}', "body"
            if state == "limit":
                yield t("low_budget"), "muted"
            if state == "failed" and row.get("scipy_status") is not None:
                yield f'{t("solver_status")}   {row["scipy_status"]}', "error"
                key = "local_failed" if info["algorithm"] == "scipy.minimize.slsqp" else "solver_failed_hint"
                yield t(key), "muted"
        if "integrator" in info:
            yield f'{t("states")}   {", ".join(info["states"])}    ·    {info["samples"]}', "body"
            yield f'{t("rhs_count")}   {row.get("rhs_count", 0)} / {info["max_rhs"]}', "muted"
            yield info["integrator"], "muted"
        if details:
            for text in _detail_lines(row, point, t, max_rows):
                yield text, "body"
        for index, stage in enumerate(row.get("stages", info.get("stages", ())), 1):
            yield (f'{t("stage")} {index}   {stage["algorithm"]}    '
                   f'{stage.get("fe", 0)} / {stage.get("effective_max_fe", stage["max_fe"])}    '
                   f'{t("seed")} {stage["seed"]}'), "body"
            if "status" in stage:
                summary = reason_text(lang, stage.get("reason"), stage["status"])
                if stage.get("best_objective") is not None:
                    summary += f'    ·    {t("best_value")}   {number(stage["best_objective"], digits)}'
                yield summary, "muted"
                if details and "next_point" in stage:
                    yield _names(stage["next_point"], names, digits), "body"
        if info.get("stages") and len(result["blocks"]) == 1:
            yield f'{t("remaining_fe")}   {max(0, info["max_fe"]-row["fe"])}', "muted"
    if not result["blocks"] and result.get("diagnostic"):
        yield describe_issue(result["diagnostic"], lang), "error"


def as_text(result, lang, *, details=True):
    log.debug("report formatting blocks=%d locale=%s", len(result["blocks"]), lang)
    return "\n".join(text for text, _ in lines(result, lang, details=details, max_rows=None))
