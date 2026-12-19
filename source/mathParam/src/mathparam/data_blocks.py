"""Bind independent response sections and preserve the source coordinates of each table."""
from dataclasses import replace

from .model import DataBlock, Diagnostic

MAX_CELLS = 1_000_000


def locate_tables(model, first_line=1, lines=()):
    """Project expanded block positions onto the complete document without touching data rows."""
    if not model.tables or (first_line == 1 and not lines):
        return model

    def original(i):
        return first_line - 1 + (lines[i-1] if 0 < i <= len(lines) else i)

    def original_span(span):
        return replace(span, line=original(span.line), end_line=original(span.end_line))

    tables = tuple(
        replace(table, start_line=original(table.start_line),
                source_lines=tuple(original(i) for i in table.source_lines))
        for table in model.tables)
    prediction = model.prediction
    if prediction is not None:
        prediction = replace(
            prediction,
            sources=tuple(
                replace(source, span=original_span(source.span),
                        first_line=(original(source.first_line)
                                    if source.filename == "<inline>" else source.first_line))
                for source in prediction.sources
            ),
            calls=tuple(
                replace(call, span=original_span(call.span),
                        args=tuple(replace(arg, span=original_span(arg.span)) for arg in call.args))
                for call in prediction.calls
            ),
        )
    return replace(model, tables=tables, prediction=prediction)


def fit_sections(drafts, fits):
    """Fit-first and table-first documents each have one unambiguous direction."""
    if len(drafts) == 1:
        return (tuple(fits),)
    marks = [part.fit_mark for part in drafts]
    if marks[0]:
        if marks[-1] != len(fits):
            raise Diagnostic("E025", fits[marks[-1]].expr.span, "table_fit")
        pending = [0, *marks]
    else:
        pending = [*marks, len(fits)]
    sections, previous = [], ()
    for left, right in zip(pending, pending[1:]):
        if left != right:
            previous = tuple(fits[left:right])
        sections.append(previous)
    # Consecutive leading tables may share the first following section.
    if not sections[0]:
        first = next((v for v in sections if v), ())
        sections = [part or first for part in sections]
    return tuple(sections)


def _verify_cells(draft, fits, groups, missing, dynamic, row_range=None):
    columns = {k: i for i, k in enumerate(draft.columns)}
    responses = set()
    weights = set()
    for fit in fits:
        if fit.column in responses:
            raise Diagnostic("E020", fit.expr.span, fit.column)
        responses.add(fit.column)
        if fit.weight:
            weights.add(fit.weight)
        if fit.column not in columns or (fit.weight and fit.weight not in columns):
            absent = fit.column if fit.column not in columns else fit.weight
            raise Diagnostic("E021", draft.span, absent, related=fit.expr.span)
    if not responses:
        raise Diagnostic("E025", draft.span, "table_fit")
    if dynamic and dynamic not in columns:
        raise Diagnostic("E021", draft.span, dynamic)
    for name in groups:
        if name not in columns:
            raise Diagnostic("E021", draft.span, name)
    if responses.intersection(groups | weights):
        raise Diagnostic("E023", draft.span)
    weight_columns = sorted(columns[k] for k in weights)
    targets = [columns[k] for k in responses]
    valid = 0
    start, stop = (0, len(draft.rows)) if row_range is None else row_range
    for row, spans in zip(draft.rows[start:stop], draft.cell_spans[start:stop], strict=True):
        for w in weight_columns:
            if row[w] is not None and row[w] < 0:
                raise Diagnostic("E032", spans[w], draft.columns[w], related=draft.column_spans[w])
        if None in row:
            for i, value in enumerate(row):
                if value is not None:
                    continue
                name = draft.columns[i]
                if (missing == "error" or name in groups or name == dynamic
                        or (missing == "mask_response" and name not in responses)):
                    raise Diagnostic("E031", spans[i], name, related=draft.column_spans[i])
            if missing == "drop_row":
                continue
        valid += sum(row[i] is not None for i in targets)
    if not valid:
        raise Diagnostic("E031", draft.span)


