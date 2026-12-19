"""Pure editor operations: line comments, one-click formatting and parameter insertion."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import math
import re

from .language._lex import (
    FUNCTION_OPS, FUNCTIONS, P7_FUNCTIONS, PARAM_METADATA, Token, _name_part, _name_start, _tokens,
)
from .language._syntax import KINDS
from .logging_api import get_logger
from .model import Diagnostic
from .prediction_editor import fence_at, masked_source, python_fences, safe_book_blocks

log = get_logger(__name__)
_CALLS = FUNCTIONS | P7_FUNCTIONS | set(FUNCTION_OPS) | {"√"}


@dataclass(frozen=True, slots=True)
class TextEdit:
    start: int
    stop: int
    before: str
    after: str
    changed_lines: int


@dataclass(frozen=True, slots=True)
class FormatResult:
    source: str
    skipped_lines: tuple[int, ...] = ()
    changed: bool = False


def _line_records(source: str):
    records = []
    for match in re.finditer(r"[^\r\n]*(?:\r\n|\r|\n|\Z)", source):
        if match.start() == match.end() == len(source) and source:
            break
        raw = match.group()
        body = raw.rstrip("\r\n")
        records.append((match.start(), match.end(), body, raw[len(body):]))
    if not records:
        records.append((0, 0, "", ""))
    return records


def line_range(source: str, start: int, stop: int) -> tuple[int, int]:
    """Inclusive physical line indices for a selection; a terminal column zero does not add a line."""
    records = _line_records(source)
    if start == stop:
        for i, (a, b, _, _) in enumerate(records):
            if a <= start < b or i == len(records) - 1:
                return i, i
    first = 0
    last = len(records) - 1
    for i, (a, b, _, _) in enumerate(records):
        if a <= start:
            first = i
        if a < stop <= b or (stop == b and a < stop):
            last = i
    if last > first:
        a = records[last][0]
        if stop == a:
            last -= 1
    return first, max(first, last)


def edit_comments(source: str, start: int, stop: int, *, comment: bool) -> TextEdit:
    """Add or remove line-leading comments without touching string-internal hashes."""
    records = _line_records(source)
    first, last = line_range(source, start, stop)
    protected = _protected_lines(source)
    changed = 0
    described = []
    for index, (_, _, body, ending) in enumerate(records[first:last+1], first + 1):
        if index in protected:
            described.append(body + ending)
            continue
        indent_len = len(body) - len(body.lstrip(" \t"))
        indent, rest = body[:indent_len], body[indent_len:]
        updated = rest
        if comment:
            if not rest.startswith("#"):
                updated = "# " + rest
        elif rest.startswith("# "):
            updated = rest[2:]
        elif rest.startswith("#"):
            updated = rest[1:]
        if updated != rest:
            changed += 1
        described.append(indent + updated + ending)
    kept = sum(1 for line in protected if first + 1 <= line <= last + 1)
    if kept:
        log.debug("comment editing preserved python lines=%d", kept)
    a = records[first][0]
    b = records[last][1]
    return TextEdit(a, b, source[a:b], "".join(described), changed)


def _protected_lines(source: str) -> set[int]:
    if "```" not in source:
        return set()
    total = len(_line_records(source))
    protected: set[int] = set()
    for fence in python_fences(source):
        end = fence.close_line if fence.close_line is not None else total
        protected.update(range(fence.open_line, max(fence.open_line, end) + 1))
    return protected


def _split_comment(line: str) -> tuple[str, str]:
    quote = None
    escaped = False
    for i, ch in enumerate(line):
        if quote:
            if quote == '"' and ch == "\\" and not escaped:
                escaped = True
                continue
            if ch == quote and not escaped:
                quote = None
            escaped = False
        elif ch in ('"', "`"):
            quote = ch
        elif ch == "#":
            return line[:i], line[i:]
    return line, ""


def _tokenize(line: str, number: int) -> list[Token]:
    tokens = list(_tokens(line, number, True))
    return [
        Token(token.kind,
              line[token.span.column-1:token.span.end_column-1]
              if token.kind in ("string", "quoted") else token.text,
              token.span, token.leading)
        for token in tokens
    ]


def _unary(tokens, index):
    token = tokens[index]
    if token.kind not in ("+", "-"):
        return False
    if index == 0:
        return True
    previous = tokens[index - 1]
    return (previous.kind in ("(", "[", ",", "=", "<", ">", "<=", ">=", "+", "-", "*", "/", "^", "@", ":", "..")
            or previous.keyword in ("in", "start", "search", "as", "decimals"))


def _render_tokens(tokens: list[Token]) -> str:
    if not tokens:
        return ""
    binary = {"+", "-", "*", "/", "^", "=", "<", ">", "<=", ">=", "@"}
    out = []
    previous = None
    previous_unary = False
    for i, token in enumerate(tokens):
        unary = _unary(tokens, i)
        text = token.text
        if previous is None:
            out.append(text)
        else:
            index = (token.kind == "[" and previous.kind in ("id", "quoted")
                     and previous.keyword not in {"in", "as", "search", "of", "table", "rows", "行号", "fitrows", "fitwhere", "source", "来源",
                                                  "minimize", "maximize", "require", "show", "solve"})
            no_before = (index or text in (")", "]", ",", ":", "..")
                         or previous.kind in ("(", "[", ":", "..") or previous_unary)
            no_after = previous.kind == ","
            if token.kind == "=" and previous.kind == "=":
                space = ""
            elif token.keyword in _CALLS or previous.keyword in _CALLS:
                space = " "
            elif no_before:
                space = ""
            elif no_after:
                space = " "
            elif unary:
                space = "" if previous.kind in ("(", "[", ":") or previous_unary else " "
            elif token.kind in binary or previous.kind in binary:
                space = " "
            elif token.kind == "(" and previous.keyword == "table":
                space = " "
            else:
                space = " "
            out.append(space + text)
        previous = token
        previous_unary = unary
    return "".join(out).strip()


def _depth_delta(tokens) -> int:
    return sum(token.kind in ("(", "[") for token in tokens) - sum(
        token.kind in (")", "]") for token in tokens
    )


def _metadata_row(line: str, number: int):
    tokens = _tokenize(line, number)
    if not tokens:
        return None
    first = tokens[0]
    if first.keyword == "paramnames":
        type_kind = ""
        metadata = first
        start = 1
    elif first.keyword in ("real", "whole", "integer") and len(tokens) > 1:
        meta_key = PARAM_METADATA.get(tokens[1].keyword)
        if meta_key is None or meta_key == "names":
            return None
        type_kind = first.text
        metadata = tokens[1]
        start = 2
    else:
        return None
    if start >= len(tokens) or tokens[start].keyword not in ("as",) and tokens[start].kind != "=":
        return None
    binding = tokens[start].text
    match = re.search(r"\[(.*)\]", line)
    if start + 1 >= len(tokens) or tokens[start + 1].kind != "[" or match is None:
        return None
    inner = match.group(1).strip()
    if not inner:
        return None
    cells = ([part.strip() for part in inner.split(",")]
             if "," in inner else [part for part in re.split(r"[ \t]+", inner) if part])
    if any(not cell for cell in cells):
        return None
    return type_kind, metadata.text, binding, cells, metadata.keyword == "paramnames"


def _align_metadata(lines: list[str], numbers: list[int], protected=()):
    parsed = {}
    for index, (line, number) in enumerate(zip(lines, numbers)):
        if number in protected:
            continue
        body = line.rstrip("\r\n")
        ending = line[len(body):]
        code, comment = _split_comment(body)
        try:
            row = _metadata_row(code, number)
        except Diagnostic:
            row = None
        if row is not None:
            parsed[index] = (row, comment, ending)
    if not parsed:
        return lines
    columns = max(len(row[3]) for row, _comment, _ending in parsed.values())
    widths = [0] * columns
    prefixes = []
    for (type_kind, metadata_text, binding, cells, _), _comment, _ending in parsed.values():
        prefix = (type_kind + " " if type_kind else "") + metadata_text
        prefixes.append(len(prefix))
        for i in range(columns):
            widths[i] = max(widths[i], len(cells[i]) if i < len(cells) else 0)
    prefix_width = max(prefixes)
    result = list(lines)
    for index, ((type_kind, metadata_text, binding, cells, is_names), comment, ending) in parsed.items():
        prefix = (type_kind + " " if type_kind else "") + metadata_text
        padded = []
        for i, width in enumerate(widths):
            cell = cells[i] if i < len(cells) else ""
            padded.append(cell.ljust(width) if is_names else cell.rjust(width))
        code = prefix.ljust(prefix_width) + " " + binding + " [" + ", ".join(padded) + "]"
        indent = lines[index][:len(lines[index])-len(lines[index].lstrip())]
        result[index] = indent + code + (("  " + comment) if comment else "") + ending
    return result


def _separate_declaration(line: str, number: int):
    tokens = _tokenize(line, number)
    if not tokens or tokens[0].keyword not in ("real", "whole", "integer"):
        return None
    in_index = next((i for i, token in enumerate(tokens) if token.keyword == "in"), None)
    if in_index is None:
        return None
    close = next((i for i in range(in_index + 1, len(tokens))
                  if tokens[i].kind == "]"), None)
    if close is None:
        return None
    start_index = next((i for i, token in enumerate(tokens) if token.keyword == "start"), None)
    decimals_index = next((i for i, token in enumerate(tokens) if token.keyword == "decimals"), None)
    if start_index is None and decimals_index is None:
        return None
    prefix = _render_tokens(tokens[:in_index])
    end_bounds = start_index if start_index is not None else decimals_index
    bounds = _render_tokens(tokens[in_index:end_bounds])
    start = ""
    decimals = ""
    if start_index is not None:
        end = decimals_index if decimals_index is not None else len(tokens)
        start = _render_tokens(tokens[start_index:end])
    if decimals_index is not None:
        decimals = _render_tokens(tokens[decimals_index:])
    return prefix, bounds, start, decimals


def _align_declarations(lines: list[str], numbers: list[int], protected=()):
    entries = {}
    for index, (line, number) in enumerate(zip(lines, numbers)):
        if number in protected:
            continue
        body = line.rstrip("\r\n")
        ending = line[len(body):]
        code, comment = _split_comment(body)
        try:
            row = _separate_declaration(code, number)
        except Diagnostic:
            row = None
        if row is not None:
            entries[index] = (row, comment, ending)
    if not entries:
        return lines
    groups = []
    for index in sorted(entries):
        if groups and index == groups[-1][-1] + 1:
            groups[-1].append(index)
        else:
            groups.append([index])
    result = list(lines)
    for group in groups:
        if len(group) < 2:
            continue
        rows = [entries[i][0] for i in group]
        p_width = max(len(row[0]) for row in rows)
        b_width = max(len(row[1]) for row in rows)
        s_width = max(len(row[2]) for row in rows)
        for index, (prefix, bounds, start, decimals) in zip(group, rows):
            code = prefix.ljust(p_width) + " " + bounds.ljust(b_width)
            if start:
                code += " " + start.ljust(s_width)
            if decimals:
                code += " " + decimals
            comment = entries[index][1]
            ending = entries[index][2]
            indent = lines[index][:len(lines[index])-len(lines[index].lstrip())]
            result[index] = indent + code.rstrip() + (("  " + comment) if comment else "") + ending
    return result


def _is_question_header(line: str) -> bool:
    stripped = line.lstrip(" \t\ufeff")
    return bool(re.match(r"(?i)(question|model|问题|模型)(?:\s|\"|$)", stripped))


def _table_cells(raw: str, columns: int):
    raw = raw.strip()
    comma = "," in raw
    if comma:
        parts = [part.strip() for part in raw.split(",")]
        return parts, "comma"
    has_tab, has_space = "\t" in raw, " " in raw
    if has_tab and has_space:
        raise Diagnostic("E030", detail="mixed_delimiter")
    mode = "tab" if has_tab else "space"
    parts = [part for part in re.split(r"[ \t]+", raw) if part]
    return parts, mode


def _format_block(block_text: str, first_line: int):
    records = _line_records(block_text)
    protected_local = set()
    for fence in python_fences(block_text):
        end = fence.close_line if fence.close_line is not None else len(records)
        protected_local.update(range(fence.open_line, max(fence.open_line, end) + 1))
    # Result blocks have their own grammar (percentages, series, nested styles).
    # Keep their code and inline comments verbatim except for structural indentation.
    from .presentation_syntax import extract
    from .language.editor import _scan
    result_indent = {}
    try:
        specs = extract(block_text)[1]
    except Diagnostic:
        specs = ()
    for spec in specs:
        depth = 0
        for number in range(spec["line"],spec["end_line"]+1):
            line = records[number-1][2]
            tokens = tuple(_scan(line,0,len(line)))
            leading = int(bool(tokens) and tokens[0].kind=="]")
            result_indent[number] = max(0,depth-leading)
            depth += sum((t.kind=="[")-(t.kind=="]") for t in tokens)
    protected_global = {first_line + line - 1 for line in protected_local | set(result_indent)}
    first_code = next((body for index, (_, _, body, _) in enumerate(records, 1)
                       if index not in protected_local and body.strip()
                       and not body.lstrip().startswith("#")), "")
    question = _is_question_header(first_code)
    body_indent = "    " if question else ""
    skipped = []
    result = []
    table = None
    line_numbers = [first_line + i for i in range(len(records))]

    def flush_table():
        nonlocal table
        if not table:
            return
        header_index, columns, mode, rows = table
        table = None
        if not rows:
            return
        widths = [0] * columns
        for cells, _, _, _ in rows:
            for i in range(columns):
                widths[i] = max(widths[i], len(cells[i]) if i < len(cells) else 0)
        for cells, index, ending, comment in rows:
            if mode == "tab":
                text = "\t".join(cells[i] if i < len(cells) else "" for i in range(columns))
            else:
                joiner = ", " if mode == "comma" else " "
                text = joiner.join((cells[i] if i < len(cells) else "").rjust(widths[i])
                                   for i in range(columns))
            result[index] = body_indent + "    " + text.rstrip() + (("  " + comment) if comment else "") + ending

    for index, (_, _, original, _) in enumerate(records):
        line_no = first_line + index
        raw_no_eol = original
        stripped = raw_no_eol.strip()
        ending = records[index][3]
        if index + 1 in protected_local:
            result.append(raw_no_eol + ending)
            continue
        if not stripped:
            result.append(ending)
            continue
        if index+1 in result_indent:
            result.append(body_indent+"    "*result_indent[index+1]+stripped+ending)
            continue
        if table is not None:
            if stripped.startswith("]"):
                result.append(body_indent + stripped + ending)
                flush_table()
                continue
            code, comment = _split_comment(raw_no_eol)
            try:
                tokens = _tokenize(code, line_no)
                cells, detected = _table_cells(code, table[1])
            except (Diagnostic, ValueError):
                result.append(body_indent + stripped + ending)
                skipped.append(line_no)
                continue
            if len(cells) != table[1]:
                result.append(body_indent + stripped + ending)
                skipped.append(line_no)
                continue
            if table[2] is None:
                table[2] = detected
            elif table[2] != detected:
                result.append(body_indent + stripped + ending)
                skipped.append(line_no)
                continue
            table[3].append((cells, len(result), ending, comment))
            result.append(body_indent + stripped + ending)
            continue
        code, comment = _split_comment(raw_no_eol)
        if not code.strip():
            result.append(comment + ending)
            continue
        try:
            tokens = _tokenize(code, line_no)
        except Diagnostic:
            result.append(body_indent + stripped + ending)
            skipped.append(line_no)
            continue
        try:
            metadata_row = _metadata_row(code, line_no)
        except Diagnostic:
            metadata_row = None
        if metadata_row is not None:
            text = body_indent + code.strip()
            if comment:
                text += "  " + comment
            result.append(text + ending)
            continue
        if _depth_delta(tokens) != 0 and tokens[0].keyword != "table":
            # Keep continuation indentation. Only separate function tokens.
            edits = set()
            for token in tokens:
                if token.keyword in _CALLS:
                    for p in (token.span.column-1, token.span.end_column-1):
                        if 0 < p < len(code) and not code[p-1].isspace() and not code[p].isspace():
                            edits.add(p)
            for p in sorted(edits, reverse=True):
                code = code[:p]+" "+code[p:]
            result.append(code + comment + ending)
            skipped.append(line_no)
            continue
        normalized = _render_tokens(tokens)
        if tokens[0].keyword == "table":
            open_paren = next((i for i, token in enumerate(tokens) if token.kind == "("), None)
            close_paren = next((i for i, token in enumerate(tokens)
                                if open_paren is not None and i > open_paren and token.kind == ")"), None)
            if open_paren is not None and close_paren is not None:
                columns = 1 + sum(token.kind == "," for token in tokens[open_paren+1:close_paren])
                if _depth_delta(tokens) > 0:
                    text = body_indent + normalized
                    if comment:
                        text += "  " + comment
                    result.append(text + ending)
                    table = [index, columns, None, []]
                    continue
        indent = "" if _is_question_header(code) else body_indent
        text = indent + normalized
        if comment:
            text += "  " + comment
        result.append(text + ending)
    if table is not None:
        flush_table()
    result = _align_metadata(result, line_numbers, protected_global)
    result = _align_declarations(result, line_numbers, protected_global)
    return "".join(result), skipped


def format_source(source: str) -> FormatResult:
    """Format parseable blocks and report unreadable source lines without rewriting them."""
    from .ode_input import compile_model

    try:
        blocks = safe_book_blocks(source)
    except Diagnostic:
        return FormatResult(source, tuple(
            i for i, line in enumerate(source.splitlines(), 1) if line.strip()
        ), False)
    skipped = []
    chunks = []
    preserved = 0
    for first, text in blocks:
        preserved += len(_protected_lines(text))
        formatted, local_skipped = _format_block(text, first)
        skipped.extend(local_skipped)
        original_ok = formatted_ok = False
        original_print = formatted_print = None
        try:
            original_print = compile_model(text).fingerprint
            original_ok = True
        except Diagnostic:
            pass
        try:
            formatted_print = compile_model(formatted).fingerprint
            formatted_ok = True
        except Diagnostic:
            pass
        if original_ok and (not formatted_ok or original_print != formatted_print):
            formatted = text
            skipped.extend(first + i for i, line in enumerate(text.splitlines()) if line.strip())
        chunks.append(formatted)
    output = "".join(chunks)
    if preserved:
        original = tuple(source[f.protected_start:f.protected_end] for f in python_fences(source))
        formatted = tuple(output[f.protected_start:f.protected_end] for f in python_fences(output))
        if original != formatted:
            log.warning("format cancelled because Python source boundaries would change")
            return FormatResult(source, tuple(sorted(_protected_lines(source))), False)
        log.debug("format preserved fenced python lines=%d", preserved)
    return FormatResult(output, tuple(sorted(set(skipped))), output != source)


def insert_parameter_code(source: str, cursor: int, body: list[str]) -> tuple[TextEdit, bool]:
    """Insert generated definitions under the current question; fall back to the caret."""
    records = _line_records(source)
    cursor = max(0, min(len(source), cursor))
    line = 0
    for i, (a, b, _, _) in enumerate(records):
        if a <= cursor < b or i == len(records) - 1:
            line = i
            break
    found = None
    for block_start, text in safe_book_blocks(source):
        block_end = block_start + text.count("\n")
        if block_start <= line + 1 <= block_end:
            local = text.splitlines()
            scan = masked_source(text).splitlines()
            for offset, text_line in enumerate(scan):
                if _is_question_header(text_line):
                    found = block_start + offset
            break
    if found is not None:
        index = found - 1
        question_body = records[index][2]
        visible_question = question_body.removeprefix("\ufeff")
        body_indent = (
            visible_question[:len(visible_question) - len(visible_question.lstrip(" \t"))]
            + "    "
        )
        insert_at = records[index][1]
        prefix = "" if insert_at == 0 or source[insert_at-1:insert_at] in "\r\n" else "\n"
        text = prefix + "".join(body_indent + entry + "\n" for entry in body)
        return TextEdit(insert_at, insert_at, "", text, len(body)), True
    protected = fence_at(source, cursor)
    if protected is not None:
        target = protected.header_start if protected.entry else protected.protected_end
        log.info("parameter insert moved outside python fence cursor=%d target=%d", cursor, target)
    else:
        target = cursor
    prefix = "" if target == 0 or source[target-1:target] in "\r\n" else "\n"
    text = prefix + "\n".join(body) + "\n"
    return TextEdit(target, target, "", text, len(body)), False


def _number(text: str):
    try:
        value = float(text.strip())
    except (TypeError, ValueError):
        raise ValueError("number") from None
    if not math.isfinite(value):
        raise ValueError("number")
    return value


def _identifier(text: str) -> bool:
    if not text or not _name_start(text[0]) or any(not _name_part(ch) for ch in text[1:]):
        return False
    return text.casefold() not in {
        "real", "whole", "integer", "binary", "choice", "param", "require", "as",
        "paramnames", "paramupper", "paramlower", "paramstart", "paraminitial", "paramdecimals",
    }


def _on_grid(value: float, decimals: int) -> bool:
    try:
        scaled = Decimal(str(value)) * (Decimal(10) ** decimals)
    except InvalidOperation:
        return False
    return scaled == scaled.to_integral_value()


def _format_number(value: float) -> str:
    if value == 0:
        return "0"
    if value.is_integer() and abs(value) < 1e16:
        return str(int(value))
    return repr(float(value))


def validate_parameter_table(rows: list[list[str]]):
    """Validate five table rows and return normalized columns or per-cell errors."""
    if len(rows) != 5 or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("rows")
    count = len(rows[0]) - 1
    if count < 1:
        raise ValueError("count")
    errors = []
    names, upper, lower, start, decimals = [], [], [], [], []
    seen = set()
    for column in range(1, count + 1):
        name = rows[0][column].strip()
        if not _identifier(name) or name in seen:
            errors.append((0, column, "name"))
        seen.add(name)
        names.append(name)
        for row_index, target in ((1, upper), (2, lower), (3, start)):
            cell = rows[row_index][column].strip()
            if not cell:
                errors.append((row_index, column, "number"))
                target.append(float("nan"))
            else:
                try:
                    target.append(_number(cell))
                except ValueError:
                    errors.append((row_index, column, "number"))
                    target.append(float("nan"))
        dec_text = rows[4][column].strip()
        if not dec_text:
            decimals.append(None)
        else:
            try:
                decimal = _number(dec_text)
            except ValueError:
                decimal = -1
            if (not math.isfinite(decimal) or decimal < 0 or not float(decimal).is_integer()
                    or decimal > 2**31-1):
                errors.append((4, column, "decimals"))
                decimals.append(None)
            else:
                decimals.append(int(decimal))
    for column in range(count):
        if any(error[1] == column+1 for error in errors):
            continue
        if lower[column] > upper[column]:
            errors.extend([(1, column+1, "bounds"), (2, column+1, "bounds")])
        elif not lower[column] <= start[column] <= upper[column]:
            errors.append((3, column+1, "start"))
        if lower[column] == upper[column]:
            if start[column] != lower[column]:
                errors.append((3, column+1, "fixed"))
            if decimals[column] is not None and not _on_grid(lower[column], decimals[column]):
                errors.extend([(1, column+1, "grid"), (2, column+1, "grid")])
    return {
        "names": names, "upper": upper, "lower": lower, "start": start, "decimals": decimals,
        "errors": errors,
    }


def _aligned(rows, *, tab=False):
    widths = [0] * len(rows[0])
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    lines = []
    for row in rows:
        if tab:
            cells = [cell.rjust(widths[i]) if i else cell for i, cell in enumerate(row)]
            lines.append("\t".join(cells))
        else:
            lines.append(", ".join(cell.rjust(widths[i]) if i else cell
                                    for i, cell in enumerate(row)))
    return lines


def _advance_tabs(line: str, target: int, tab: int = 4) -> str:
    column = len(line.expandtabs(tab))
    target = max(target, column)
    while (column // tab + 1) * tab <= target:
        line += "\t"
        column = (column // tab + 1) * tab
    if column < target:
        line += " " * (target - column)
    return line


def generate_parameter_code(data: dict, *, separate: bool, tab_align: bool = False):
    """Generate validated separate or batch parameter declarations."""
    names = data["names"]
    upper, lower, start = data["upper"], data["lower"], data["start"]
    decimals = data["decimals"]
    if separate:
        formatted = []
        for i, name in enumerate(names):
            d = decimals[i]
            if d is None:
                kind = "real"
            elif d == 0:
                kind = "whole" if lower[i] >= 0 else "integer"
            else:
                kind = "real"
            item = (f"{kind} {name} in [{_format_number(lower[i])}, {_format_number(upper[i])}] "
                    f"start {_format_number(start[i])}")
            if d is not None and d > 0:
                item += f" decimals {d}"
            formatted.append(item)
        if tab_align:
            fields = []
            for line in formatted:
                prefix, rest = line.split(" in ", 1)
                bounds, start_part = rest.split(" start ", 1)
                pieces = [prefix, "in " + bounds, "start " + start_part]
                if " decimals " in start_part:
                    start_text, dec = start_part.split(" decimals ", 1)
                    pieces = [prefix, "in " + bounds, "start " + start_text, "decimals " + dec]
                fields.append(pieces)
            targets = []
            running = 0
            for i in range(max(map(len, fields))):
                width = max((len(row[i]) for row in fields if i < len(row)), default=0)
                running += width + 1
                targets.append(((running + 3) // 4) * 4)
            aligned = []
            for row in fields:
                line = ""
                for i, piece in enumerate(row):
                    if i:
                        line = _advance_tabs(line, targets[i-1])
                    line += piece
                aligned.append(line.rstrip())
            return aligned
        return formatted
    filled = [d is not None for d in decimals]
    if any(filled) and not all(filled):
        raise ValueError("partial_decimals")
    name_row = list(names)
    upper_row = [_format_number(value) for value in upper]
    lower_row = [_format_number(value) for value in lower]
    start_row = [_format_number(value) for value in start]
    groups = [
        ("paramNames", name_row, "left", False),
        ("real paramUpper", upper_row, "right", True),
        ("real paramLower", lower_row, "right", True),
        ("real paramStart", start_row, "right", True),
    ]
    if all(filled):
        groups.append(("whole paramDecimals", [str(value) for value in decimals], "right", True))
    widths = [max(len(group[1][i]) for group in groups) for i in range(len(names))]
    if tab_align:
        prefix_target = ((max(len(group[0]) for group in groups) + 4) // 4) * 4
        bracket_target = ((prefix_target + 5) // 4) * 4
        cell_targets = []
        column = bracket_target + 1
        for i, width in enumerate(widths):
            column += width + 2
            cell_targets.append(((column + 3) // 4) * 4)
        lines = []
        for prefix, values, alignment, _ in groups:
            line = _advance_tabs(prefix, prefix_target) + "as"
            line = _advance_tabs(line, bracket_target) + "["
            for i, value in enumerate(values):
                cell = value.ljust(widths[i]) if alignment == "left" else value.rjust(widths[i])
                if i < len(values) - 1:
                    line += cell + ","
                    line = _advance_tabs(line, cell_targets[i])
                else:
                    line += cell + "]"
            lines.append(line.rstrip())
        return lines
    prefix_width = max(len(group[0]) for group in groups)
    lines = []
    for prefix, values, alignment, _ in groups:
        cells = [value.ljust(widths[i]) if alignment == "left" else value.rjust(widths[i])
                 for i, value in enumerate(values)]
        lines.append(f"{prefix.ljust(prefix_width)} as [{', '.join(cells)}]")
    return lines
