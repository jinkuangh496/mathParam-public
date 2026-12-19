"""Prediction-model editing support without evaluating user Python code.

All offsets returned by this module refer to the original Python string.  Fenced
Python is treated as an opaque source region: lenses, formatting, comment
editing, navigation and completion never reinterpret its contents as DSL.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
import tempfile
from time import perf_counter
from typing import Mapping, Sequence

from .language._lex import (
    CONSTANTS, MAX_NAME, PARAM_METADATA, RESERVED, _CHINESE, _CONTEXT, _STATEMENTS,
    _name_part, _name_start, split, statements,
)
from .language._syntax import KINDS
from .logging_api import get_logger
from .model import Diagnostic, Span

log = get_logger(__name__)

__all__ = [
    "PythonFence", "FoldRegion", "Externalization",
    "python_fences", "protected_ranges", "fence_at", "in_fence", "masked_source",
    "safe_book_blocks", "safe_statements", "fold_regions",
    "complete_declarations", "plan_move_to_file", "move_to_file",
    "plan_externalize", "move_python_to_file", "externalize_python",
]

_LINE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n|\Z)")
_OPEN_FENCE = re.compile(r"^[ \t]*(`{3,})[ \t]*$")
_CLOSE_FENCE = re.compile(r"^[ \t]*(`+)[ \t]*$")
_PREDICT_ONLY = re.compile(
    r"^[ \t]*(?:predict|预测)[ \t]+python[ \t]+([^\s#]+)[ \t]*(?:#.*)?$",
    re.I,
)
_QUESTION = re.compile(r"^(question|model|问题|模型)(?=\s|\"|`|$)", re.I)
_TABLE_HEAD = re.compile(r"^(table|表格)(?=\s|$)", re.I)
_WITH_WORD = re.compile(r"(?:with|工况)", re.I)
_NON_DSL = re.compile(r"[^\r\n]")
_PY_NAMES = {
    "predict", "预测入口", "预测", "python", "py", "from", "来自", "align", "对齐",
    "on", "选表", "with", "工况", "table", "表格", "linear", "pchip", "nearest",
    "previous", "exact", "线性", "保形", "最近", "前值", "精确", "true", "false", "none",
}
_NON_NAMES = (
    RESERVED | CONSTANTS | set(_STATEMENTS) | set(_CONTEXT) | {"row", "group"}
    | set(_CHINESE) | set(_CHINESE.values()) | set(PARAM_METADATA) | set(PARAM_METADATA.values())
    | _PY_NAMES
)
_META_WORDS = set(PARAM_METADATA) | set(PARAM_METADATA.values())


@dataclass(frozen=True, slots=True)
class _Line:
    number: int
    start: int
    end: int
    body: str
    ending: str


@dataclass(frozen=True, slots=True)
class PythonFence:
    """One standalone backtick fence and its optional ``predict python`` header."""

    index: int
    entry: str
    language: str
    header_line: int
    header_start: int
    header_end: int
    open_line: int
    open_start: int
    open_end: int
    close_line: int | None
    close_start: int | None
    code_start: int
    code_end: int
    protected_start: int
    protected_end: int
    fence: str
    code: str
    closed: bool
    span: Span

    @property
    def code_lines(self) -> int:
        return len(self.code.splitlines())

    @property
    def start_line(self) -> int:
        return self.open_line

    @property
    def end_line(self) -> int:
        return self.close_line if self.close_line is not None else self.open_line

    @property
    def ticks(self) -> int:
        return len(self.fence)

    @property
    def start_offset(self) -> int:
        return self.open_start

    @property
    def content_end_offset(self) -> int:
        return self.open_end

    @property
    def end_offset(self) -> int:
        return self.protected_end

    @property
    def summary(self) -> str:
        name = self.entry or "python"
        return f"Python · {name} · {self.code_lines} lines"


@dataclass(frozen=True, slots=True)
class FoldRegion:
    """A visible header line plus the fenced lines that may be elided."""

    index: int
    entry: str
    header_line: int
    open_line: int
    close_line: int
    start: int
    end: int
    code_lines: int

    @property
    def summary(self) -> str:
        name = self.entry or "python"
        return f"Python · {name} · {self.code_lines} lines"


@dataclass(frozen=True, slots=True)
class Externalization:
    """Result of moving one inline Python fence to a separate ``.py`` file."""

    source: str
    python: str
    destination: str
    dsl_path: str
    entry: str
    header_line: int
    fence_start_line: int
    fence_end_line: int
    old_header: str
    new_header: str
    digest: str


def _line_records(source: str) -> tuple[_Line, ...]:
    records: list[_Line] = []
    for number, match in enumerate(_LINE.finditer(source), 1):
        raw = match.group()
        if match.start() == match.end() == len(source) and source:
            break
        body = raw.rstrip("\r\n")
        records.append(_Line(number, match.start(), match.end(), body, raw[len(body):]))
    if not records:
        records.append(_Line(1, 0, 0, "", ""))
    return tuple(records)


def _predict_header(records: Sequence[_Line], open_index: int):
    """Return the immediately preceding DSL line when it is an inline header."""
    if open_index <= 0:
        return None, ""
    previous = records[open_index - 1]
    visible = previous.body.removeprefix("\ufeff") if previous.number == 1 else previous.body
    match = _PREDICT_ONLY.match(visible)
    if match:
        return previous, match.group(1)
    return None, ""


def _fence_records(source: str):
    """For Tk's LF text keep only possible fence lines and their preceding headers."""
    if "\r" in source:
        return _line_records(source)
    records = []
    cursor, number = 0, 1
    while (hit := source.find("```", cursor)) >= 0:
        start = source.rfind("\n", 0, hit) + 1
        number += source.count("\n", cursor, start)
        if start and (not records or records[-1].end < start):
            previous = source.rfind("\n", 0, start-1)+1
            records.append(_Line(number-1, previous, start, source[previous:start-1], "\n"))
        end = source.find("\n", hit)
        cursor = end+1 if end >= 0 else len(source)
        records.append(_Line(number, start, cursor, source[start:end if end >= 0 else cursor],
                             "\n" if end >= 0 else ""))
        number += 1
    return records


