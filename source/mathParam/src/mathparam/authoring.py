"""Lossless, local edits on one mathParam source. No evaluation, Tk or model I/O."""
from dataclasses import dataclass, replace
from functools import wraps
from hashlib import sha256
import math
import re
from time import perf_counter
from unicodedata import normalize

from .documents import parse_table
from .language import parse, parse_expression, book_blocks
from .language._expression import Names, Reader, number
from .language._lex import (
    FUNCTIONS, FUNCTION_WORDS, LOOP_WORDS, MAX_CHARS, PLAN_WORDS, REDUCTIONS, SCIENCE_WORDS,
    Token, _CONTEXT, _NUMBER, _STATEMENTS,
    fence_regions, statements,
)
from .language._prediction import PredictionState, is_context_word, scan_predictions
from .language._syntax import Block, Statement, TableDraft
from .logging_api import get_logger
from .model import Diagnostic, Model, Parameter, Span

log = get_logger(__name__)
_PREDICTION_WORDS = {
    "predict": "预测入口",
    "from": "来自",
    "align": "对齐",
    "linear": "线性",
    "pchip": "保形",
    "nearest": "最近",
    "previous": "前值",
    "exact": "精确",
    "on": "选表",
    "with": "工况",
    "source": "来源",
    "rows": "行号",
}
_WORDS = (_STATEMENTS | _CONTEXT | SCIENCE_WORDS | LOOP_WORDS | _PREDICTION_WORDS
          | {"question": "问题", "param": "参数"})
_FUNCTION_EN = {zh: en for en, zh in FUNCTION_WORDS.items()}
_KEYWORD_BY_TEXT = {key: key for key in _WORDS}
for _keyword, _label in _WORDS.items():
    _KEYWORD_BY_TEXT.setdefault(_label, _keyword)
_KEYWORD_BY_TEXT["预测"] = "predict"
_PLAN_HEADS = {word for key in ("using", "tune", "chain") for word in (key, PLAN_WORDS[key])}
_TASKS = {"fit", "minimize", "maximize", "solve", "calculate"}
_SIMPLE_OPS = FUNCTIONS | {"number", "name", "+", "-", "*", "/", "^"}
_NEWLINE = re.compile(r"\r\n?|\n")
_KEEP = object()


def _keyword_key(token):
    """Return the canonical spelling only for a token that can be a DSL keyword."""
    if token.kind != "id":
        return None
    text = token.text.casefold() if token.text.isascii() else token.text
    return _KEYWORD_BY_TEXT.get(text)


def _is_prediction_header(tokens):
    return bool(tokens) and _keyword_key(tokens[0]) == "predict"


def _mark_prediction_header(tokens, tracker):
    """The entry name in ``predict python entry`` is user data, never a keyword."""
    if len(tokens) > 2 and tokens[2].kind in ("id", "quoted"):
        tracker.users.add(tokens[2].span)


def _mark_prediction_call(tokens, tracker, state):
    """Protect the registered call entry even when its spelling is a keyword alias."""
    if state is None:
        return
    depth = 0
    equal = None
    for i, token in enumerate(tokens):
        if token.kind in ("(", "["):
            depth += 1
        elif token.kind in (")", "]"):
            depth = max(0, depth - 1)
        elif token.kind == "=" and depth == 0:
            equal = i
            break
    if equal is None or equal + 2 >= len(tokens):
        return
    entry = tokens[equal + 1]
    if entry.kind == "id" and tokens[equal + 2].kind == "(" and state.is_entry_token(entry):
        tracker.users.add(entry.span)


