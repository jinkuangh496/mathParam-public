"""Parse one F9 declaration, table, or table row into values and structured details.

Public interface: parse_declaration(source, line, selected="") -> Declaration | None.
"""
from dataclasses import dataclass
from time import perf_counter
from unicodedata import normalize
import re

from . import statement_eval
from .language._bind import _definitions
from .language._expression import indexed
from .language._lex import CALCULUS, PARAM_METADATA, statements as lex_statements
from .language._syntax import KINDS, TableDraft, read_statements
from .prediction_editor import masked_source
from .logging_api import get_logger
from .model import Diagnostic, Parameter
from .presentation_syntax import extract

__all__ = ["Declaration", "parse_declaration"]

log = get_logger(__name__)
_LINE = re.compile(r"[^\r\n]*(?:\r\n|[\r\n]|\Z)")
_DECLARATION_KINDS = frozenset(("param", "batch", "given", "let", "table"))


@dataclass(frozen=True, slots=True)
class Declaration:
    """Values and structured source details for one F9 declaration selection."""

    kind: str
    text: str
    values: dict
    details: dict


@dataclass(frozen=True, slots=True)
class _Unit:
    tokens: tuple
    kind: str
    start_line: int
    end_line: int
    code: str
    text: str


def _source_lines(source):
    lines = []
    for match in _LINE.finditer(source):
        raw = match.group()
        if raw == "" and match.start() == len(source) and lines:
            break
        if raw.endswith("\r\n"):
            raw = raw[:-2]
        elif raw.endswith(("\r", "\n")):
            raw = raw[:-1]
        if not lines:
            raw = raw.removeprefix("\ufeff")
        lines.append(raw)
    return lines