def _last_line(source):
    if "\r" in source:
        return len(_line_records(source))
    return max(1, source.count("\n") + int(not source.endswith("\n")))


def python_fences(source: str) -> tuple[PythonFence, ...]:
    """Find standalone backtick fences while preserving exact source offsets.

    A closing fence must use the same number of backticks as its opener.  A
    longer opener therefore safely encloses lines containing shorter markers.
    """
    if not isinstance(source, str) or "```" not in source:
        return ()
    records = _fence_records(source)
    found: list[PythonFence] = []
    i = 0
    while i < len(records):
        visible_open = records[i].body.removeprefix("\ufeff") if records[i].number == 1 else records[i].body
        opened = _OPEN_FENCE.match(visible_open)
        if not opened:
            i += 1
            continue
        marker = opened.group(1)
        open_record = records[i]
        close_index = None
        for j in range(i + 1, len(records)):
            closed = _CLOSE_FENCE.match(records[j].body)
            if closed and len(closed.group(1)) == len(marker):
                close_index = j
                break
        header, entry = _predict_header(records, i)
        header_line = header.number if header is not None else open_record.number
        header_start = header.start if header is not None else open_record.start
        header_end = header.start + len(header.body) if header is not None else open_record.start + len(open_record.body)
        open_end = open_record.end - len(open_record.ending)
        code_start = open_record.end
        if close_index is None:
            close = None
            code_end = len(source)
            protected_end = len(source)
            close_line = None
            close_start = None
            span = Span(open_record.number, 1, max(open_record.number, _last_line(source)), 1)
        else:
            close = records[close_index]
            close_line = close.number
            close_start = close.start
            code_end = close.start
            protected_end = close.end
            span = Span(open_record.number, 1, close.number, max(1, len(close.body) + 1))
        code = source[code_start:code_end]
        found.append(PythonFence(
            index=len(found) + 1,
            entry=entry,
            language="python",
            header_line=header_line,
            header_start=header_start,
            header_end=header_end,
            open_line=open_record.number,
            open_start=open_record.start,
            open_end=open_end,
            close_line=close_line,
            close_start=close_start,
            code_start=code_start,
            code_end=code_end,
            protected_start=open_record.start,
            protected_end=protected_end,
            fence=marker,
            code=code,
            closed=close is not None,
            span=span,
        ))
        i = close_index + 1 if close_index is not None else len(records)
    return tuple(found)


def protected_ranges(source: str) -> tuple[tuple[int, int], ...]:
    """Character ranges occupied by fence markers and user Python code."""
    return tuple((fence.protected_start, fence.protected_end) for fence in python_fences(source))


def fence_at(source: str, offset: int) -> PythonFence | None:
    """Return the fence containing ``offset``, including the fence boundary lines."""
    offset = max(0, min(len(source), int(offset)))
    for fence in python_fences(source):
        if fence.protected_start <= offset < fence.protected_end:
            return fence
        if not fence.closed and offset == len(source):
            return fence
    return None


def in_fence(source: str, offset: int) -> bool:
    return fence_at(source, offset) is not None


def _blank(piece: str) -> str:
    return _NON_DSL.sub(" ", piece)