def _mark_table_header(tokens, tracker):
    """Protect table column names and ``with`` condition names/references.

    ``_tokens`` keeps only the table header and its final closing bracket.  The
    header may contain a table name, column list, source/rows options and
    prediction conditions.  Only the actual option keywords are convertible.
    """
    header = tokens[:-1] if tokens and tokens[-1].kind == "]" else list(tokens)
    i = 1
    if i < len(header) and header[i].kind in ("string", "quoted"):
        i += 1
    if i < len(header) and header[i].kind == "(":
        depth = 0
        while i < len(header):
            token = header[i]
            if token.kind == "(":
                depth += 1
            elif token.kind == ")":
                depth -= 1
                i += 1
                if depth == 0:
                    break
                continue
            elif depth > 0 and token.kind in ("id", "quoted"):
                tracker.users.add(token.span)
            i += 1
    while i < len(header):
        token = header[i]
        key = _keyword_key(token)
        if key in ("with", "rows"):
            opening, closing = ("(", ")") if key == "with" else ("[", "]")
            i += 1
            if i < len(header) and header[i].kind == opening:
                depth = 0
                while i < len(header):
                    inner = header[i]
                    if inner.kind == opening:
                        depth += 1
                    elif inner.kind == closing:
                        depth -= 1
                        i += 1
                        if depth == 0:
                            break
                        continue
                    elif depth > 0 and inner.kind in ("id", "quoted"):
                        tracker.users.add(inner.span)
                    i += 1
            continue
        if key == "source":
            i += 1
            if i < len(header) and header[i].kind in ("string", "quoted"):
                i += 1
            continue
        if key == "from":
            i += 1
            while i < len(header):
                if header[i].kind in ("id", "quoted"):
                    tracker.users.add(header[i].span)
                i += 1
            break
        if token.kind in ("id", "quoted"):
            tracker.users.add(token.span)
        i += 1


