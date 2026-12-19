"""Adapt mathParam question/table blocks for the formula-search window."""
import csv
import io
import math
from time import perf_counter

from .language import book_blocks
from .language._syntax import read_block
from .logging_api import get_logger
from .model import Diagnostic


log = get_logger(__name__)


def table_views(source: str, block: int | None = None):
    """Return the parsed tables of one question block without evaluating the model."""
    if not isinstance(source, str) or not source.strip():
        return []
    try:
        blocks = book_blocks(source)
    except Diagnostic:
        return []
    if not blocks:
        return []
    index = 1 if block is None else int(block)
    if not 1 <= index <= len(blocks):
        return []
    _, text = blocks[index - 1]
    try:
        parsed = read_block(text, "P10")
    except Diagnostic as issue:
        if issue.code != "E025":
            log.debug("formula search table read rejected code=%s detail=%s", issue.code, issue.detail)
            return []
        try:
            parsed = read_block(text + "\nminimize 0", "P10")
        except Diagnostic as retry:
            log.debug("formula search table fallback rejected code=%s detail=%s", retry.code, retry.detail)
            return []
    views = []
    for number, table in enumerate(parsed.tables, 1):
        if not table.columns or not table.rows:
            continue
        views.append(dict(
            index=number,
            name=table.name or f"table {number}",
            columns=tuple(table.columns),
            rows=tuple(tuple(row) for row in table.rows),
        ))
    log.debug("formula search table views block=%d tables=%d", index, len(views))
    return views


def numeric_view(view: dict, response: str | None = None):
    """Select predictors and one response, dropping rows with non-finite cells."""
    columns = tuple(view.get("columns", ()))
    if len(columns) < 2:
        raise ValueError("formula_search_columns")
    response = response if response in columns else ("y" if "y" in columns else columns[-1])
    predictors = tuple(column for column in columns if column != response)
    chosen = (*predictors, response)
    indexes = [columns.index(column) for column in chosen]
    rows, dropped = [], 0
    for row in view.get("rows", ()):
        if len(row) < len(columns):
            dropped += 1
            continue
        values = [row[i] for i in indexes]
        if any(value is None or not math.isfinite(float(value)) for value in values):
            dropped += 1
            continue
        rows.append([float(value) for value in values])
    if len(rows) < 2:
        raise ValueError("formula_search_rows")
    return dict(columns=chosen, predictors=predictors, response=response,
                rows=tuple(tuple(row) for row in rows), dropped=dropped,
                input_names=("x",) if len(predictors) == 1
                else tuple(f"x{i}" for i in range(1, len(predictors) + 1)))


def _number(text: str) -> float:
    value = float(text.strip().replace("−", "-"))
    if not math.isfinite(value):
        raise ValueError("formula_search_number")
    return value


def parse_clipboard(text: str):
    """Parse pasted TSV, CSV or whitespace-separated numeric rows."""
    started = perf_counter()
    if not isinstance(text, str) or not text.strip():
        raise ValueError("formula_search_clipboard")
    clean = text.lstrip("\ufeff").replace("，", ",")
    if "\t" in clean or "," in clean:
        delimiter = "\t" if "\t" in clean else ","
        raw_rows = list(csv.reader(io.StringIO(clean, newline=""), delimiter=delimiter, strict=True))
    else:
        raw_rows = [line.split() for line in clean.splitlines()]
    raw_rows = [row for row in raw_rows if any(cell.strip() for cell in row)]
    if not raw_rows:
        raise ValueError("formula_search_clipboard")
    width = len(raw_rows[0])
    if width < 2 or any(len(row) != width for row in raw_rows):
        raise ValueError("formula_search_columns")
    rows = []
    for row in raw_rows:
        try:
            rows.append([_number(cell) for cell in row])
        except (TypeError, ValueError):
            if not rows:
                continue  # header row
            raise ValueError("formula_search_number") from None
    if len(rows) < 2:
        raise ValueError("formula_search_rows")
    log.info("formula search clipboard parsed rows=%d cols=%d elapsed=%.4f",
             len(rows), width, perf_counter() - started)
    return rows