def masked_source(source: str, *, ranges: Sequence[tuple[int, int]] | None = None) -> str:
    """Replace fenced text with spaces while retaining every offset and newline."""
    spans = protected_ranges(source) if ranges is None else tuple(ranges)
    if not spans:
        return source
    chunks: list[str] = []
    cursor = 0
    for start, stop in spans:
        start, stop = max(cursor, start), min(len(source), stop)
        if stop <= start:
            continue
        chunks.append(source[cursor:start])
        chunks.append(_blank(source[start:stop]))
        cursor = stop
    chunks.append(source[cursor:])
    return "".join(chunks)


def safe_book_blocks(source: str, *, index_only: bool = True) -> tuple[tuple[int, str], ...]:
    """Use the normal block splitter on masked source, returning original slices."""
    spans = protected_ranges(source)
    if not spans:
        return split(source, index_only=index_only)
    masked = masked_source(source, ranges=spans)
    parts = split(masked, index_only=index_only)
    result: list[tuple[int, str]] = []
    cursor = 0
    for first, piece in parts:
        size = len(piece)
        result.append((first, source[cursor:cursor + size]))
        cursor += size
    return tuple(result)


def safe_statements(source: str, *, phase: str = "P7"):
    """Yield tokens from DSL lines only; fenced Python cannot break tokenization."""
    return statements(masked_source(source), phase=phase)


def fold_regions(source: str) -> tuple[FoldRegion, ...]:
    """Describes foldable Python fence regions using one-based line numbers."""
    regions: list[FoldRegion] = []
    for position, fence in enumerate(python_fences(source), 1):
        header_line = fence.header_line if fence.entry else fence.open_line
        close_line = fence.close_line if fence.close_line is not None else _last_line(source)
        regions.append(FoldRegion(
            index=position,
            entry=fence.entry,
            header_line=header_line,
            open_line=fence.open_line,
            close_line=max(fence.open_line, close_line),
            start=fence.open_start,
            end=fence.protected_end,
            code_lines=fence.code_lines,
        ))
    return tuple(regions)


def _valid_identifier(name: str) -> bool:
    return (isinstance(name, str) and bool(name) and len(name) <= MAX_NAME
            and _name_start(name[0]) and all(_name_part(char) for char in name[1:]))


def _format_name(name: str) -> str:
    return name if _valid_identifier(name) and name.casefold() not in _NON_NAMES else f"`{name}`"


def _word(token) -> str:
    return getattr(token, "word", getattr(token, "keyword", ""))


def _raw(token) -> str:
    raw = getattr(token, "raw", None)
    return raw if raw is not None else getattr(token, "text", "")


def _get(obj, *keys, default=None):
    if isinstance(obj, Mapping):
        for key in keys:
            if key in obj:
                return obj[key]
        return default
    for key in keys:
        if hasattr(obj, key):
            return getattr(obj, key)
    return default


def _preview_containers(preview):
    containers = []
    if preview is None:
        return containers
    containers.append(preview)
    for key in ("preview", "plan", "roles", "model", "prediction", "block"):
        value = _get(preview, key)
        if value is not None and value is not preview and (isinstance(value, Mapping) or hasattr(value, "__dict__")):
            containers.append(value)
    return containers


def _sequence_of_strings(value):
    if value is None or isinstance(value, (str, bytes)):
        return None
    try:
        items = list(value)
    except TypeError:
        return None
    if all(isinstance(item, str) for item in items):
        return tuple(item for item in items)
    return None


def _preview_inferred(preview):
    """Return (present, names, origin) from preview rows or compact mappings."""
    containers = _preview_containers(preview)
    for container in containers:
        for key in ("inferred_parameters", "inferred_params", "parameters_inferred", "inferred"):
            if isinstance(container, Mapping):
                if key not in container:
                    continue
                value = container[key]
            else:
                if not hasattr(container, key):
                    continue
                value = getattr(container, key)
            names = _sequence_of_strings(value)
            if names is not None:
                return True, names, "inferred"
        parameters = _get(container, "parameters")
        if isinstance(parameters, Sequence) and not isinstance(parameters, (str, bytes)):
            collected = []
            usable = False
            for item in parameters:
                flag = _get(item, "inferred")
                if flag is not None:
                    usable = True
                    if flag:
                        name = _get(item, "name")
                        if isinstance(name, str):
                            collected.append(name)
            if usable:
                return True, tuple(collected), "parameters"
        declarations = _get(container, "declarations")
        if isinstance(declarations, Mapping) and "inferred" in declarations:
            names = _sequence_of_strings(declarations["inferred"])
            if names is not None:
                return True, names, "declarations"
    # Older preview rows expose parameter_names plus inferred together.  Subtract
    # explicit declarations only as a last resort when no dedicated key exists.
    for container in containers:
        names = _get(container, "parameter_names")
        sequence = _sequence_of_strings(names)
        if sequence is not None:
            return True, sequence, "parameter_names"
    return False, (), ""


