"""Parse table-local observation selectors and bind immutable masks before solving.

Row ranges are inclusive. Static conditions use the DSL tokens and a small set of
array operations, never model evaluation or arbitrary Python code.
"""
from dataclasses import dataclass
import operator
from time import perf_counter
from unicodedata import normalize

import numpy as np

from ..logging_api import get_logger
from ..model import Diagnostic, Expr, Span
from ._expression import number
from ._lex import MAX_DEPTH
from ._prediction import _fold_constant

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Rule:
    span: Span
    source: bool
    items: dict
    text: str


def _integer(reader):
    sign = -1 if reader.eat("-") else 1
    token = reader.need("number", "E030")
    if not token.text.isdecimal() or not 1 <= int(token.text) <= 2**53-1:
        raise Diagnostic("E030", token.span, "fitRows")
    return sign * int(token.text)


def _ranges(reader):
    reader.need("[")
    ranges = []
    while True:
        start = None if reader.token.kind in (":", "..") else _integer(reader)
        end, step = start, 1
        if reader.eat(":") or reader.eat(".."):
            end = None if reader.token.kind in (":", "]", ",") else _integer(reader)
            if reader.eat(":"):
                step = _integer(reader)
                if step < 1:
                    raise Diagnostic("E030", reader.tokens[reader.pos-1].span, "fitRows")
        ranges.append((start, end, step))
        if not reader.eat(","):
            break
    reader.need("]")
    return ranges


_OPS = {"or": (1, np.logical_or), "and": (2, np.logical_and),
        "=": (3, operator.eq), "<>": (3, operator.ne), "!=": (3, operator.ne),
        "<": (3, operator.lt), ">": (3, operator.gt), "<=": (3, operator.le), ">=": (3, operator.ge),
        "+": (4, operator.add), "-": (4, operator.sub), "*": (5, operator.mul),
        "/": (5, operator.truediv), "%": (5, operator.mod), "^": (7, operator.pow)}
_UNARY = {"abs": np.abs, "sqrt": np.sqrt, "exp": np.exp, "log": np.log, "ln": np.log,
          "sin": np.sin, "cos": np.cos, "floor": np.floor, "ceil": np.ceil,
          "not": np.logical_not, "isfinite": np.isfinite, "ismissing": np.isnan,
          "neg": operator.neg, "pos": operator.pos}


def _condition(reader, minimum=1, depth=0):
    if depth >= MAX_DEPTH:
        raise Diagnostic("E013", reader.token.span)
    token = reader.take()
    key = token.keyword
    if token.kind == "(":
        left = _condition(reader, depth=depth+1)
        reader.need(")")
    elif token.kind in ("+", "-") or key == "not":
        op = {"+": "pos", "-": "neg"}.get(token.kind, "not")
        child = _condition(reader, 3 if key == "not" else 6, depth+1)
        left = Expr(op, args=(child,), span=token.span)
    elif token.kind == "number":
        left = Expr("number", number(token), span=token.span)
    elif token.kind == "string":
        left = Expr("string", token.text, span=token.span)
    elif token.kind in ("id", "quoted"):
        if reader.eat("("):
            if key not in _UNARY:
                raise Diagnostic("E021", token.span, token.text)
            arg = _condition(reader, depth=depth+1)
            reader.need(")")
            left = Expr(key, args=(arg,), span=token.span)
        else:
            left = Expr("name", normalize("NFC", token.text), span=token.span)
    else:
        raise Diagnostic("E011", token.span, "fitWhere")
    while True:
        token = reader.token
        op = token.keyword or token.kind
        if op not in _OPS or _OPS[op][0] < minimum:
            return left
        depth += 1
        if depth >= MAX_DEPTH:
            raise Diagnostic("E013", token.span)
        reader.take()
        if op == "=":
            reader.eat("=")
        elif op == "<" and reader.eat(">"):
            op = "<>"
        prec = _OPS[op][0]
        if prec == 3 and left.op in _OPS and _OPS[left.op][0] == 3:
            raise Diagnostic("E011", token.span, "fitWhere")
        right = _condition(reader, prec if op == "^" else prec+1, depth)
        left = Expr(op, args=(left, right), span=token.span)


def _where(reader):
    reader.need("(")
    expr = _condition(reader)
    reader.need(")")
    return expr


def read_rule(reader, table):
    start = reader.pos
    head = reader.take()
    key = head.keyword
    if key in table.rules:
        raise Diagnostic("E020", head.span, head.text, related=table.rules[key].span)
    rows = key == "fitrows"
    source = rows and reader.token.keyword in ("source", "来源")
    if source:
        reader.take()
    read = _ranges if rows else _where
    items = {}
    if reader.token.kind == "[" and reader.tokens[reader.pos+1].kind in ("id", "quoted"):
        reader.take()
        while True:
            token = reader.take()
            if token.kind not in ("id", "quoted"):
                raise Diagnostic("E011", token.span, head.text)
            name = normalize("NFC", token.text)
            if name in items:
                raise Diagnostic("E020", token.span, name)
            reader.need("=")
            items[name] = (token.span, read(reader))
            if reader.eat("]"):
                break
            reader.eat(",")
    else:
        items[None] = (head.span, read(reader))
    text = "".join(t.leading + ('"' + t.text + '"' if t.kind == "string" else t.text)
                   for t in reader.tokens[start:reader.pos]).strip()
    table.rules[key] = Rule(head.span, source, items, text)