def _tracked(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        start = perf_counter()
        log.debug("authoring %s started", fn.__name__)
        try:
            result = fn(*args, **kwargs)
        except Diagnostic as issue:
            log.debug("authoring %s rejected code=%s elapsed=%.6f",
                      fn.__name__, issue.code, perf_counter()-start)
            raise
        except Exception:
            log.exception("authoring %s failed elapsed=%.6f", fn.__name__, perf_counter()-start)
            raise
        log.debug("authoring %s completed elapsed=%.6f", fn.__name__, perf_counter()-start)
        return result
    return run


def _digest(text):
    if not isinstance(text, str):
        raise Diagnostic("E001")
    if len(text) > MAX_CHARS:
        raise Diagnostic("E053")
    try:
        return sha256(text.encode("utf-8")).hexdigest()
    except UnicodeEncodeError:
        raise Diagnostic("E001") from None


def _shift(span, offset):
    return replace(span, line=span.line+offset, end_line=span.end_line+offset)


def _simple(expr):
    stack = [expr]
    while stack:
        node = stack.pop()
        if node.op not in _SIMPLE_OPS:
            return False
        stack.extend(node.args)
    return True


@dataclass(frozen=True, slots=True)
class View:
    """One validated projection. Positions are absolute in the caller's original string."""
    digest: str
    mode: str
    block: int
    first: int
    model: Model
    formula: str
    target: str
    table: str
    editable: tuple[str, ...]
    formula_editable: bool
    line: int
    start: int
    end: int
    splittable: tuple[tuple[str, ...], ...] = ()

    @property
    def task(self):
        return self.model.task

    @property
    def title(self):
        return self.model.title

    @property
    def parameters(self) -> tuple[Parameter, ...]:
        return tuple(replace(p, span=_shift(p.span, self.first-1)) for p in self.model.parameters)

    @property
    def inferred(self):
        return self.model.inferred

    @property
    def columns(self):
        return self.model.columns

    @property
    def missing(self):
        return self.model.missing


@dataclass(frozen=True, slots=True)
class Change:
    """An atomic replacement, its exact constituent edits, and the parsed proposed document."""
    digest: str
    start: int
    end: int
    before: str
    after: str
    edits: tuple[tuple[int, int, str], ...]
    source: str
    view: View


def _selected(source, mode, block):
    if mode not in ("script", "expression"):
        raise Diagnostic("E052", detail="mode")
    blocks = book_blocks(source) if mode == "script" else ((1, source),)
    if type(block) is not int or not 1 <= block <= len(blocks):
        raise Diagnostic("E060")
    first, text = blocks[block-1]
    return first, text, sum(len(piece) for _, piece in blocks[:block-1])


def _tokens(text, mode, missing, base_dir=None):
    if mode == "expression":
        objective = parse_expression(text, phase="P7")
        model = Model("calculate", (), objective=objective)
    else:
        # Unsupported systems stay in the script view. Never extract a sub-formula as a model.
        if "时轴" in text or "timeline" in text.lower():
            for line in statements(text, phase="P7"):
                if line[0].keyword in ("timeline", "时轴"):
                    raise Diagnostic("E050", line[0].span, "system")
        model = parse(text, phase="P8", missing=missing, base_dir=base_dir)
    lines = []
    for line in statements(text, phase="P7"):
        if line[0].keyword == "table":
            # Keep the complete header (name, columns, source/rows, with
            # conditions) and the final bracket, not a second in-memory table.
            if len(line) >= 2 and line[-2].kind == "]":
                body = line[:-1]
                data_open = next((i for i in range(len(body) - 2, -1, -1)
                                  if body[i].kind == "["), None)
                if data_open is not None:
                    line = line[:data_open] + line[-2:]
        lines.append(line)
    return model, lines


def _primary(lines, model, mode):
    if mode == "expression":
        return lines[0][:-1], _simple(model.objective)
    if model.task not in _TASKS:
        return [], False
    keyword = "show" if model.task == "calculate" else model.task
    line = next(row[:-1] for row in lines if row[0].keyword == keyword)
    if keyword == "fit":
        fit = model.fits[0]
        return (line[3:-2] if fit.weight is not None else line[3:],
                len(model.fits) == 1 and _simple(fit.expr))
    if keyword == "solve":
        eq = model.equations[0]
        return line[1:], len(model.equations) == 1 and _simple(eq.left) and _simple(eq.right)
    return line[1:], _simple(model.objective)


def _real_names(row):
    """Return just the scalar names from an already parsed global declaration."""
    if row[0].keyword != "real" or row[0].span.line != row[-2].span.line:
        return ()
    names = [row[1]]
    cursor = 2
    while row[cursor].kind == ",":
        names.append(row[cursor+1])
        cursor += 2
    # Reject the whole line if any name has axes or the range is used for sampling.
    if row[cursor].kind == "[" or any(t.keyword == "search" for t in row[cursor:]):
        return ()
    return tuple(names)


class _Slice:
    """Locations tied to one fresh parse, never reused to edit a different revision."""

    def __init__(self, source, mode, block, missing, expected_digest=None, base_dir=None):
        digest = _digest(source)
        if expected_digest is not None and digest != expected_digest:
            raise Diagnostic("E041")
        first, text, base = _selected(source, mode, block)
        self.base_dir = base_dir
        try:
            model, self.lines = _tokens(text, mode, missing, base_dir)
        except Diagnostic as issue:
            related = _shift(issue.related, first-1) if issue.related else None
            raise Diagnostic(issue.code, _shift(issue.span, first-1), issue.detail, related=related) from None
        self.source = source
        self.text = text
        self.base = base
        self.starts = [base+int(text.startswith("\ufeff"))]
        self.starts.extend(base+m.end() for m in _NEWLINE.finditer(text))
        self.table = next((row for row in self.lines if row[0].keyword == "table"), None)
        table = self.extract(self.table[0], self.table[-2]) if self.table else ""
        self.singles = {}
        self.shared = {}
        for row in self.lines:
            names = _real_names(row)
            if len(names) == 1:
                self.singles[normalize("NFC", names[0].text)] = row
            elif names:
                group = tuple(normalize("NFC", token.text) for token in names)
                self.shared[group] = (names, row[-2])
        editable = tuple(p.name for p in model.parameters if p.inferred or p.name in self.singles)
        tokens, enabled = _primary(self.lines, model, mode)
        if tokens:
            start = self.at(tokens[0].span)
            end = self.stop(tokens[-1].span)
            line = first + tokens[0].span.line-1
            enabled = enabled and tokens[0].span.line == tokens[-1].span.line
        else:
            start = end = base
            line = first
        target = model.fits[0].column if model.fits else ""
        self.view = View(digest, mode, block, first, model, source[start:end], target,
                         table, editable, enabled, line, start, end, tuple(self.shared))

    def at(self, span):
        return self.starts[span.line-1] + span.column-1

    def stop(self, span):
        return self.starts[span.end_line-1] + span.end_column-1

    def extract(self, first, last):
        return self.source[self.at(first.span):self.stop(last.span)]

    def patch(self, edits):
        view = self.view
        ordered = tuple(sorted((a, b, s) for a, b, s in edits if s != self.source[a:b]))
        if not ordered:
            return Change(view.digest, view.start, view.start, "", "", (), self.source, view)
        start, end = ordered[0][0], ordered[-1][1]
        cursor, chunks = start, []
        for a, b, text in ordered:
            if not self.base <= cursor <= a <= b <= self.base+len(self.text):
                raise Diagnostic("E041")
            chunks.extend((self.source[cursor:a], text))
            cursor = b
        after = "".join(chunks)
        proposed = self.source[:start] + after + self.source[end:]
        result = inspect_source(proposed, view.mode, view.block, missing=view.missing,
                                base_dir=self.base_dir)
        if result.task != view.task or result.title != view.title:
            raise Diagnostic("E050", detail="task")
        return Change(view.digest, start, end, self.source[start:end], after, ordered, proposed, result)


@_tracked
def inspect_source(source: str, mode="script", block=1, *, missing="error", base_dir=None) -> View:
    return _Slice(source, mode, block, missing, base_dir=base_dir).view


@_tracked
def apply_change(source: str, change: Change) -> str:
    """Reject stale previews even if only a comment or a different block changed."""
    if (not isinstance(change, Change) or _digest(source) != change.digest or
            not 0 <= change.start <= change.end <= len(source) or
            source[change.start:change.end] != change.before):
        raise Diagnostic("E041")
    text = source[:change.start] + change.after + source[change.end:]
    if text != change.source or _digest(text) != change.view.digest:
        raise Diagnostic("E041")
    return text


def _one_formula(formula, fit=False):
    """A formula field must never append a new statement, comment or weight clause."""
    if not isinstance(formula, str) or not formula.strip(" \t"):
        raise Diagnostic("E011")
    if "\r" in formula or "\n" in formula or "\ufeff" in formula:
        raise Diagnostic("E050", detail="formula")
    text = formula.strip(" \t")
    row = next(statements(text, phase="P7"), None)
    if not row or row[-2].span.end_column != len(text)+1 or any(t.kind == "string" for t in row):
        raise Diagnostic("E050", detail="formula")
    if fit and len(row) > 2 and row[0].kind in ("id", "quoted") and row[1].kind == "=":
        if len(row) < 4:
            raise Diagnostic("E011")
        return text[row[2].span.column-1:], normalize("NFC", row[0].text)
    return text, None


def _column(tokens, target, explicit):
    if target is not None and not isinstance(target, str):
        raise Diagnostic("E021")
    name = (target or "").strip(" \t")
    if len(name) >= 2 and name[0] == name[-1] == "`":
        name = name[1:-1]
    name = normalize("NFC", name)
    if explicit is not None:
        if name and name != explicit:
            raise Diagnostic("E021", detail=explicit)
        name = explicit
    for token in tokens[2:]:
        if token.kind == ")":
            break
        if token.kind in ("id", "quoted") and normalize("NFC", token.text) == name:
            return name, ("`" + token.text + "`" if token.kind == "quoted" else token.text)
    raise Diagnostic("E021", detail=name)


@_tracked
def preview_formula(source: str, formula: str, mode="script", block=1, *, target=None,
                    missing="error", expected_digest=None, base_dir=None) -> Change:
    part = _Slice(source, mode, block, missing, expected_digest, base_dir=base_dir)
    view = part.view
    if not view.formula_editable:
        raise Diagnostic("E050", detail="formula")
    text, lhs = _one_formula(formula, view.task == "fit")
    edits = [(view.start, view.end, text)]
    if view.task == "fit":
        if target is None and lhs is None:
            target = view.target
        name, spelling = _column(part.table, target, lhs)
        if name != view.target:
            token = next(row[1] for row in part.lines if row[0].keyword == "fit")
            edits.append((part.at(token.span), part.stop(token.span), spelling))
    elif target:
        raise Diagnostic("E050", detail="column")
    change = part.patch(edits)
    if not change.view.formula_editable or change.view.formula != text:
        raise Diagnostic("E050", detail="formula")
    return change


def _numeric(value, current):
    if value is _KEEP:
        return current
    if value is None or (isinstance(value, str) and not value.strip(" \t")):
        return None
    if type(value) in (float, int):
        if type(value) is int and value.bit_length() > 53 or not math.isfinite(value):
            raise Diagnostic("E026")
        return float(value)
    if type(value) is not str:
        raise Diagnostic("E026")
    text = value.strip(" \t")
    unsigned = text[1:] if text.startswith(("-", "+")) else text
    if len(unsigned) > 128 or not _NUMBER.fullmatch(unsigned):
        raise Diagnostic("E026")
    return number(Token("number", text, Span()))


def _literal(value):
    return repr(value).removesuffix(".0")


def _options(param, chinese):
    options = []
    if param.lower is not None and param.upper is not None:
        key = "在" if chinese else "in"
        options.append(f"{key} [{_literal(param.lower)}, {_literal(param.upper)}]")
    elif param.lower is not None:
        options.append(">= " + _literal(param.lower))
    elif param.upper is not None:
        options.append("<= " + _literal(param.upper))
    if param.start is not None:
        options.append(("初猜 " if chinese else "start ") + _literal(param.start))
    return " ".join(options)


def _freeze(part, parameters, chinese):
    # Insert after the final statement's physical line, keeping attached comments,
    # following blank lines and the original presence/absence of a final line break.
    last = part.lines[-1][-2].span.end_line
    if last < len(part.starts):
        pos = part.starts[last]
        ending = "\r\n" if part.source[pos-2:pos] == "\r\n" else part.source[pos-1]
        lead, tail = "", ending
    else:
        pos = part.base + len(part.text)
        ending = next((m.group() for m in _NEWLINE.finditer(part.text)), "\n")
        lead, tail = ending, ""
    rows = []
    for param in parameters:
        if not param.inferred:
            continue
        name = part.source[part.at(param.span):part.stop(param.span)]
        prefix = ("实数 " if chinese else "real ") + name
        options = _options(param, chinese)
        rows.append(prefix + (" " + options if options else ""))
    return (pos, pos, lead + ending.join(rows) + tail)


def _explicit_edits(part, old, new):
    """Replace a changed number only. Replace an entire bound clause only if its form changes."""
    row = part.singles[new.name][:-1]
    chinese = row[0].text == "实数"
    begin = next((i for i in range(2, len(row)) if row[i].keyword == "start"), len(row))
    domain = row[2:begin]
    changed = []
    old_shape = old.lower is not None, old.upper is not None
    new_shape = new.lower is not None, new.upper is not None
    if old_shape != new_shape:
        log.debug("authoring bound presence lower/upper=%s -> %s", old_shape, new_shape)

    def edit_number(tokens, previous, value, *, insert_before=None):
        # Signed zero can be relevant even though ordinary float comparison treats it as equal.
        if repr(previous) == repr(value):
            return
        if tokens:
            start, end = part.at(tokens[0].span), part.stop(tokens[-1].span)
        else:
            start = end = part.at(insert_before.span)
        changed.append((start, end, "" if value is None else _literal(value)))

    if domain and domain[0].keyword == "in" and any(new_shape):
        # An empty slot has no number token. Insert at its delimiter so spelling,
        # spacing and the other (possibly signed) endpoint stay byte-for-byte intact.
        comma = next(i for i, t in enumerate(domain) if t.kind == ",")
        edit_number(domain[2:comma], old.lower, new.lower, insert_before=domain[comma])
        edit_number(domain[comma+1:-1], old.upper, new.upper, insert_before=domain[-1])
    elif old_shape == new_shape:
        if old.lower is not None:
            edit_number(domain[1:], old.lower, new.lower)
        elif old.upper is not None:
            edit_number(domain[1:], old.upper, new.upper)
    elif domain:
        bounds = _options(replace(new, start=None), chinese)
        first = part.at(domain[0].span) if bounds else part.stop(row[1].span)
        changed.append((first, part.stop(domain[-1].span), bounds))
    else:
        pos = part.stop(row[1].span)
        if old.start is None:
            return [(pos, pos, " " + _options(new, chinese))]
        changed.append((pos, pos, " " + _options(replace(new, start=None), chinese)))

    end = part.stop(row[-1].span)
    if old.start is not None:
        if new.start is not None:
            edit_number(row[begin+1:], old.start, new.start)
        else:
            changed.append((part.stop(row[begin-1].span), end, ""))
    elif new.start is not None:
        changed.append((end, end, (" 初猜 " if chinese else " start ") + _literal(new.start)))
    return changed


def _parameters(part, selected, chinese):
    current = part.view.model
    if current.task == "calculate":
        raise Diagnostic("E050", detail="parameter")
    updated = tuple(selected if selected is not None and selected.name == item.name else item
                    for item in current.parameters)
    freeze = selected is None or selected.inferred
    if freeze:
        if not current.inferred:
            return part.patch([])
        edits = [_freeze(part, updated, chinese)]
        updated = tuple(replace(item, inferred=False) for item in updated)
    else:
        old = next(p for p in current.parameters if p.name == selected.name)
        edits = _explicit_edits(part, old, selected)
    change = part.patch(edits)
    if change.view.model.fingerprint != replace(current, parameters=updated).fingerprint:
        raise Diagnostic("E050", detail="parameter_order")
    return change


@_tracked
def preview_parameter(source: str, name: str, lower=_KEEP, upper=_KEEP, start=_KEEP,
                      mode="script", block=1, *, chinese=False, missing="error", expected_digest=None,
                      base_dir=None) -> Change:
    part = _Slice(source, mode, block, missing, expected_digest, base_dir=base_dir)
    if not isinstance(name, str) or normalize("NFC", name) not in part.view.editable:
        raise Diagnostic("E050", detail="parameter")
    param = next(p for p in part.view.model.parameters if p.name == normalize("NFC", name))
    updated = replace(param, lower=_numeric(lower, param.lower), upper=_numeric(upper, param.upper),
                      start=_numeric(start, param.start))
    return _parameters(part, updated, chinese)


@_tracked
def preview_declarations(source: str, mode="script", block=1, *, chinese=False, missing="error",
                         expected_digest=None, base_dir=None) -> Change:
    return _parameters(_Slice(source, mode, block, missing, expected_digest, base_dir=base_dir),
                       None, chinese)


@_tracked
def preview_split_declarations(source: str, mode="script", block=1, *, name=None, missing="error",
                               expected_digest=None, base_dir=None) -> Change:
    """Split shared real declarations in the selected block, optionally naming one member."""
    part = _Slice(source, mode, block, missing, expected_digest, base_dir=base_dir)
    if name is not None:
        if not isinstance(name, str):
            raise Diagnostic("E050", detail="shared_real")
        name = normalize("NFC", name)
    edits = []
    size = len(source)
    for group, (tokens, last) in part.shared.items():
        if name is not None and name not in group:
            continue
        line = tokens[0].span.line
        # A final line without a terminator inherits its nearest preceding ending.
        boundary = part.starts[min(line, len(part.starts)-1)]
        ending = "\r\n" if source[boundary-2:boundary] == "\r\n" else source[boundary-1:boundary]
        prefix = source[part.starts[line-1]:part.at(tokens[0].span)]
        suffix = source[part.stop(tokens[-1].span):part.stop(last.span)]
        # Replace name separators only. Original identifiers and the sole trailing
        # comment stay in place, including any Unicode spelling and signed zeros.
        replacement = suffix + (ending or "\n") + prefix
        for left, right in zip(tokens, tokens[1:]):
            a, b = part.stop(left.span), part.at(right.span)
            size += len(replacement) - (b-a)
            edits.append((a, b, replacement))
    if not edits:
        raise Diagnostic("E050", detail="shared_real")
    if size > MAX_CHARS:
        raise Diagnostic("E053", detail="source")
    change = part.patch(edits)
    if change.view.model.fingerprint != part.view.model.fingerprint:
        raise Diagnostic("E050", detail="parameter_order")
    log.debug("split shared real declarations separators=%d", len(edits))
    return change


class _TrackedNames(Names):
    """The production reader marks every user identifier, including each/calculus binders."""
    def __init__(self):
        super().__init__("P7")
        self.users = set()

    def record(self, token):
        self.users.add(token.span)
        return super().record(token)


@_tracked
def preview_keywords(source: str, chinese: bool, mode="script", block=1, *, missing="error",
                     expected_digest=None, base_dir=None) -> Change:
    part = _Slice(source, mode, block, missing, expected_digest, base_dir=base_dir)
    tracker = _TrackedNames()
    prediction = None
    if mode == "script" and ("predict" in part.text.casefold() or "预测" in part.text):
        scanned = scan_predictions(part.text, base_dir=part.base_dir, phase="P8")
        if scanned.sources:
            prediction = PredictionState(scanned)
    trace = Block(tracker, allow_plan=mode == "script", prediction=prediction)
    edits = []
    for index, row in enumerate(part.lines):
        tokens = row[:-1]
        if mode == "expression":
            reader = Reader(row, tracker)
            reader.expression()
            reader.finish()
        elif _is_prediction_header(tokens):
            _mark_prediction_header(tokens, tracker)
        elif tokens and is_context_word(tokens[0], "loss", "error"):
            # Loss IDs, including an arbitrary Python score function, are
            # independent of mathematical vocabulary and strategy settings.
            continue
        elif tokens and tokens[0].keyword in _PLAN_HEADS:
            # Strategy lines are outside the keyword wizard's editable fields.
            continue
        elif tokens and tokens[0].keyword == "table":
            _mark_table_header(tokens, tracker)
            # The next fit may reuse the same response for a new table.
            trace.tables.append(TableDraft(tokens[0].span, len(trace.fits)))
        else:
            Statement(row, trace).read(first=index == 0)
            _mark_prediction_call(tokens, tracker, prediction)
        for i, token in enumerate(tokens):
            if token.kind != "id" or token.span in tracker.users:
                continue
            if not chinese and token.text.isascii():
                continue
            # Translate spellings, not normalized ops: sum/total and for/each
            # must round-trip independently. A registered predictor was marked
            # above, so its name stays user-owned even if followed by '('.
            if i+1 < len(tokens) and tokens[i+1].kind == "(" and (
                    token.keyword in FUNCTION_WORDS or token.text in _FUNCTION_EN):
                key = _FUNCTION_EN.get(token.text, token.keyword)
                if mode == "expression" and chinese and key in REDUCTIONS:
                    # Standalone calculator conversions historically leave
                    # the original aggregate names (e.g. total) untouched.
                    continue
                replacement = FUNCTION_WORDS[key] if chinese else key
            else:
                key = _keyword_key(token)
                if key is None:
                    continue
                replacement = _WORDS[key] if chinese else key
            edits.append((part.at(token.span), part.stop(token.span), replacement))
    if mode == "script":
        regions = fence_regions(part.text) if "```" in part.text else ()
        fences = tuple((part.base + fence.start_offset, part.base + fence.end_offset)
                       for fence in regions)
        for start, stop, _replacement in edits:
            if any(start < fence_stop and stop > fence_start for fence_start, fence_stop in fences):
                raise Diagnostic("E050", detail="keywords")
    change = part.patch(edits)
    if change.view.model.fingerprint != part.view.model.fingerprint:
        raise Diagnostic("E050", detail="keywords")
    return change


@_tracked
def new_model(task: str, formula: str, *, target="", table="", chinese=False) -> str:
    """Create a script from a formula and explicit in-memory data. No path or URL inputs."""
    if not isinstance(task, str) or task not in _TASKS:
        raise Diagnostic("E050", detail="task")
    text, lhs = _one_formula(formula, task == "fit")
    key = "show" if task == "calculate" else task
    head = _WORDS[key] if chinese else key
    if task == "fit":
        if not isinstance(table, str) or not table.strip():
            raise Diagnostic("E031")
        table = table.removeprefix("\ufeff")
        if re.match(r"^[ \t]*(?:table|表格)[ \t]*\(", table, re.I | re.ASCII):
            inline = table
        else:
            inline = parse_table(table)
            if chinese:
                inline = "表格" + inline[len("table"):]
        rows = list(statements(inline, phase="P7"))
        if len(rows) != 1 or rows[0][0].keyword != "table":
            raise Diagnostic("E050", detail="table")
        _, column = _column(rows[0], target, lhs)
        result = f"{head} {column} = {text}\n{inline}"
    else:
        if table or target:
            raise Diagnostic("E050", detail="table")
        result = f"{head} {text}"
    view = inspect_source(result)
    if view.task != task or view.formula != text:
        raise Diagnostic("E050", detail="formula")
    return result