def _preview_headers(preview, table_count: int | None = None):
    """Return explicit per-table headers when supplied by the runtime preview."""
    containers = _preview_containers(preview)
    for container in containers:
        value = _get(container, "table_headers", "inferred_headers", "inferred_table_headers",
                     "bare_table_headers", "headers")
        if isinstance(value, Mapping):
            normalized = {}
            for key, item in value.items():
                names = _sequence_of_strings(item)
                if names is not None:
                    normalized[key] = names
            if normalized:
                return normalized
        elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
            items = list(value)
            if items and all(isinstance(item, str) for item in items):
                if table_count in (None, 1):
                    return {"*": tuple(items)}
            else:
                per_table = []
                for item in items:
                    names = _sequence_of_strings(item)
                    if names is None:
                        per_table = []
                        break
                    per_table.append(names)
                if per_table:
                    return per_table
        tables = _get(container, "plot_tables", "tables")
        if isinstance(tables, Sequence) and not isinstance(tables, (str, bytes)):
            per_table = []
            usable = False
            for item in tables:
                names = _sequence_of_strings(_get(item, "columns", "headers", "names"))
                if names is not None:
                    usable = True
                per_table.append(names)
            if usable:
                return per_table
        aggregate = _sequence_of_strings(_get(container, "columns"))
        if aggregate is not None and table_count in (None, 1):
            return {"*": aggregate}
    return None


def _split_comment(line: str) -> str:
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
            return line[:i]
    return line


def _row_width(text: str) -> int | None:
    code = _split_comment(text).strip()
    if not code:
        return None
    if "," in code:
        return len(code.split(","))
    return len(re.split(r"[ \t]+", code))


def _table_width_after(block_text: str, inner: str) -> int | None:
    widths = set()
    for raw in re.split(r"\r\n|\r|\n", inner):
        body = _split_comment(raw).strip()
        if not body:
            continue
        if body == "]" or set(body) <= {" ", "\t", ","}:
            continue
        if body.startswith("]") and not body[1:].strip():
            continue
        width = _row_width(body)
        if width:
            widths.add(width)
    return next(iter(widths)) if len(widths) == 1 else None


def _offset_from_span(lines: Sequence[_Line], span: Span, *, end: bool = False) -> int:
    line_no = span.end_line if end else span.line
    column = span.end_column if end else span.column
    if not lines:
        return 0
    index = max(0, min(len(lines) - 1, line_no - 1))
    return lines[index].start + max(0, column - 1)


def _token_start(lines: Sequence[_Line], token) -> int:
    return _offset_from_span(lines, token.span)


def _token_stop(lines: Sequence[_Line], token) -> int:
    return _offset_from_span(lines, token.span, end=True)


def _table_columns_from_tokens(tokens: Sequence) -> tuple[str, ...]:
    """Read only the column header parentheses that precede ``with``/``[``."""
    limit = len(tokens)
    for i, token in enumerate(tokens):
        if token.kind == "[" or _word(token) in ("with", "工况") or _raw(token) in ("with", "工况"):
            limit = i
            break
    first_open = None
    depth = 0
    columns: list[str] = []
    for token in tokens[1:limit]:
        if token.kind == "(":
            if first_open is None:
                first_open = len(columns)
            depth += 1
            continue
        if token.kind == ")":
            depth = max(0, depth - 1)
            if first_open is not None and depth == 0:
                break
            continue
        if first_open is not None and depth > 0 and token.kind in ("id", "quoted"):
            columns.append(_raw(token))
    return tuple(columns)


def _table_name_from_tokens(tokens: Sequence) -> str:
    if len(tokens) > 1 and tokens[1].kind in ("string", "quoted"):
        return tokens[1].text
    return ""


def _table_has_header(tokens: Sequence) -> bool:
    for token in tokens[1:]:
        if token.kind == "[" or _word(token) in ("with", "工况") or _raw(token) in ("with", "工况"):
            break
        if token.kind == "(":
            return True
    return False


