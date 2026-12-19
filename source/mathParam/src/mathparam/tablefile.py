"""Read explicit local numeric tables during a check/run. No Office process, links or formulas."""
from dataclasses import dataclass
import csv
import hashlib
from io import StringIO
import json
from pathlib import Path
import re
import struct
from time import perf_counter
from zipfile import BadZipFile
import zlib

from . import documents as docs, xlsx_values as xlsx
from .language._lex import MAX_DEPTH, MAX_TOKENS, _tokens, fence_regions
from .logging_api import get_logger
from .model import Diagnostic, Span
from .tablefile_ranges import Area, bounds as _bounds, column_number, detect_rows
from .tablefile_xlsx import sheet_data

log = get_logger(__name__)
_HEADER = re.compile(r"(?im)^[ \t\ufeff]*(?:tablefile|文件表)(?=[ \t=(\"#]|$)")
_CONTINUE = re.compile(r"^[ \t]*(?:sheet|range|name|工作表|区域|名称|detect|fitRows|fitWhere|"
                       r"拟合行|拟合条件|探测|with|工况)\b", re.I)
_FILTERS = {"fitrows", "fitwhere", "with", "工况"}
_VALUE_FOLLOWS = _FILTERS | {"tablefile", "文件表", "sheet", "range", "name", "工作表", "区域", "名称",
                             "detect", "column", "source", "来源"}


@dataclass(frozen=True)
class Expanded:
    source: str
    files: tuple[dict, ...]
    lines: tuple[int, ...]


def has_tables(source):
    if _HEADER.search(source.replace("\r", "\n")) is None:
        return False
    fences = fence_regions(source) if "```" in source else ()
    cursor = 0
    for n, line in enumerate(re.split(r"\r\n|\n|\r", source), 1):
        while cursor < len(fences) and fences[cursor].end_line < n:
            cursor += 1
        if cursor < len(fences) and fences[cursor].start_line <= n <= fences[cursor].end_line:
            continue
        if _HEADER.match(line):
            return True
    return False


def _csv(raw, kind, area, detect, columns):
    if isinstance(area, str):
        raise Diagnostic("E030", detail="file_range")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("gb18030")
        except UnicodeDecodeError:
            raise Diagnostic("E001", detail="utf8") from None
    if len(text) > docs.MAX_CHARS or docs._CONTROL.search(text):
        raise Diagnostic("E035", detail="file_data")
    reader = csv.reader(StringIO(text, newline=""), delimiter="\t" if kind == ".tsv" else ",", strict=True)

    def records():
        for row in reader:
            if len(row) > 16384:
                raise Diagnostic("E053", detail="columns")
            if area:
                if reader.line_num < area.top:
                    continue
                if area.bottom is not None and reader.line_num > area.bottom:
                    break
            yield reader.line_num, row

    if detect:
        sparse = ((n, dict(enumerate(row, 1))) for n, row in records())
        return detect_rows(sparse, area, detect, len(columns))
    data = []
    count = 0
    for number, row in records():
        if area:
            if len(row) < area.right:
                raise Diagnostic("E030", detail="file_range")
            row = row[area.left - 1:area.right]
        count += len(row)
        if len(data) >= docs.MAX_ROWS + 1 or count > docs.MAX_CELLS:
            raise Diagnostic("E053", detail="cells")
        data.append((number, row))
    if area and (not data or data[-1][0] != area.bottom or len(data) != area.bottom - area.top + 1):
        raise Diagnostic("E030", detail="file_range")
    if not area and data:
        area = Area(data[0][0], 1, data[-1][0], len(data[0][1]))
    return data, area


