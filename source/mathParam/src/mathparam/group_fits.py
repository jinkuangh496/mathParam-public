"""Fit a static model independently for each observed key, preserving source positions."""
from dataclasses import replace
from hashlib import sha256
from itertools import groupby
import re

from . import DEFAULT_SEED, experiments, _service as sdk
from .language import book_blocks
from .language._lex import statements
from .logging_api import get_logger
from .model import Diagnostic
from .toolbox import list_toolboxes


log = get_logger(__name__)
VERSION = experiments.VERSION
MAX_GROUPS = experiments.MAX_TRIALS


def _columns(model):
    if (model.task != "fit" or model.dynamics is not None or not model.parameters or
            any(p.binding != "global" or p.kind != "real" for p in model.parameters) or
            all(p.lower is not None and p.lower == p.upper for p in model.parameters)):
        return ()
    reserved = {fit.column for fit in model.fits} | {fit.weight for fit in model.fits}
    common = set.intersection(*(set(t.columns) for t in model.data_blocks))
    return tuple(name for name in model.columns if name in common and name not in reserved)


def available_groups(source, *, block=None, missing="error", disabled_toolboxes=(), base_dir=None):
    """Return the original numeric input columns usable for a group key."""
    list_toolboxes(disabled=disabled_toolboxes)
    try:
        source, _ = experiments._external_input(source, block, base_dir)
        model, _, _ = experiments._model(source, block, missing, disabled_toolboxes)
    except Diagnostic as issue:
        if issue.code == "E050" and issue.detail == "static_experiment":
            return ()
        raise
    return tuple(_group_counts(model))


def _group_counts(model):
    allowed = set(_columns(model))
    columns = {}
    for index, name in enumerate(model.columns):
        if name not in allowed:
            continue
        previous = None
        for table in model.data_blocks:
            col = table.columns.index(name)
            seen = set()
            for row in table.rows:
                seen.add(row[col])
                if None in seen or len(seen) > MAX_GROUPS:
                    break
            if (None in seen or len(seen) > MAX_GROUPS or
                    (previous is not None and previous != seen)):
                break
            previous = seen
        else:
            columns[name] = len(previous)
    return columns


def selection(source, *, block=None, missing="error", disabled_toolboxes=(), base_dir=None):
    """Bind once for both method and group selectors. No user program or objective runs."""
    list_toolboxes(disabled=disabled_toolboxes)
    source, _ = experiments._external_input(source, block, base_dir)
    model, _, _ = experiments._model(source, block, missing, disabled_toolboxes)
    policy = model.strategy
    seed = policy.seed if policy.seed is not None else DEFAULT_SEED
    limit = policy.max_fe or sum(item[1] for item in policy.stages)
    return experiments._methods_for(model, seed), _group_counts(model), seed, limit


def _options(payload):
    if type(payload) is not dict or any(name in payload for name in ("methods", "repeats")):
        raise Diagnostic("E052", detail="group_fit")
    data = payload.copy()
    group_by = data.pop("group_by", None)
    if type(group_by) is not str or not group_by:
        raise Diagnostic("E052", detail="group_by")
    method = data.pop("method", "auto")
    options = experiments._options(dict(data, methods=[method]))
    return dict(options, group_by=group_by, method=options["methods"][0],
                total_fe=options["total_fe"] if "total_fe" in data else None)


def _table_ranges(source, block):
    """Yield the exact spans of the numeric parts, retaining headers, comments and newlines."""
    first_line, text = book_blocks(source)[block-1]
    table = next(tokens for tokens in statements(text, phase="P7") if tokens[0].keyword == "table")
    start = next(i for i, token in enumerate(table) if token.kind == "[")
    endings = re.finditer(r"\r\n|\r|\n", source)
    current, offset = 1, int(source.startswith("\ufeff"))
    for row_line, tokens in groupby(table[start+1:-2], key=lambda t: t.span.line):
        row = list(tokens)
        line = first_line + row_line - 1
        while current < line:
            offset = next(endings).end()
            current += 1
        yield line, offset + row[0].span.column - 1, offset + row[-1].span.end_column - 1, row


def _partition(model, column, source, block, cancel):
    # Build one template by cutting each data span once. Every group then
    # inserts only its own rows. No all-rows traversal inside the group loop.
    parts, groups = [], {}
    cursor = removed = 0
    for index, (row, span) in enumerate(zip(model.rows, _table_ranges(source, block), strict=True), 1):
        if index % 256 == 0:
            experiments._poll(cancel)
        line, start, end, token_row = span
        key = row[column]
        if key is None:
            from .language._syntax import _row
            _, positions, _ = _row(token_row, True, len(model.columns))
            raise Diagnostic("E031", replace(positions[column], line=line, end_line=line), model.columns[column])
        parts.append(source[cursor:start])
        groups.setdefault(key, []).append((index, line, start-removed, source[start:end]))
        if len(groups) > MAX_GROUPS:
            raise Diagnostic("E053", detail="groups")
        removed += end-start
        cursor = end
    parts.append(source[cursor:])
    return "".join(parts), groups