def _parse_tables(block_text: str, lines: Sequence[_Line]):
    """Return table header metadata in declaration order."""
    tables = []
    try:
        token_rows = list(safe_statements(block_text, phase="P7"))
    except Diagnostic:
        token_rows = []
    for tokens in token_rows:
        if not tokens or tokens[0].keyword != "table":
            continue
        open_index = next((i for i, token in enumerate(tokens) if token.kind == "["), None)
        if open_index is None:
            continue
        close_index = next((i for i in range(len(tokens) - 1, open_index, -1)
                            if tokens[i].kind == "]"), None)
        header_tokens = tokens[:open_index]
        columns = _table_columns_from_tokens(header_tokens)
        has_header = _table_has_header(header_tokens)
        table_name = _table_name_from_tokens(header_tokens)
        with_token = next((token for token in header_tokens
                           if _word(token) in ("with", "工况") or _raw(token) in ("with", "工况")), None)
        open_token = tokens[open_index]
        start_offset = _token_stop(lines, open_token)
        if close_index is not None:
            end_offset = _token_start(lines, tokens[close_index])
        else:
            end_offset = len(block_text)
        width = _table_width_after(block_text, block_text[start_offset:end_offset])
        tables.append({
            "name": table_name,
            "columns": columns,
            "bare": not has_header,
            "width": width,
            "insert_at": _token_start(lines, with_token) if with_token is not None else _token_start(lines, open_token),
            "table_id": len(tables) + 1,
        })
    if tables or not block_text.strip():
        return tables

    # Tolerant fallback for partially typed tables.  It never enters fenced text.
    masked = masked_source(block_text)
    masked_lines = _line_records(masked)
    for pos, line in enumerate(masked_lines):
        stripped = line.body.lstrip(" \t")
        if not _TABLE_HEAD.match(stripped):
            continue
        body = _split_comment(line.body)
        quote = None
        open_bracket = None
        depth = 0
        for i, ch in enumerate(body):
            if quote:
                if ch == quote:
                    quote = None
                continue
            if ch in ('"', "`"):
                quote = ch
            elif ch == "[" and depth == 0:
                open_bracket = i
                break
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
        if open_bracket is None:
            continue
        header = body[:open_bracket]
        try:
            header_tokens = list(statements(header + "\n", phase="P7")) if header.strip() else []
        except Diagnostic:
            header_tokens = []
        tokens = header_tokens[0] if header_tokens else []
        columns = _table_columns_from_tokens(tokens) if tokens else ()
        table_name = _table_name_from_tokens(tokens) if tokens else ""
        with_match = _WITH_WORD.search(header)
        header_prefix = header[:with_match.start()] if with_match else header
        has_header = "(" in header_prefix
        insert_in_line = with_match.start() if with_match else open_bracket
        inner_end = len(block_text)
        for later in masked_lines[pos + 1:]:
            if "]" in _split_comment(later.body):
                inner_end = later.start + _split_comment(later.body).rfind("]")
                break
        inner_start = line.start + open_bracket + 1
        width = _table_width_after(block_text, block_text[inner_start:inner_end])
        tables.append({
            "name": table_name,
            "columns": columns,
            "bare": not has_header,
            "width": width,
            "insert_at": line.start + insert_in_line,
            "table_id": len(tables) + 1,
        })
    return tables


def _header_for(table_index: int, table: Mapping, preview_headers) -> tuple[str, ...] | None:
    width = table.get("width")
    if not width:
        return None
    if preview_headers is not None:
        candidate = None
        if isinstance(preview_headers, Mapping):
            for key in (table_index + 1, str(table_index + 1), table.get("name"), "*"):
                if key in preview_headers:
                    candidate = preview_headers[key]
                    break
        elif isinstance(preview_headers, Sequence) and table_index < len(preview_headers):
            candidate = preview_headers[table_index]
        if candidate is not None and len(candidate) == width:
            return tuple(candidate)
    if width == 2:
        return ("x", "y")
    if width == 3:
        return ("x", "y", "z")
    return None


def _parameter_declarations(tokens: Sequence, head: str) -> set[str]:
    names: set[str] = set()
    start = 1
    if head in ("row", "group"):
        start = 2
        if len(tokens) < 3:
            return names
    for token in tokens[start:]:
        if _word(token) in ("in", "start", "search", "decimals", "by", "as", "="):
            break
        raw = _raw(token)
        if (token.kind in ("id", "quoted") and _word(token) not in _NON_NAMES
                and _word(token) not in _META_WORDS and raw.casefold() not in _META_WORDS):
            names.add(raw)
    return names


def _fit_responses(tokens: Sequence) -> list[str]:
    """Collect response names before '=' while skipping weight helper names."""
    responses: list[str] = []
    depth = 0
    i = 1
    while i < len(tokens):
        token = tokens[i]
        if token.kind == "=" and depth == 0:
            break
        if token.kind in ("(", "["):
            depth += 1
        elif token.kind in (")", "]"):
            depth = max(0, depth - 1)
        elif _word(token) in ("weight", "权重") and i + 1 < len(tokens):
            i += 2
            continue
        elif token.kind in ("id", "quoted"):
            name = _raw(token)
            if _word(token) not in ("fit", "拟合") and name not in responses:
                responses.append(name)
        i += 1
    return responses