def _normalized(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _metadata_key(token):
    if token.kind != "id":
        return None
    return PARAM_METADATA.get(token.keyword) or PARAM_METADATA.get(token.text)


def _is_batch(tokens):
    if _metadata_key(tokens[0]) is not None:
        return True
    return (
        len(tokens) > 1
        and tokens[1].kind == "id"
        and _metadata_key(tokens[1]) is not None
        and tokens[0].keyword in (KINDS | {"let"})
    )


def _unit_kind(tokens):
    head = tokens[0].keyword
    if head == "table":
        return "table"
    if _is_batch(tokens):
        return "batch"
    if head in ("given", "let"):
        return head
    if head in KINDS or head in ("row", "group"):
        return "param"
    return "other"


def _units(source, lines):
    result = []
    for tokens in lex_statements(source, phase="P7"):
        if len(tokens) < 2:
            continue
        start = tokens[0].span.line
        end = tokens[-2].span.end_line
        first = tokens[0].span
        last = tokens[-2].span
        if start == end:
            code = lines[start - 1][first.column - 1:last.end_column - 1]
        else:
            code = "\n".join((
                lines[start - 1][first.column - 1:],
                *lines[start:end - 1],
                lines[end - 1][:last.end_column - 1],
            ))
        text = "\n".join(lines[start - 1:end]).strip()
        result.append(_Unit(tuple(tokens), _unit_kind(tokens), start, end, code, text))
    return tuple(result)


def _locate_selected(source_lines, line, selected):
    source = "\n".join(source_lines)
    needle = _normalized(selected).strip()
    if not needle:
        return line, line
    locations = []
    cursor = 0
    while True:
        offset = source.find(needle, cursor)
        if offset < 0:
            break
        start = source.count("\n", 0, offset) + 1
        end = start + needle.count("\n")
        locations.append((start, end))
        cursor = offset + 1
    if not locations:
        raise ValueError("selection does not match the current source")
    containing = [item for item in locations if item[0] <= line <= item[1]]
    if containing:
        return containing[0]
    return min(locations, key=lambda item: abs(item[0] - line))


class _DeclarationPrediction:
    """Minimal syntax context for prediction-only given strings and table conditions."""

    def __init__(self):
        self.strings = {}

    def is_entry_token(self, _token):
        return False


def _declaration_source(source, units):
    blank = set()
    for unit in units:
        if unit.kind != "other":
            continue
        blank.update(range(unit.start_line, unit.end_line + 1))
    if not blank:
        return source
    output = []
    for number, match in enumerate(_LINE.finditer(source), 1):
        raw = match.group()
        if raw == "" and match.start() == len(source) and output:
            break
        if number in blank:
            raw = "".join(ch if ch in "\r\n" else " " for ch in raw)
        output.append(raw)
    return "".join(output)


def _read_block(source, units):
    source = _declaration_source(source, units)
    context = _DeclarationPrediction()
    return read_statements(source, "P10", prediction=context)


def _parameter_detail(parameter: Parameter, *, batch=False, batch_lines=None,
                      axes=None, elements=None):
    detail = {
        "kind": parameter.kind,
        "range": [parameter.lower, parameter.upper],
        "lower": parameter.lower,
        "upper": parameter.upper,
        "start": parameter.start,
        "initial": parameter.start,
        "has_start": parameter.start is not None,
        "has_initial": parameter.start is not None,
        "fixed": parameter.fixed,
        "choices": list(parameter.choices),
        "search": list(parameter.search) if parameter.search is not None else None,
        "decimals": parameter.decimals,
        "binding": parameter.binding,
        "group": parameter.group,
        "line": parameter.span.line,
        "end_line": parameter.span.end_line,
        "batch": batch,
    }
    if batch_lines:
        detail["batch_lines"] = dict(batch_lines)
    if axes is not None:
        detail["axes"] = [[axis.start, axis.stop - 1] for axis in axes]
    if elements is not None:
        detail["elements"] = list(elements)
    return detail


def _parameter_array_value(base, axes, parameters):
    lookup = {parameter.name: parameter for parameter in parameters}
    if any(parameter.start is None for parameter in parameters):
        return None

    def build(level, coordinates):
        if level == len(axes):
            parameter = lookup.get(indexed(base, coordinates))
            if parameter is None:
                raise ValueError(f"incomplete parameter array: {base}")
            return float(parameter.start)
        return [build(level + 1, (*coordinates, coordinate))
                for coordinate in axes[level]]

    return build(0, ())


def _given_value(block, name):
    axes = block.arrays.get(name)
    if axes is None:
        node = block.definitions.get(name)
        if node is None or node.op != "number":
            raise ValueError(f"given value unavailable: {name}")
        return float(node.value)
    if len(axes) > 2:
        raise ValueError(f"given array must be one- or two-dimensional: {name}")

    def build(level, coordinates):
        if level == len(axes):
            node = block.definitions.get(indexed(name, coordinates))
            if node is None or node.op != "number":
                raise ValueError(f"given value unavailable: {name}")
            return float(node.value)
        return [build(level + 1, (*coordinates, coordinate))
                for coordinate in axes[level]]

    return build(0, ())


def _constant_environment(block):
    values = {}
    sources = {}
    param_names = {name for name, _ in block.param_data.get("names", ())}
    parameter_names = {parameter.name for parameter in block.parameters}
    for name in block.declarations:
        if name in block.derived_names:
            continue
        if name not in block.arrays and name not in block.definitions:
            continue
        if name in param_names or name in parameter_names:
            continue
        try:
            values[name] = _given_value(block, name)
        except ValueError:
            continue
        sources[name] = "given"

    for key, symbol in (("upper", "paramUpper"), ("lower", "paramLower"),
                        ("start", "paramStart"), ("decimals", "paramDecimals")):
        if key in block.param_data:
            values[symbol] = [float(item) for item in block.param_data[key]]
            sources[symbol] = "given"
            if key == "start" and block.param_origins.get("start", ("",))[0] == "paraminitial":
                values["paramInitial"] = list(values[symbol])
                sources["paramInitial"] = "given"
    return values, sources


def _required_names(expression, declared):
    required = set()

    def walk(node, bound):
        op = node.op
        if op == "local":
            return
        if op == "name":
            name = node.value
            if name not in bound and not (name == "i" and name not in declared):
                required.add(name)
            return
        if op == "_index":
            if node.value not in bound:
                required.add(node.value)
            for child in node.args:
                walk(child, bound)
            return
        if op in CALCULUS:
            local = node.value
            walk(node.args[0], bound | {local})
            for child in node.args[1:]:
                walk(child, bound)
            return
        if op == "_each":
            local = node.value
            body, low, high = node.args
            walk(low, bound)
            walk(high, bound)
            walk(body, bound | {local})
            return
        for child in node.args:
            walk(child, bound)

    walk(expression, frozenset())
    return required


def _let_state(block, units, *, dry):
    let_units = {}
    for unit in units:
        if unit.kind != "let" or len(unit.tokens) < 3 or unit.tokens[1].kind != "id":
            continue
        let_units[normalize("NFC", unit.tokens[1].text)] = unit
    values, sources = _constant_environment(block)
    results = {}
    constants = {}
    missing = {}
    dependencies = {}
    declared = set(block.declarations)
    for name, expression in _definitions(block):
        if name not in block.derived_names or "[" in name:
            continue
        required = _required_names(expression, declared)
        dependencies[name] = tuple(sorted(required))
        absent = sorted(item for item in required if item not in values)
        if absent:
            missing[name] = tuple(absent)
            continue
        unit = let_units.get(name)
        if unit is None or dry:
            continue
        _, value = statement_eval.evaluate(unit.text, {}, values)
        results[name] = value
        values[name] = value
        constant = all(sources.get(item, "unresolved") in ("given", "constant") for item in required)
        constants[name] = constant
        sources[name] = "constant"
    return results, constants, missing, dependencies


def _table_rows(table: TableDraft):
    if table.from_columns:
        return ()
    return tuple(spans[0].line for spans in table.cell_spans)


def _table_for_unit(block, unit):
    for table in block.tables:
        if unit.start_line <= table.span.line <= unit.end_line:
            return table
    raise ValueError("table declaration unavailable")


def _table_index(block, table):
    return block.tables.index(table) + 1


def _table_detail(block, unit, table, column, column_index):
    index = _table_index(block, table)
    rows = _table_rows(table)
    row_numbers = list(table.row_numbers) if table.row_numbers else list(range(1, len(table.rows) + 1))
    return {
        "kind": "table_column",
        "table": table.name or f"table {index}",
        "table_index": index,
        "table_name": table.name or None,
        "source": table.source or None,
        "column": column,
        "column_index": column_index,
        "columns": list(table.columns),
        "rows": len(table.rows),
        "row_numbers": row_numbers,
        "row_lines": list(rows),
        "start_line": unit.start_line,
        "end_line": unit.end_line,
        "line": unit.start_line,
        "from_columns": table.from_columns,
    }


def _add_table(values, details, block, unit, table, row_indices=None):
    if row_indices is None or len(row_indices) > 1:
        selected = range(len(table.rows)) if row_indices is None else tuple(row_indices)
        row_lines = _table_rows(table)
        for position, column in enumerate(table.columns):
            values[column] = [table.rows[row][position] for row in selected]
            detail = _table_detail(block, unit, table, column, position + 1)
            if row_indices is not None:
                detail.update(
                    kind="table_rows",
                    rows=len(selected),
                    row_indices=[row + 1 for row in selected],
                    row_lines=[row_lines[row] for row in selected],
                )
            else:
                detail["missing"] = sum(table.rows[row][position] is None for row in selected)
            details[column] = detail
        return

    row = row_indices[0]
    line = _table_rows(table)[row]
    row_number = table.row_numbers[row] if table.row_numbers else row + 1
    table_index = _table_index(block, table)
    for position, column in enumerate(table.columns):
        cell = table.rows[row][position]
        values[column] = cell
        details[column] = {
            "kind": "table_cell",
            "table": table.name or f"table {table_index}",
            "table_index": table_index,
            "table_name": table.name or None,
            "source": table.source or None,
            "column": column,
            "column_index": position + 1,
            "columns": list(table.columns),
            "row": row + 1,
            "row_index": row + 1,
            "row_number": row_number,
            "line": line,
            "start_line": unit.start_line,
            "end_line": unit.end_line,
            "missing": cell is None,
            "value": cell,
        }


def _add_parameters(values, details, block, unit):
    parameters = [
        parameter for parameter in block.parameters
        if unit.start_line <= parameter.span.line <= unit.end_line and not parameter.inferred
    ]
    by_array = {}
    for parameter in parameters:
        if "[" in parameter.name:
            base = parameter.name.partition("[")[0]
            axes = block.arrays.get(base)
            if axes is not None:
                by_array.setdefault(base, (axes, []))[1].append(parameter)
                continue
        details[parameter.name] = _parameter_detail(parameter)
        if parameter.start is not None:
            values[parameter.name] = float(parameter.start)
    for base, (axes, members) in by_array.items():
        details[base] = _parameter_detail(
            members[0],
            axes=axes,
            elements=[parameter.name for parameter in members],
        )
        value = _parameter_array_value(base, axes, members)
        if value is not None:
            values[base] = value
    return parameters


def _add_batch(values, details, block):
    names = block.param_data.get("names", ())
    parameters = {parameter.name: parameter for parameter in block.parameters}
    batch_lines = {
        key: span.line
        for key, span in block.param_spans.items()
        if key in ("names", "upper", "lower", "start", "decimals")
    }
    for name, _span in names:
        parameter = parameters.get(name)
        if parameter is None:
            continue
        details[name] = _parameter_detail(parameter, batch=True, batch_lines=batch_lines)
        if parameter.start is not None:
            values[name] = float(parameter.start)


def _value_shape(value):
    shape = []
    current = value
    while isinstance(current, list):
        shape.append(len(current))
        current = current[0] if current else None
    return tuple(shape)


def _add_given(values, details, block, unit):
    if len(unit.tokens) < 2 or unit.tokens[1].kind != "id":
        raise ValueError("given declaration unavailable")
    name = normalize("NFC", unit.tokens[1].text)
    prediction = getattr(block, "prediction", None)
    strings = getattr(prediction, "strings", {})
    if name in strings:
        value = strings[name]
        details[name] = {
            "kind": "given",
            "value": value,
            "text": True,
            "array": False,
            "shape": [],
            "line": unit.start_line,
            "end_line": unit.end_line,
        }
        return
    value = _given_value(block, name)
    values[name] = value
    detail = {
        "kind": "given",
        "value": value,
        "array": name in block.arrays,
        "shape": list(_value_shape(value)),
        "line": unit.start_line,
        "end_line": unit.end_line,
    }
    if name in block.arrays:
        detail["axes"] = [[axis.start, axis.stop - 1] for axis in block.arrays[name]]
    details[name] = detail


def _add_let(values, details, unit, state):
    if len(unit.tokens) < 2 or unit.tokens[1].kind != "id":
        raise ValueError("let declaration unavailable")
    name = normalize("NFC", unit.tokens[1].text)
    results, constants, missing, dependencies = state
    evaluated = name in results
    detail = {
        "kind": "let",
        "definition": unit.text,
        "evaluated": evaluated,
        "constant": constants.get(name, False),
        "value": results.get(name),
        "dependencies": list(dependencies.get(name, ())),
        "missing": list(missing.get(name, ())),
        "line": unit.start_line,
        "end_line": unit.end_line,
    }
    details[name] = detail
    if evaluated:
        values[name] = results[name]


def _selection_covers(selected, unit):
    return _normalized(unit.code).strip() in _normalized(selected).strip()


def _selection_region_text(lines, start, end):
    return "\n".join(lines[start - 1:end]).strip()


def _table_rows_in_selection(lines, table, start, end):
    row_lines = _table_rows(table)
    row_lookup = {line: index for index, line in enumerate(row_lines)}
    selected = []
    for line_number in range(start, end + 1):
        text = lines[line_number - 1].strip()
        if not text or text.startswith("#"):
            continue
        if line_number not in row_lookup:
            return None
        index = row_lookup[line_number]
        if not selected or selected[-1] != index:
            selected.append(index)
    return tuple(selected) if selected else None


def parse_declaration(source: str, line: int, selected: str = "", *, dry=False) -> Declaration | None:
    """Parse the declaration or table row selected at one-based ``line``.

    ``values`` contains only declared constants, explicit initial values, table
    columns/cells, and constant-closed ``let`` results. Parameter-dependent or
    otherwise unresolved lets remain in ``details`` only. Missing initial values
    also remain in ``details``. Missing table cells stay as ``None`` so later
    single-statement evaluation ignores unrelated invalid variables.
    """
    started = perf_counter()
    try:
        if not isinstance(source, str):
            raise ValueError("source must be a string")
        if isinstance(line, bool) or not isinstance(line, int):
            raise ValueError("line must be a one-based integer")
        if not isinstance(selected, str):
            raise ValueError("selected must be a string")
        lines = _source_lines(source)
        if not 1 <= line <= len(lines):
            raise ValueError("line is outside the current source")
        log.debug("declaration parse start line=%d selection=%s", line, bool(selected.strip()))
        masked, _specs = extract(source)
        masked = masked_source(masked)
        units = _units(masked, lines)
        has_selection = bool(selected.strip())
        selection_text = _normalized(selected).strip()

        if has_selection:
            start, end = _locate_selected(lines, line, selected)
            overlapping = [
                unit for unit in units
                if not (unit.end_line < start or unit.start_line > end)
            ]
            declarations = [unit for unit in overlapping if unit.kind in _DECLARATION_KINDS]
            if not declarations:
                log.debug("declaration parse ignored non-declaration selection line=%d", line)
                return None
            if len(declarations) != len(overlapping):
                raise ValueError("selection must contain complete declarations only")
            covered = [unit for unit in declarations if _selection_covers(selected, unit)]
            uncovered = [unit for unit in declarations if unit not in covered]
            if not covered:
                if len(declarations) != 1 or declarations[0].kind != "table":
                    raise ValueError("selection must cover a complete declaration")
                uncovered = declarations
            if uncovered and (len(declarations) != 1 or declarations[0].kind != "table"):
                raise ValueError("selection must cover complete declarations")
        else:
            unit = next(
                (item for item in units if item.start_line <= line <= item.end_line),
                None,
            )
            if unit is None or unit.kind not in _DECLARATION_KINDS:
                log.debug("declaration parse ignored line=%d", line)
                return None
            declarations = [unit]
            covered = [unit]
            uncovered = []
            start = end = line

        block = _read_block(masked, units)
        values = {}
        details = {}
        table_target = None

        if uncovered:
            unit = uncovered[0]
            table = _table_for_unit(block, unit)
            region = _selection_region_text(lines, start, end)
            if _normalized(selected).strip() != _normalized(region):
                raise ValueError("selection must cover complete table rows")
            rows = _table_rows_in_selection(lines, table, start, end)
            if not rows:
                raise ValueError("selection must cover a complete table")
            table_target = (unit, table, rows)
            covered = [unit]

        if len(covered) == 1 and covered[0].kind == "table" and table_target is None:
            unit = covered[0]
            table = _table_for_unit(block, unit)
            if has_selection:
                table_target = (unit, table, None)
            else:
                if line == unit.start_line or line == unit.end_line:
                    table_target = (unit, table, None)
                else:
                    row_lines = _table_rows(table)
                    rows = tuple(index for index, row_line in enumerate(row_lines)
                                 if row_line == line)
                    if rows:
                        table_target = (unit, table, rows)
                    else:
                        raw = lines[line - 1].strip()
                        if not raw or raw.startswith("#"):
                            log.debug("declaration parse ignored table comment line=%d", line)
                            return None
                        table_target = (unit, table, None)

        let_state = None
        if any(unit.kind == "let" for unit in covered):
            let_state = _let_state(block, units, dry=dry)

        for unit in covered:
            if unit.kind == "param":
                _add_parameters(values, details, block, unit)
            elif unit.kind == "batch":
                _add_batch(values, details, block)
            elif unit.kind == "given":
                _add_given(values, details, block, unit)
            elif unit.kind == "let":
                _add_let(values, details, unit, let_state)
            elif unit.kind == "table" and table_target is None:
                table = _table_for_unit(block, unit)
                _add_table(values, details, block, unit, table)

        if table_target is not None:
            unit, table, rows = table_target
            _add_table(values, details, block, unit, table, rows)

        if len(covered) != 1 or table_target is not None and table_target[2] is not None:
            kind = "multiple" if len(covered) != 1 else (
                "table_row" if len(table_target[2]) == 1 else "table_rows"
            )
        else:
            unit = covered[0]
            if unit.kind == "param":
                parameters = _add_parameters({}, {}, block, unit)
                kind = parameters[0].kind if parameters else unit.tokens[0].keyword
            else:
                kind = unit.kind

        if (
            len(covered) == 1
            and (table_target is None or table_target[2] is None)
        ):
            text = covered[0].text
        elif table_target is not None and not has_selection and table_target[2] is not None:
            text = lines[line - 1].strip()
        elif has_selection:
            text = selection_text
        else:
            text = lines[line - 1].strip()

        log.debug(
            "declaration parse completed line=%d kind=%s values=%d elapsed=%.6f",
            line, kind, len(values), perf_counter() - started,
        )
        return Declaration(kind=kind, text=text, values=values, details=details)
    except ValueError as issue:
        log.info("declaration rejected line=%s reason=%s", line, issue)
        raise
    except Diagnostic as issue:
        message = f"{issue.code}: {issue.detail}" if issue.detail else issue.code
        log.info("declaration rejected line=%s code=%s detail=%s", line, issue.code, issue.detail)
        raise ValueError(message) from None
    except Exception as issue:
        log.exception("declaration parsing failed")
        raise ValueError(str(issue) or type(issue).__name__) from None