def _row_mask(ranges, ids, source, span):
    lo, hi = int(ids.min()), int(ids.max())
    result = np.zeros(len(ids), dtype=bool)
    singles = set()
    for start, end, step in ranges:
        def bound(v, default):
            if v is None:
                return default
            if v < 0:
                if source:
                    raise Diagnostic("E030", span, "fitRows source")
                v = hi+v+1
            if v < 1 or (not source and v > hi):
                raise Diagnostic("E030", span, "fitRows")
            return v
        a, b = bound(start, lo), bound(end, hi)
        if a > b:
            raise Diagnostic("E030", span, "fitRows")
        if a == b:
            singles.add(a)
        elif source:
            result |= (ids >= a) & (ids <= b) & ((ids-a) % step == 0)
        else:
            result[a-1:b:step] = True
    if singles:
        result |= np.isin(ids, list(singles))
    return result


def _evaluate(expr, lookup):
    if expr.op in ("number", "string"):
        return expr.value
    if expr.op == "name":
        return lookup(expr)
    args = [_evaluate(a, lookup) for a in expr.args]
    try:
        if expr.op in _UNARY:
            return _UNARY[expr.op](*args)
        if any(isinstance(v, str) for v in args) and expr.op not in ("=", "<>", "!="):
            raise TypeError
        return _OPS[expr.op][1](*args)
    except (TypeError, ArithmeticError, ValueError):
        raise Diagnostic("E026", expr.span, "fitWhere") from None


def bind_masks(block, draft, fits, numbers, selected, index):
    started = perf_counter()
    log.debug("selection start table=%d rows=%d rules=%s", index+1, len(numbers), tuple(draft.rules))
    try:
        masks = _bind(block, draft, fits, numbers, selected, index)
    except Diagnostic:
        log.debug("selection invalid table=%d", index+1, exc_info=True)
        raise
    log.debug("selection bound table=%d responses=%d elapsed=%.6f", index+1, len(masks), perf_counter()-started)
    return masks


def _bind(block, draft, fits, numbers, selected, index):
    if not fits:
        raise Diagnostic("E025", next(iter(draft.rules.values())).span, "fitRows/fitWhere")
    size = len(numbers)
    names = {f.column for f in fits}
    meta = {c.name: c for c in draft.conditions}
    if block.prediction:
        # Prediction binding already resolved per-table vectors and frozen names.
        cache = dict(block.prediction.meta_by_table_index[index])
        cache.update({k: v for k, v in block.prediction.strings.items() if k not in cache})
    else:
        cache = {}
        for name, item in meta.items():
            if name in draft.columns or any(p.name == name for p in block.parameters):
                raise Diagnostic("E020", item.span, name)
            if item.kind == "values":
                if len(item.value) != len(block.tables):
                    raise Diagnostic("E028", item.span, "condition_length")
                cache[name] = item.value[index]
            elif item.kind == "array":
                raise Diagnostic("E028", item.span, name)
            elif item.kind == "name" and item.value not in block.definitions:
                raise Diagnostic("E021", item.span, item.value)

    def lookup(expr):
        name = expr.value
        if name in cache:
            if isinstance(cache[name], (tuple, list)):
                raise Diagnostic("E028", expr.span, name)
            return cache[name]
        if name in draft.columns:
            j = draft.columns.index(name)
            value = np.asarray([r[j] for r in draft.rows], dtype=float)
        elif name in meta and meta[name].kind in ("number", "string"):
            value = meta[name].value
        else:
            key = meta[name].value if name in meta and meta[name].kind == "name" else name
            if key not in block.definitions or key in block.derived_names:
                raise Diagnostic("E021", expr.span, name)
            value = _fold_constant(block.definitions[key], block.definitions, {key})
        cache[name] = value
        return value

    masks = {f.column: np.ones(size, dtype=bool) for f in fits}
    for key, rule in draft.rules.items():
        ids = np.asarray(numbers, dtype=np.int64) if rule.source else np.arange(1, size+1)
        for name, (span, spec) in rule.items.items():
            if name is not None and name not in names:
                raise Diagnostic("E021", span, name)
            if key == "fitrows":
                mask = _row_mask(spec, ids, rule.source, span)
            else:
                with np.errstate(all="ignore"):
                    mask = np.asarray(_evaluate(spec, lookup))
                if mask.dtype.kind != "b" or mask.shape not in ((), (size,)):
                    raise Diagnostic("E026", span, "fitWhere")
            for column in names if name is None else (name,):
                masks[column] &= mask
    result = []
    for fit in fits:
        values = masks[fit.column]
        if selected is not None:
            values = values[slice(*selected)]
        if not values.any():
            raise Diagnostic("E031", next(reversed(draft.rules.values())).span, fit.column)
        result.append(tuple(values.tolist()))
    return tuple(result)