def _table_condition_names(tokens: Sequence) -> set[str]:
    names: set[str] = set()
    with_index = next((i for i, token in enumerate(tokens)
                       if _word(token) in ("with", "工况") or _raw(token) in ("with", "工况")), None)
    if with_index is None:
        return names
    depth = 0
    expect_name = True
    for token in tokens[with_index + 1:]:
        if token.kind == "(":
            depth += 1
            continue
        if token.kind == ")":
            depth = max(0, depth - 1)
            if depth == 0:
                break
            continue
        if depth != 1:
            continue
        if token.kind == ",":
            expect_name = True
        elif token.kind in ("id", "quoted") and expect_name:
            names.add(_raw(token))
            expect_name = False
        elif token.kind == "=":
            expect_name = False
    return names


def _declared_names(block_text: str, tables: Sequence[Mapping], inferred_headers: Sequence[tuple[str, ...] | None]):
    declared: set[str] = set(_NON_NAMES)
    for table, inferred in zip(tables, inferred_headers):
        declared.update(table.get("columns") or ())
        if inferred:
            declared.update(inferred)
    try:
        rows = list(safe_statements(block_text, phase="P7"))
    except Diagnostic:
        rows = []
    for tokens in rows:
        if not tokens:
            continue
        head = tokens[0].keyword
        if head in KINDS or head in ("row", "group"):
            declared.update(_parameter_declarations(tokens, head))
        elif head in ("given", "let", "定义", "已知"):
            if len(tokens) > 1 and tokens[1].kind == "id":
                raw = _raw(tokens[1])
                if raw.casefold() not in _META_WORDS and _word(tokens[1]) not in _META_WORDS:
                    declared.add(raw)
        elif head == "fit":
            declared.update(_fit_responses(tokens))
        elif head in ("table", "表格"):
            declared.update(_table_condition_names(tokens))
        elif head in ("real", "whole", "integer", "binary", "choice", "given", "let"):
            # Metadata aliases such as let paramUpper = ... are not user parameters.
            if len(tokens) > 1 and tokens[1].kind == "id":
                declared.add(_raw(tokens[1]))
    # Include table headers that already exist in a block that failed tokenization.
    for match in re.finditer(r"(?:table|表格)\s+[^\r\n(]*\(([^()\r\n]*)\)", masked_source(block_text), re.I):
        for name in re.findall(r"[\w\u0080-\uffff]+", match.group(1)):
            declared.add(name)
    return declared


def _expression_unknowns(tokens: Sequence, start: int, stop: int, declared: set[str]) -> list[str]:
    found: list[str] = []
    depth = 0
    table_index_depth = 0
    i = start
    while i < stop:
        token = tokens[i]
        if token.kind == "(":
            depth += 1
            i += 1
            continue
        if token.kind == ")":
            depth = max(0, depth - 1)
            i += 1
            continue
        if token.kind == "[":
            if i and _word(tokens[i - 1]) in ("table", "表格"):
                table_index_depth += 1
            i += 1
            continue
        if token.kind == "]":
            if table_index_depth:
                table_index_depth -= 1
            i += 1
            continue
        if table_index_depth:
            i += 1
            continue
        if token.kind != "id":
            i += 1
            continue
        raw = _raw(token)
        followed_call = i + 1 < stop and tokens[i + 1].kind == "("
        if followed_call or raw in declared or _word(token) in _NON_NAMES or len(raw) > MAX_NAME:
            i += 1
            continue
        if raw not in found:
            found.append(raw)
        i += 1
    return found


def _fallback_inferred(block_text: str, tables: Sequence[Mapping],
                       inferred_headers: Sequence[tuple[str, ...] | None],
                       declared: set[str]) -> list[str]:
    inferred: list[str] = []
    try:
        rows = list(safe_statements(block_text, phase="P7"))
    except Diagnostic:
        return inferred
    for tokens in rows:
        if not tokens:
            continue
        head = tokens[0].keyword
        if head in ("model", "table", "表格", "predict", "预测入口", "预测", "show", "显示"):
            continue
        if head in ("minimize", "maximize", "solve", "require"):
            for name in _expression_unknowns(tokens, 1, len(tokens) - 1, declared):
                if name not in inferred:
                    inferred.append(name)
            continue
        if head in ("let", "定义"):
            binding = next((i for i, token in enumerate(tokens)
                            if token.kind == "=" or _word(token) == "as"), None)
            if binding is None:
                continue
            for name in _expression_unknowns(tokens, binding + 1, len(tokens) - 1, declared):
                if name not in inferred:
                    inferred.append(name)
            continue
        if head != "fit":
            continue
        equal = next((i for i, token in enumerate(tokens) if token.kind == "="), None)
        if equal is None:
            continue
        stop = len(tokens) - 1
        depth = 0
        for i in range(equal + 1, len(tokens) - 1):
            token = tokens[i]
            if token.kind in ("(", "["):
                depth += 1
            elif token.kind in (")", "]"):
                depth = max(0, depth - 1)
            elif depth == 0 and (_word(token) in ("align", "对齐", "on", "选表", "weight", "权重")
                                 or _raw(token) in ("align", "对齐", "on", "选表", "weight", "权重")):
                stop = i
                break
        for name in _expression_unknowns(tokens, equal + 1, stop, declared):
            if name not in inferred:
                inferred.append(name)
    return inferred