def _source(template, entries):
    parts = []
    previous = 0
    for _, _, offset, text in entries:
        parts.extend((template[previous:offset], text))
        previous = offset
    parts.append(template[previous:])
    return "".join(parts)


def _section_template(source, block, model, name, cancel):
    """Cut each table body once. File-backed, vector and multi-table groups retain source rows."""
    blocks = book_blocks(source)
    first_line, text = blocks[block-1]
    starts = [int(source.startswith("\ufeff"))] + [m.end() for m in re.finditer(r"\r\n|\r|\n", source)]
    parts, groups = [], {}
    cursor = count = 0
    for tokens in statements(text, phase="P7"):
        if tokens[0].keyword != "table":
            continue
        last_header = next(t for t in tokens if t.kind == ")").span
        end = tokens[-2].span
        start = starts[first_line+last_header.end_line-2] + last_header.end_column-1
        parts.append(source[cursor:start])
        cursor = starts[first_line+end.end_line-2] + end.end_column-1
    parts.append(source[cursor:])
    if len(parts) != len(model.data_blocks)+1:
        raise Diagnostic("E041", detail="group_mapping")
    for table in model.data_blocks:
        col = table.columns.index(name)
        keys = set()
        for local, row in enumerate(table.rows):
            count += 1
            if count % 256 == 0:
                experiments._poll(cancel)
            line = first_line + table.source_lines[local] - 1
            key = row[col]
            if key is None:
                from .model import Span
                raise Diagnostic("E031", Span(line, 1, line, 1), name)
            keys.add(key)
            groups.setdefault(key, []).append((count, line, table.index-1, local))
            if len(groups) > MAX_GROUPS:
                raise Diagnostic("E053", detail="groups")
        if table.index == 1:
            expected_keys = keys
        elif keys != expected_keys:
            raise Diagnostic("E050", detail="multitable")
    return tuple(parts), groups


def _section_source(template, entries, model, original_mask):
    by_table = [[] for _ in model.data_blocks]
    for _, _, table, local in entries:
        by_table[table].append(local)
    blocks, rows, mask, provenance = [], [], [], []
    parts = [template[0]]
    start = 0
    for table, local in zip(model.data_blocks, by_table, strict=True):
        numbers = tuple(table.row_numbers[i] for i in local)
        lines = tuple(table.source_lines[i] for i in local)
        values = tuple(table.rows[i] for i in local)
        flags = tuple(tuple(m[i] for i in local) for m in table.fit_masks)
        if any(not any(m) for m in flags):
            raise Diagnostic("E031", detail="fitRows")
        blocks.append(replace(table, rows=values, row_numbers=numbers, source_lines=lines,
                              fit_masks=flags, explicit_rows=True, from_columns=False))
        provenance.append(dict(index=table.index, name=table.name, source=table.source,
                               row_numbers=list(numbers)))
        width = len(table.fits)
        for i in local:
            offset = start+i*width
            mask.extend(original_mask[offset:offset+width])
        start += len(table.rows)*width
        if table.source:
            label = table.source.replace("\\", "\\\\").replace('"', '\\"')
            parts.append(f' source "{label}"')
        parts.append(" rows ["+",".join(map(str,numbers))+"]")
        if flags:
            groups = []
            for fit, included in zip(table.fits, flags, strict=True):
                chosen = ",".join(str(i) for i, active in enumerate(included, 1) if active)
                groups.append(f"`{fit.column}`=[{chosen}]")
            parts.append(" fitRows ["+" ".join(groups)+"]")
        parts.append(" [\n")
        parts.extend(",".join("" if x is None else repr(x) for x in row)+"\n" for row in values)
        parts.append("]")
        parts.append(template[table.index])
    rows = tuple(model.rows[i-1] for i, _, _, _ in entries)
    subset = replace(model, rows=rows, tables=tuple(blocks))
    return "".join(parts), subset, mask, provenance