def _scan(lines, index, number):
    """Only consume option continuations and lines inside a balanced option value."""
    stack, tokens, open_lines = [], [], set()
    pairs = {")": "(", "]": "["}
    while True:
        line = lines[index].removeprefix("\ufeff")
        for token in _tokens(line, number, True):
            if len(tokens) >= MAX_TOKENS:
                raise Diagnostic("E013", token.span)
            if token.kind in ("(", "["):
                if len(stack) >= MAX_DEPTH:
                    raise Diagnostic("E013", token.span)
                stack.append(token)
            elif token.kind in pairs:
                if not stack or stack.pop().kind != pairs[token.kind]:
                    raise Diagnostic("E011", token.span, token.text)
            tokens.append(token)
        if stack:
            open_lines.add(number)
        index += 1
        number += 1
        if index >= len(lines):
            break
        if not stack:
            look = index
            while look < len(lines) and (not lines[look].strip() or lines[look].lstrip().startswith("#")):
                look += 1
            if look == len(lines):
                break
            needs_value = tokens[-1].kind == "=" or tokens[-1].keyword in _VALUE_FOLLOWS
            if not needs_value and not _CONTINUE.match(lines[look]):
                break
            number += look - index
            index = look
    if stack:
        raise Diagnostic("E011", stack[-1].span, stack[-1].text)
    return tokens, open_lines, index


def _parse(tokens):
    i = 1

    def at(kind):
        return i < len(tokens) and tokens[i].kind == kind

    def take(kind):
        nonlocal i
        if not at(kind):
            if i < len(tokens):
                raise Diagnostic("E011", tokens[i].span, "tablefile")
            end = tokens[-1].span
            raise Diagnostic("E011", Span(end.line, end.end_column, end.line, end.end_column), "tablefile")
        i += 1
        return tokens[i - 1]

    if at("="):
        take("=")
    columns = []
    wrapped = False
    if at("("):
        take("(")
        if at("string"):
            wrapped = True
        else:
            while True:
                columns.append(take("quoted" if at("quoted") else "id").text)
                if not at(","):
                    break
                take(",")
            take(")")
    path = take("string")
    if wrapped:
        take(")")
    extras, positions = {}, {"path": path.span}
    filter_start = None
    while i < len(tokens):
        token = take("id")
        key = {"工作表": "sheet", "区域": "range", "名称": "name"}.get(token.keyword, token.keyword)
        if key in positions or (filter_start is not None and key not in _FILTERS):
            raise Diagnostic("E052", token.span, "tablefile")
        positions[key] = token.span
        if key in _FILTERS:
            if filter_start is None:
                filter_start = i - 1
            if key == "fitrows" and at("id") and tokens[i].keyword in ("source", "来源"):
                take("id")
            take("(" if key in ("with", "工况") or key == "fitwhere" and at("(") else "[")
            depth = 1
            while depth:
                kind = tokens[i].kind
                depth += (kind in ("(", "[")) - (kind in (")", "]"))
                i += 1
            continue
        if key not in ("sheet", "range", "name", "detect"):
            raise Diagnostic("E052", token.span, "tablefile")
        if at("="):
            take("=")
        if key == "detect":
            mode = take("id")
            if mode.keyword == "column":
                col = take("string")
                try:
                    column_number(col.text)
                except Diagnostic as issue:
                    raise Diagnostic(issue.code, col.span, issue.detail) from None
                extras[key] = f'column "{col.text.upper()}"'
            elif mode.keyword in ("block", "last"):
                extras[key] = mode.keyword
            else:
                raise Diagnostic("E052", mode.span, "tablefile")
        else:
            value = take("string")
            if not value.text.strip():
                raise Diagnostic("E033", value.span, "tablefile")
            positions[key] = value.span
            extras[key] = value.text
    return path.text, columns, extras, positions, tokens[filter_start:] if filter_start is not None else []


def _directive(line, number):
    tokens, _, _ = _scan(re.split(r"\r\n|\n|\r", line), 0, number)
    return _parse(tokens)[:3]


class _LineMap(tuple):
    """Keep the integer line sequence used by locate_tables and map copied filter columns."""

    def __new__(cls, lines, copied):
        result = super().__new__(cls, lines)
        result.copied = copied
        return result