def _block_slice(source: str, block: int) -> tuple[int, str]:
    blocks = safe_book_blocks(source, index_only=True)
    if type(block) is not int or not 1 <= block <= len(blocks):
        raise ValueError("block")
    base = 0
    for index, (_, text) in enumerate(blocks, 1):
        if index == block:
            return base, text
        base += len(text)
    raise ValueError("block")


def _question_insertion(block_text: str, lines: Sequence[_Line], masked_lines: Sequence[_Line], declarations: Sequence[str]):
    if not declarations:
        return None
    question_index = None
    for i, line in enumerate(masked_lines):
        body = line.body.removeprefix("\ufeff").lstrip(" \t")
        if not body or body.startswith("#"):
            continue
        if _QUESTION.match(body):
            question_index = i
        break
    if question_index is not None:
        question = lines[question_index]
        indent = None
        for later in lines[question_index + 1:]:
            stripped = later.body.strip()
            if not stripped or stripped.startswith("#"):
                continue
            indent = later.body[:len(later.body) - len(later.body.lstrip(" \t"))]
            break
        if indent is None:
            visible_question = question.body.removeprefix("\ufeff")
            base = visible_question[:len(visible_question) - len(visible_question.lstrip(" \t"))]
            indent = base + "    "
        ending = question.ending or ("\r\n" if "\r\n" in block_text else "\n")
        body = ending.join(f"{indent}real {name}" for name in declarations)
        if question.ending:
            return question.end, body + ending
        return question.end, body
    first_index = None
    for i, line in enumerate(masked_lines):
        stripped = line.body.strip()
        if not stripped or stripped.startswith("#"):
            continue
        first_index = i
        break
    if first_index is None:
        first_index = 0
    line = lines[first_index]
    visible_line = line.body.removeprefix("\ufeff")
    indent = visible_line[:len(visible_line) - len(visible_line.lstrip(" \t"))]
    ending = line.ending or ("\r\n" if "\r\n" in block_text else "\n")
    body = ending.join(f"{indent}real {name}" for name in declarations) + ending
    return line.start, body


def complete_declarations(source: str, block: int, preview: dict | None) -> str:
    """Return source with inferred table headers and missing scalar declarations.

    ``block`` is the one-based question index and ``preview`` is the runtime's
    preview for that block.  The routine is deliberately conservative: omitted
    ``fit`` responses are never invented, fenced Python is never changed, and
    already declared names are not duplicated.
    """
    if not isinstance(source, str):
        raise TypeError("source")
    started = perf_counter()
    base, block_text = _block_slice(source, block)
    lines = _line_records(block_text)
    masked_lines = _line_records(masked_source(block_text))
    tables = _parse_tables(block_text, lines)
    preview_headers = _preview_headers(preview, len(tables))
    inferred_headers: list[tuple[str, ...] | None] = []
    header_edits: list[tuple[int, int, str]] = []
    for index, table in enumerate(tables):
        if not table.get("bare"):
            inferred_headers.append(None)
            continue
        names = _header_for(index, table, preview_headers)
        inferred_headers.append(names)
        if names is None:
            continue
        position = table["insert_at"]
        left = "" if position == 0 or block_text[position - 1] in " \t\r\n" else " "
        right = "" if position >= len(block_text) or block_text[position] in " \t\r\n" else " "
        formatted = "(" + ", ".join(_format_name(name) for name in names) + ")"
        header_edits.append((position, position, left + formatted + right))
    declared = _declared_names(block_text, tables, inferred_headers)
    inferred_present, inferred_names, inferred_origin = _preview_inferred(preview)
    if inferred_present:
        if inferred_origin == "parameter_names":
            inferred_parameters = tuple(name for name in inferred_names if name not in declared)
        else:
            inferred_parameters = inferred_names
    else:
        inferred_parameters = tuple(_fallback_inferred(block_text, tables, inferred_headers, declared))
    declarations: list[str] = []
    for name in inferred_parameters:
        if not isinstance(name, str):
            continue
        name = name.strip()
        if not name or name in declared or not _valid_identifier(name) or name.casefold() in _NON_NAMES:
            continue
        declared.add(name)
        declarations.append(name)
    insertion = _question_insertion(block_text, lines, masked_lines, declarations)
    edits = list(header_edits)
    if insertion is not None:
        edits.append((insertion[0], insertion[0], insertion[1]))
    if not edits:
        log.debug("complete declarations unchanged block=%d elapsed=%.6f", block, perf_counter() - started)
        return source
    updated = block_text
    for start, stop, text in sorted(edits, key=lambda item: (item[0], item[1]), reverse=True):
        updated = updated[:start] + text + updated[stop:]
    result = source[:base] + updated + source[base + len(block_text):]
    log.debug("complete declarations block=%d headers=%d parameters=%d changed=%s elapsed=%.6f",
              block, len(header_edits), len(declarations), updated != block_text,
              perf_counter() - started)
    return result