def _preview(data, disabled, cancel):
    from .execution import prepare
    source, name = data.get("source"), data["group_by"]
    model, block, encoded = experiments._model(source, data.get("block"), data["missing"], disabled)
    columns = _columns(model)
    if not columns:
        raise Diagnostic("E050", detail="independent_continuous_fit")
    if name not in columns:
        raise Diagnostic("E021", detail=name)
    sections = (len(model.data_blocks) > 1 or any(t.fit_masks or t.from_columns or t.explicit_rows or t.source
                                                 for t in model.data_blocks))
    if sections:
        template, groups = _section_template(source, block, model, name, cancel)
    else:
        template, groups = _partition(model, model.columns.index(name), source, block, cancel)
    count = len(groups)
    tuning = model.strategy
    per_trial, total, cap = experiments._trial_limits(data, tuning, count)
    seed = data.get("seed", DEFAULT_SEED if tuning.seed is None else tuning.seed)
    responses = len(model.fits)
    fixed = "".join(template) if sections else template
    payload_bytes = len(encoded) + (count-1)*len(fixed.encode("utf-8"))
    fields = 16*model.response_cells + count*(16*len(model.parameters) + 8*len(model.constraints))
    fields += sum(len(t.rows)*(2+len(t.columns)) + 25*count*(1+len(t.fits)) for t in model.data_blocks)
    if payload_bytes > 4*1024*1024 or fields > 2_000_000:
        raise Diagnostic("E053", detail="experiment_size")
    width = len(model.parameters) + 2*responses*max(map(len, groups.values())) + 1
    if data["trace"] and min(total, cap*count)*width > 500_000:
        raise Diagnostic("E053", detail="trace")
    method = data["method"]
    original = prepare(model, cap, seed, requested=None if method == "auto" else method)
    plans, inputs, actual_bytes = [], [], 0
    for index, (key, entries) in enumerate(groups.items(), 1):
        experiments._poll(cancel)
        source_rows = [e[0] for e in entries]
        if sections:
            trial, subset, mask, provenance = _section_source(template, entries, model, original.evaluator.mask)
            if len(provenance) == 1:
                source_rows = provenance[0]["row_numbers"].copy()
        else:
            subset = replace(model, rows=tuple(model.rows[i-1] for i in source_rows))
            mask = [original.evaluator.mask[(i-1)*responses+j] for i in source_rows for j in range(responses)]
            trial = _source(template, entries)
        actual_bytes += len(trial.encode("utf-8"))
        if actual_bytes > 4*1024*1024:
            raise Diagnostic("E053", detail="experiment_size")
        group_seed = (seed + index - 1) % 2**32
        query = dict(version=sdk.VERSION, action="check", block=block, source=trial, method=method,
                     max_fe=cap, seed=group_seed, missing=data["missing"], trace=data["trace"])
        report = sdk.request(query, disabled_toolboxes=disabled)
        item = dict(index=index, repeat=1, group=key, source_rows=source_rows,
                    source_lines=[experiments._origin(e[1], data.get("_external")) for e in entries],
                    method=method, algorithm=original.plan["algorithm"], seed=group_seed, max_fe=cap,
                    fingerprint=subset.fingerprint, source_sha256=sha256(trial.encode("utf-8")).hexdigest(),
                    mask=mask, active=sum(mask))
        if sections:
            item["source_table_rows"] = provenance
        context = dict(source=trial)
        if report["ok"]:
            row = report["blocks"][0]
            if (report["source_sha256"] != item["source_sha256"] or row["fingerprint"] != item["fingerprint"]
                    or row["mask"] != mask or row["parameter_names"] != list(model.parameter_names)
                    or row["plan"]["algorithm"] != item["algorithm"]):
                raise Diagnostic("E041", detail="group_mapping")
            item.update(status="ready", plan=row["plan"], plan_id=row["plan_id"])
        elif report.get("diagnostic", {}).get("code") in ("E031", "E032"):
            item.update(status="rejected", diagnostic=report["diagnostic"], plan={}, plan_id=None, max_fe=0)
            context["rejected"] = (query, report)
        else:
            issue = report.get("diagnostic", {})
            raise Diagnostic(issue.get("code", "E057"), detail=issue.get("detail", "group_check"))
        plans.append(item)
        inputs.append(context)
    log.info("separate fits prepared groups=%d rows=%d", count, len(model.rows))
    checked = dict(version=VERSION, task="fit", source_sha256=sha256(encoded).hexdigest(), block=block,
                   fingerprint=model.fingerprint, title=model.title, parameter_names=list(model.parameter_names),
                   group_by=name, inferred=list(model.inferred), method=method, methods=[method], repeats=1,
                   seed=seed, max_fe=per_trial, total_fe=total, missing=data["missing"], trace=data["trace"],
                   plans=plans)
    return checked, inputs


def _request(payload, *, cancel=None, notify=None, disabled_toolboxes=()):
    """Check or run each group as a separate fit. Different groups are never ranked."""
    return experiments._workflow(payload, _options, _preview, cancel=cancel, notify=notify,
                                 disabled_toolboxes=disabled_toolboxes)


def request(payload, *, cancel=None, notify=None, disabled_toolboxes=()):
    from .sdk import group_fit as submit
    return submit(payload, cancel=cancel, notify=notify, disabled_toolboxes=disabled_toolboxes)