def _append_filters(rendered, lines, filters, open_lines, origins, copied):
    # The lexer ends a statement at a top-level newline. Keep nested lines verbatim.
    if not filters:
        rendered[-1] += " ["
        return
    spans = {}
    for token in filters:
        start = spans.setdefault(token.span.line, [token.span.column, 0])
        start[1] = token.span.end_column
    first_line = filters[0].span.line
    for n in range(first_line, filters[-1].span.line + 1):
        if n not in spans and n not in open_lines:
            continue
        raw = lines[n - 1].removeprefix("\ufeff")
        first, end = spans.get(n, (1, 1))
        if n in open_lines:
            end = len(raw) + 1
        if n > first_line and n - 1 in open_lines:
            rendered.append("")
            origins.append(n)
            first = 1
        else:
            rendered[-1] += " "
        start = len(rendered[-1]) + 1
        rendered[-1] += raw[first - 1:end - 1]
        copied.setdefault(len(rendered), []).append((start, start + end - first, n, first))
    rendered[-1] += " ["


def _read(name, columns, options, n, root, cache):
    candidate = Path(name)
    if not name or name.startswith(("\\\\", "//")) or (candidate.drive and not candidate.is_absolute()):
        raise Diagnostic("E035", detail="path")
    target = docs._local(root / candidate, {".csv", ".tsv", ".xlsx"})
    if "__compiled__" not in globals() and target.resolve().is_relative_to(Path(__file__).resolve().parents[3] / "review"):
        raise Diagnostic("E035", detail="path")
    if target not in cache:
        raw = docs._read(target)
        if len(raw) + sum(len(v) for v in cache.values()) > docs.MAX_BYTES * 2:
            raise Diagnostic("E053", detail="file_data")
        cache[target] = raw
    raw = cache[target]
    area = _bounds(options.get("range"))
    detect = options.get("detect")
    if area is None and detect:
        area = Area()
    if isinstance(area, Area) and area.bottom is None:
        detect = detect or "block"
    sheet = options.get("sheet")
    if target.suffix.casefold() == ".xlsx":
        sheet, rows, area, columns = sheet_data(raw, sheet, area, detect, columns)
    else:
        if sheet:
            raise Diagnostic("E035", detail="file_sheet")
        rows, area = _csv(raw, target.suffix.casefold(), area, detect, columns)
    header_row = None
    if not columns and rows:
        header_row, values = rows.pop(0)
        columns = [v.strip() for v in values]
    if not rows:
        raise Diagnostic("E031", detail="rows")
    if len(rows) > docs.MAX_ROWS:
        raise Diagnostic("E053", detail="rows")
    try:
        docs._headers(tuple(columns))
    except Diagnostic as issue:
        if header_row:
            col = area.left + issue.span.column - 1
            raise Diagnostic(issue.code, detail=f"tablefile_cell:{header_row},{col}") from None
        raise
    where = name.replace("\\", "/")
    if sheet:
        where += " · " + sheet
    if options.get("range"):
        where += " · " + options["range"]
    label = " " + json.dumps(options["name"], ensure_ascii=False) if "name" in options else ""
    heads = ", ".join("\u0060"+key+"\u0060" for key in columns)
    numbers = [ordinal for ordinal, _ in rows]
    position = ",".join(map(str, numbers))
    head = f'table{label} ({heads}) source {json.dumps(where, ensure_ascii=False)} rows [{position}]'
    data = []
    for ordinal, row in rows:
        if len(row) != len(columns):
            raise Diagnostic("E030", detail="tablefile_width")
        fields = []
        for col, value in enumerate(row, area.left):
            try:
                fields.append("" if value.strip().casefold() in ("", "nan") else docs._cell(value, ordinal, col))
            except Diagnostic as issue:
                raise Diagnostic(issue.code, detail=f"tablefile_cell:{ordinal},{col}") from None
        if len(columns) == 1 and not fields[0]:
            raise Diagnostic("E031", detail=f"tablefile_cell:{ordinal},{area.left}")
        data.append(", ".join(fields))
    data.append("]")
    info = dict(path=str(target), sha256=hashlib.sha256(raw).hexdigest(), sheet=sheet,
                range=options.get("range"), resolved_range=area.address(), header_row=header_row,
                detect=detect, rows=len(rows), row_numbers=numbers, columns=len(columns), line=n)
    log.debug("tablefile line=%d detect=%s resolved=%s rows=%d", n, detect, area.address(), len(rows))
    return head, data, info