def _escape_dsl_path(path: str) -> str:
    return path.replace("\\", "/").replace('"', '\\"')


def _already_file_header(block_text: str, block_lines: Sequence[_Line]) -> bool:
    for line in block_lines:
        if re.match(r'^[ \t]*(?:predict|预测)[ \t]+python.*(?:from|来自)[ \t]+["`]',
                    line.body, re.I):
            return True
    return False


def plan_move_to_file(source: str, block: int, destination: str | os.PathLike[str], *,
                      entry: str | None = None, source_path: str | os.PathLike[str] | None = None) -> Externalization:
    """Plan moving one inline Python fence to a file without touching the disk."""
    if not isinstance(source, str):
        raise TypeError("source")
    if destination is None or not str(destination).strip() or "\0" in str(destination):
        raise ValueError("destination")
    base, block_text = _block_slice(source, block)
    block_fences = [fence for fence in python_fences(source)
                    if base <= fence.protected_start and fence.protected_start < base + len(block_text)]
    associated = [fence for fence in block_fences if fence.entry]
    if entry is not None:
        associated = [fence for fence in associated if fence.entry == entry]
    if not associated:
        if _already_file_header(block_text, _line_records(block_text)):
            raise ValueError("external")
        raise ValueError("fence")
    if entry is None and len(associated) != 1:
        raise ValueError("entry")
    fence = associated[0]
    if not fence.closed:
        raise ValueError("fence_unclosed")
    destination_path = Path(destination)
    if source_path is not None:
        source_file = Path(source_path)
        if not destination_path.is_absolute():
            destination_path = source_file.resolve().parent / destination_path
        try:
            relative = os.path.relpath(destination_path.resolve(), start=source_file.resolve().parent)
            dsl_path = relative.replace("\\", "/")
        except ValueError:
            dsl_path = str(destination_path.resolve()).replace("\\", "/")
    else:
        dsl_path = str(destination).replace("\\", "/")
    display_path = dsl_path
    escaped_path = _escape_dsl_path(dsl_path)

    block_lines = _line_records(source)
    header_line = block_lines[fence.header_line - 1]
    old_header = header_line.body
    code_part = _split_comment(old_header)
    comment_part = old_header[len(code_part):]
    between = code_part[len(code_part.rstrip()):]
    new_code = code_part.rstrip() + f' from "{escaped_path}"'
    new_header = new_code + (between or "  ") + comment_part if comment_part else new_code
    replace_stop = fence.protected_end
    # The header's own line break is retained by constructing the replacement
    # header with the original ending.  Everything from the opening fence
    # through the closing fence is removed.
    header_with_ending = new_header + header_line.ending
    if not header_line.ending and fence.header_line == fence.open_line:
        header_with_ending = new_header
    updated = source[:header_line.start] + header_with_ending + source[replace_stop:]
    digest = sha256(fence.code.encode("utf-8")).hexdigest()
    return Externalization(
        source=updated,
        python=fence.code,
        destination=str(destination_path),
        dsl_path=display_path,
        entry=fence.entry,
        header_line=fence.header_line,
        fence_start_line=fence.open_line,
        fence_end_line=fence.close_line or len(block_lines),
        old_header=old_header,
        new_header=new_header,
        digest=digest,
    )


def move_to_file(source: str, block: int, destination: str | os.PathLike[str], *,
                 entry: str | None = None, source_path: str | os.PathLike[str] | None = None,
                 overwrite: bool = False, encoding: str = "utf-8") -> Externalization:
    """Write the fenced Python to ``destination`` and return the updated DSL."""
    started = perf_counter()
    plan = plan_move_to_file(source, block, destination, entry=entry, source_path=source_path)
    path = Path(plan.destination)
    if path.exists() and not overwrite:
        raise FileExistsError(str(path))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = plan.python.encode(encoding)
        handle, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
    except Exception:
        log.exception("prediction editor move failed entry=%s destination=%s", plan.entry, path)
        raise
    log.info("prediction editor move complete entry=%s bytes=%d elapsed=%.6f",
             plan.entry, len(plan.python.encode(encoding)), perf_counter() - started)
    return plan


plan_externalize = plan_move_to_file
move_python_to_file = move_to_file
externalize_python = move_to_file