def bind_tables(block, missing, *, dynamic=None, fits=None):
    """Validate against local columns; never let a missing field borrow another table's data."""
    drafts = block.tables
    if not drafts:
        if block.loss:
            raise Diagnostic("E025", block.loss_span, "loss")
        if block.plot_spec:
            raise Diagnostic("E025", block.plot_span, "plot_columns")
        return ()
    if len(block.rows)*len(block.columns) > MAX_CELLS:
        raise Diagnostic("E053", drafts[-1].span, "cells")
    groups = {p.group for p in block.parameters if p.binding == "group"}
    result = []
    width = size = 0
    local = fit_sections(drafts, block.fits if fits is None else fits)
    prediction = getattr(block, "prediction", None)
    for index, (draft, section) in enumerate(zip(drafts, local, strict=True), 1):
        selected = prediction.row_slice(index) if prediction is not None else None
        if prediction is not None:
            section = tuple(fit for fit in section if prediction.allows_fit(fit, index))
        if block.plot_spec and max(block.plot_spec.columns) > len(draft.columns):
            raise Diagnostic("E028", block.plot_span, "plot_columns", related=draft.span)
        if section or prediction is None:
            width += len(section)
            row_count = len(draft.rows) if selected is None else len(draft.rows[selected[0]:selected[1]])
            size += len(section)*row_count
            if width > 4096 or size > MAX_CELLS:
                raise Diagnostic("E053", draft.span, "responses")
            _verify_cells(draft, section, groups, missing, dynamic, selected)
        rows = tuple(draft.rows)
        row_numbers = draft.row_numbers or tuple(range(1, len(draft.rows)+1))
        source_lines = tuple(row[0].line for row in draft.cell_spans)
        masks = ()
        if draft.rules:
            from .language._selection import bind_masks
            masks = bind_masks(block, draft, section, row_numbers, selected, index-1)
        if selected is not None:
            start, stop = selected
            rows = rows[start:stop]
            row_numbers = row_numbers[start:stop]
            source_lines = source_lines[start:stop]
        result.append(DataBlock(
            index=index, columns=tuple(draft.columns), rows=rows, fits=section,
            name=draft.name, source=draft.source, start_line=draft.span.line,
            row_numbers=row_numbers, source_lines=source_lines,
            from_columns=draft.from_columns, explicit_rows=bool(draft.row_numbers),
            fit_masks=masks, selection=" ".join(rule.text for rule in draft.rules.values())))
    if (any(t.columns != tuple(block.columns) for t in result)
            or (prediction is not None and prediction.has_row_selection())):
        # This rectangular frame is solely for the pre-existing row/group bindings.
        # Scoring, masks, rendering and provenance use the unmodified local tables.
        block.rows.clear()
        for table in result:
            lookup = {k: i for i, k in enumerate(table.columns)}
            axes = tuple(lookup.get(col) for col in block.columns)
            block.rows.extend(tuple(row[i] if i is not None else None for i in axes) for row in table.rows)
    return tuple(result)


def verify_formula_columns(block, tables, definitions):
    """Resolve transitive column references in each response's own data context."""
    from .language._expression import identifiers

    if len(tables) <= 1:
        return
    inputs = set(block.columns)
    definitions = dict(definitions)
    cached = {}
    remaining = 1_000_000
    for table in tables:
        local = set(table.columns)
        responses = {fit.column for fit in table.fits}
        for fit in table.fits:
            if id(fit) not in cached:
                references = {}
                visited = set()
                pending = [fit.expr]
                while pending:
                    for node in identifiers(pending.pop()):
                        remaining -= 1
                        if remaining < 0:
                            raise Diagnostic("E053", node.span, "response_bindings")
                        name = node.value
                        if name in inputs:
                            references.setdefault(name, node.span)
                        if name in definitions and name not in visited:
                            visited.add(name)
                            pending.append(definitions[name])
                cached[id(fit)] = references
            for name, pos in cached[id(fit)].items():
                if name not in local:
                    raise Diagnostic("E021", pos, name)
                if name in responses:
                    raise Diagnostic("E023", pos, name, related=block.needed_columns[name])