def expand_tables(text, base_dir=None):
    if not has_tables(text):
        return Expanded(text, (), ())
    started = perf_counter()
    log.info("expanding local numeric tables")
    root = Path(base_dir or ".").absolute()
    cache, lines, mapping, files, copied = {}, [], [], [], {}
    count = 0
    fences = fence_regions(text) if "```" in text else ()
    source = re.split(r"\r\n|\n|\r", text)
    fence_index = index = 0
    while index < len(source):
        n, line = index + 1, source[index]
        while fence_index < len(fences) and fences[fence_index].end_line < n:
            fence_index += 1
        fenced = (fence_index < len(fences)
                  and fences[fence_index].start_line <= n <= fences[fence_index].end_line)
        start = len(lines)
        if fenced or not _HEADER.match(line):
            lines.append(line)
            mapping.append(n)
            index += 1
        else:
            if len(files) >= 64:
                raise Diagnostic("E053", Span(n, 1), "tables")
            positions = {}
            try:
                tokens, open_lines, index = _scan(source, index, n)
                name, columns, options, positions, filters = _parse(tokens)
                head, data, meta = _read(name, columns, options, n, root, cache)
            except Diagnostic as issue:
                log.info("tablefile rejected line=%d code=%s", n, issue.code)
                if not positions:
                    raise
                span = positions["path"]
                if issue.detail in ("file_range", "file_sheet", "cells", "rows"):
                    span = positions.get("range", span)
                if issue.detail == "file_sheet":
                    span = positions.get("sheet", span)
                raise Diagnostic(issue.code, span, issue.detail) from None
            except OSError as exc:
                log.exception("cannot read external data at line=%d", n)
                raise Diagnostic("E054", positions.get("path", Span(n, 1)), "file_data") from exc
            except (csv.Error, BadZipFile, EOFError, ValueError, OverflowError, RuntimeError, struct.error,
                    xlsx.ET.ParseError, zlib.error, IndexError, TypeError, NotImplementedError) as exc:
                log.exception("invalid data package line=%d type=%s", n, type(exc).__name__)
                raise Diagnostic("E035", positions.get("path", Span(n, 1)), "file_data") from exc
            lines.append(head)
            mapping.append(n)
            _append_filters(lines, source, filters, open_lines, mapping, copied)
            lines.extend(data)
            mapping.extend([n] * len(data))
            files.append(meta)
        count += sum(len(t) + 1 for t in lines[start:])
        if count > docs.MAX_CHARS + 1:
            raise Diagnostic("E053", Span(n, 1), "file_data")
    log.info("expanded local numeric data files=%d rows=%d elapsed=%.4f", len(files),
             sum(f["rows"] for f in files), perf_counter() - started)
    return Expanded("\n".join(lines), tuple(files), _LineMap(mapping, copied))


def original_issue(issue, lines):
    def position(line, column):
        for start, end, n, original in getattr(lines, "copied", {}).get(line, ()):
            if start <= column <= end:
                return n, original + column - start
        return None

    def align(span):
        if not span:
            return None
        if first := position(span.line, span.column):
            last = position(span.end_line, span.end_column) or (first[0], first[1] + 1)
            return Span(*first, *last)
        first = lines[span.line - 1] if 0 < span.line <= len(lines) else span.line
        last = lines[span.end_line - 1] if 0 < span.end_line <= len(lines) else span.end_line
        if lines.count(first) > 1:
            return Span(first, 1, first, 2)
        return Span(first, span.column, last, span.end_column)
    return Diagnostic(issue.code, align(issue.span), issue.detail, related=align(issue.related))
