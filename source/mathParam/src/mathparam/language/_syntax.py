"""Statement grammar and parameter domains for one isolated model."""
from dataclasses import dataclass, field, replace
from decimal import Decimal
from itertools import product
import math
from unicodedata import normalize

from .. import MAX_EXACT_INTEGER
from ..method_ids import method_id
from ..logging_api import get_logger
from ..model import Diagnostic, Expr, Fit, Parameter, PlotSpec, Relation, Span, Strategy
from ._expression import MAX_AXES, Names, Reader, indexed, number
from ._lex import (COMPARISON_OPS, HEADS, LOGIC_REDUCTIONS, P3, PARAM_METADATA, PHRASE_KEYWORDS,
                   PLAN_WORDS, PREDICATES, PREDICTION_WORDS,
                   RESERVED, ROUNDING_ALIASES, SCIENCE_HEADS, Token, phrase_keyword, statements)
from ._prediction import (ArgDraft, CallDraft, ConditionDraft, TableRefDraft,
                          align_method, is_context_word)
from ._separators import COMMA, consistent, gap_kind, require_gap

log = get_logger(__name__)
MAX_PARAMETERS = 4096
MAX_COLUMNS = 512
MAX_ROWS = 100_000
MAX_VALUES = 4096
MAX_DECLARATIONS = 8192
KINDS = {"real", "whole", "integer", "binary", "choice"}
INTEGER_KINDS = {"whole", "integer", "binary"}
METADATA_SPELLING = {
    "names": "paramNames", "upper": "paramUpper", "lower": "paramLower",
    "start": "paramStart", "decimals": "paramDecimals",
}
RELATIONS = frozenset(COMPARISON_OPS)
REQUIRE_PREDICATES = PREDICATES | LOGIC_REDUCTIONS
_PLAN = {zh: name for name, zh in PLAN_WORDS.items()}
_PLAN["fastfit"] = "fast_fit"
_PLAN["fastrefine"] = "fast_refine"
_SWITCH = {"on": True, "off": False, "true": True, "false": False, "开": True, "关": False}
_REFINEMENTS = {"local": "local", "population": "population", "hybrid": "hybrid",
                "局部": "local", "继承种群": "population", "三阶段": "hybrid"}
_PLAN.update(右端上限="max_rhs", 分析上限="max_analysis")
_LOSSES = {
    "sse": "sse", "mse": "mse", "rmse": "rmse", "mae": "mae",
    "std_sse": "std_sse", "range_sse": "range_sse", "rms_sse": "rms_sse",
    "平方和": "sse", "均方误差": "mse", "均方根误差": "rmse", "平均绝对误差": "mae",
    "标准差平方和": "std_sse", "极差平方和": "range_sse", "均方根平方和": "rms_sse",
}
_PLOT = {"groupplot": "group", "分表图": "group", "slotplot": "slot", "跨表图": "slot"}
DATA_HEADS = frozenset(_PLOT) | {"error", "loss", PREDICTION_WORDS["error"], PREDICTION_WORDS["loss"]}


@dataclass(slots=True)
class TableDraft:
    span: Span
    fit_mark: int
    name: str = ""
    source: str = ""
    columns: list[str] = field(default_factory=list)
    column_spans: list[Span] = field(default_factory=list)
    rows: list[tuple[float | None, ...]] = field(default_factory=list)
    cell_spans: list[tuple[Span, ...]] = field(default_factory=list)
    row_numbers: tuple[int, ...] = ()
    from_columns: bool = False
    conditions: list[ConditionDraft] = field(default_factory=list)
    rules: dict = field(default_factory=dict)


@dataclass(slots=True)
class Block:
    names: Names
    title: str = ""
    declarations: dict[str, Span] = field(default_factory=dict)
    arrays: dict[str, tuple[range, ...]] = field(default_factory=dict)
    parameters: list[Parameter] = field(default_factory=list)
    definitions: dict[str, Expr] = field(default_factory=dict)
    derived_names: set[str] = field(default_factory=set)
    columns: list[str] = field(default_factory=list)
    rows: list[tuple[float | None, ...]] = field(default_factory=list)
    cell_spans: list[tuple[Span, ...]] = field(default_factory=list)
    fits: list[Fit] = field(default_factory=list)
    needed_columns: dict[str, Span] = field(default_factory=dict)
    objective: Expr | None = None
    equations: list[Relation] = field(default_factory=list)
    constraints: list[Relation] = field(default_factory=list)
    parameter_constraints: list[Relation] = field(default_factory=list)
    param_data: dict[str, object] = field(default_factory=dict)
    param_spans: dict[str, Span] = field(default_factory=dict)
    param_origins: dict[str, tuple[str, str]] = field(default_factory=dict)
    param_aliases: dict[str, Expr] = field(default_factory=dict)
    warnings: list[tuple[str, Span, str]] = field(default_factory=list)
    task: str = ""
    task_span: Span = field(default_factory=Span)
    allow_plan: bool = False
    strategy: Strategy = Strategy()
    sweeps: dict[str, tuple[float, ...]] = field(default_factory=dict)
    readouts: dict[str, Expr] = field(default_factory=dict)
    missing_policy: str | None = None
    tables: list[TableDraft] = field(default_factory=list)
    plot_spec: PlotSpec | None = None
    plot_span: Span = field(default_factory=Span)
    loss: str | None = None
    loss_span: Span = field(default_factory=Span)
    prediction: object | None = None

    def reserve(self, name: str, span: Span) -> None:
        if name in self.declarations:
            raise Diagnostic("E020", span, name, related=self.declarations[name])
        if len(self.declarations) >= MAX_DECLARATIONS:
            raise Diagnostic("E013", span)
        self.declarations[name] = span

    def select(self, task: Token) -> None:
        if self.task and not (task.keyword == self.task and self.names.phase in ("P4", "P7")
                              and task.keyword in ("fit", "solve")):
            raise Diagnostic("E025", task.span, related=self.task_span)
        self.task = task.keyword
        self.task_span = task.span


class Statement(Reader):
    def __init__(self, tokens: list[Token], block: Block):
        super().__init__(tokens, block.names)
        self.block = block

    def column(self, *, header: bool = False) -> str:
        if self.token.kind not in ("id", "quoted"):
            raise Diagnostic("E033" if header else "E011", self.token.span)
        token = self.take()
        name = self.names.record(token)
        if header:
            local = self.block.tables[-1]
            if name in local.columns:
                raise Diagnostic("E020", token.span, name, related=local.column_spans[local.columns.index(name)])
            local.column_spans.append(token.span)
            if name not in self.block.columns:
                self.block.reserve(name, token.span)
                self.block.columns.append(name)
        else:
            self.block.needed_columns.setdefault(name, token.span)
        return name

    def values(self) -> tuple[float, ...]:
        self.need("[")
        result = []
        delimiter = None
        while True:
            if len(result) >= MAX_VALUES:
                raise Diagnostic("E013", self.token.span)
            result.append(self.signed(code="E026"))
            if self.token.kind == "]":
                break
            if self.token.kind == ",":
                delimiter = consistent(delimiter, COMMA, self.token.span)
                self.take()
                continue
            quoted = []
            previous = self.tokens[self.pos-1]
            detected = require_gap(previous, self.token)
            delimiter = consistent(delimiter, detected, self.token.span)
        self.need("]")
        return tuple(result)

    def binding_word(self) -> str:
        if self.word("as"):
            return "as"
        self.need("=")
        return "="

    def identifier_values(self) -> tuple[tuple[str, Span], ...]:
        self.need("[")
        result = []
        delimiter = None
        while True:
            if len(result) >= MAX_VALUES:
                raise Diagnostic("E013", self.token.span)
            token = self.need("id")
            result.append((self.names.record(token), token.span))
            if self.token.kind == "]":
                break
            if self.token.kind == ",":
                delimiter = consistent(delimiter, COMMA, self.token.span)
                self.take()
                continue
            detected = require_gap(self.tokens[self.pos-1], self.token)
            delimiter = consistent(delimiter, detected, self.token.span)
        self.need("]")
        return tuple(result)

    def _metadata_name(self, token: Token) -> str | None:
        return PARAM_METADATA.get(token.keyword) or PARAM_METADATA.get(token.text)

    def _store_metadata(self, token: Token, key: str, value, kind: str = "") -> None:
        if key in self.block.param_spans:
            raise Diagnostic("E020", token.span, token.text, related=self.block.param_spans[key])
        self.block.param_data[key] = value
        self.block.param_spans[key] = token.span
        self.block.param_origins[key] = (token.keyword, kind)
        if key == "start" and token.keyword == "paraminitial" and kind == "whole":
            self.block.warnings.append(("param_initial_real", token.span, "paramInitial"))

    def param_names_statement(self, head: Token) -> None:
        self.binding_word()
        values = self.identifier_values()
        if not values:
            raise Diagnostic("E026", head.span, "parameter_count")
        self._store_metadata(head, "names", values)
        self.finish()

    def param_array_statement(self, head: Token, kind: str) -> None:
        name = self.take()
        key = self._metadata_name(name)
        if key is None or key == "names":
            raise Diagnostic("E020", name.span, name.text)
        self.binding_word()
        values = self.values()
        self._store_metadata(name, key, values, kind)
        self.finish()

    def param_alias_statement(self, head: Token) -> None:
        name = self.take()
        key = self._metadata_name(name)
        if key is None or key == "names":
            raise Diagnostic("E020", name.span, name.text)
        self.binding_word()
        expression = self.expression()
        if key in self.block.param_spans or key in self.block.param_aliases:
            previous = self.block.param_spans.get(key, name.span)
            raise Diagnostic("E020", name.span, name.text, related=previous)
        self.block.param_aliases[key] = expression
        self.block.param_spans[key] = name.span
        self.block.param_origins[key] = ("let", "")
        self.finish()

    def _constraint(self, left: Expr) -> Relation:
        if self.token.kind not in RELATIONS:
            raise Diagnostic("E011", self.token.span)
        op = self.take().kind
        right = self.expression(each_suffix=self.names.phase == "P7")
        if self.word("each"):
            left, right = self._each(left, right)
            log.debug("constraint loop parsed line=%d", left.span.line)
        return Relation(left, op, right)

    def bounds(self, *, real_domain: bool = False) -> tuple[float | None, float | None]:
        """An omitted endpoint means unbounded only in an explicit real domain."""
        start = self.need("[")
        lo = None if self.token.kind == "," else self.signed()
        self.need(",")
        hi = None if self.token.kind == "]" else self.signed()
        end = self.need("]")
        if lo is None or hi is None:
            if not real_domain or (lo is None and hi is None):
                span = Span(start.span.line, start.span.column, end.span.end_line, end.span.end_column)
                raise Diagnostic("E026", span, "omit_real_domain" if real_domain else "finite_bounds")
            log.debug("real domain line=%d unbounded=%s", start.span.line, "lower" if lo is None else "upper")
        elif lo > hi:
            raise Diagnostic("E026", start.span)
        return lo, hi

    def names_list(self) -> list[tuple[str, Span]]:
        names = []
        while True:
            token = self.need("id")
            base = self.names.record(token)
            self.block.reserve(base, token.span)
            remaining = MAX_PARAMETERS - len(self.block.parameters) - len(names)
            if remaining <= 0:
                raise Diagnostic("E013", token.span)
            if self.token.kind == "[":
                self.p4()
                self.take()
                axes = []
                size = 1
                while True:
                    if len(axes) >= MAX_AXES:
                        raise Diagnostic("E013", self.token.span)
                    lo = self.integer()
                    self.need("..", "E028")
                    hi = self.integer()
                    if lo > hi:
                        raise Diagnostic("E028", token.span)
                    size *= hi - lo + 1
                    if size > remaining:
                        raise Diagnostic("E013", token.span)
                    axes.append(range(lo, hi+1))
                    if not self.eat(","):
                        break
                self.need("]", "E028")
                self.block.arrays[base] = tuple(axes)
                for coordinates in product(*axes):
                    key = indexed(base, coordinates)
                    self.block.reserve(key, token.span)
                    names.append((key, token.span))
            else:
                names.append((base, token.span))
            if not self.eat(","):
                break
        return names

    def parameter(self, head: Token) -> None:
        scope, kind = "global", head.keyword
        if kind in ("row", "group"):
            scope = kind
            kind = self.need("id").keyword
            if kind not in KINDS:
                raise Diagnostic("E011", head.span)
        if kind in ("real", "whole", "integer") and self.token.kind == "id":
            if self._metadata_name(self.token) is not None:
                return self.param_array_statement(head, kind)
        names = self.names_list()
        lower = upper = start = search = group = None
        choices = ()
        decimals = None
        if kind == "binary":
            lower, upper = 0.0, 1.0
        elif kind == "choice":
            if not self.word("in"):
                raise Diagnostic("E011", self.token.span)
            choices = self.values()
            if len(set(choices)) != len(choices) or any(abs(x) >= 2**53 for x in choices):
                raise Diagnostic("E026", head.span)
            lower, upper = min(choices), max(choices)
        else:
            if self.word("in"):
                lower, upper = self.bounds(real_domain=kind == "real")
            elif self.token.kind in (">=", "<="):
                self.p4()
                if self.take().kind == ">=":
                    lower = self.signed()
                else:
                    upper = self.signed()
            if self.token.keyword == "search":
                self.p4()
                keyword = self.take()
                search = self.bounds()
                if ((lower is not None and search[0] < lower) or
                        (upper is not None and search[1] > upper)):
                    raise Diagnostic("E026", keyword.span, related=names[0][1])
            if kind == "whole":
                if ((lower is not None and lower < 0) or (upper is not None and upper < 0)
                        or (search is not None and search[0] < 0)):
                    raise Diagnostic("E026", head.span, "whole_negative_use_integer")
                if lower is None:
                    lower = 0.0
                for pair in ((lower, upper), search):
                    if pair is None:
                        continue
                    lo, hi = pair
                    if (any(abs(x) > 2**53-1 for x in pair if x is not None) or
                            (lo is not None and hi is not None and math.ceil(lo) > math.floor(hi))):
                        raise Diagnostic("E026", head.span)
            elif kind == "integer":
                for pair in ((lower, upper), search):
                    if pair is None:
                        continue
                    lo, hi = pair
                    if (any(abs(x) > 2**53-1 for x in pair if x is not None) or
                            (lo is not None and hi is not None and math.ceil(lo) > math.floor(hi))):
                        raise Diagnostic("E026", head.span)
        if self.word("start"):
            position = self.token.span
            start = self.signed(integral=kind in INTEGER_KINDS)
            if (lower is not None and upper is not None and lower == upper
                    and start != lower):
                raise Diagnostic("E026", names[0][1], "fixed_start_mismatch")
            if ((lower is not None and start < lower) or (upper is not None and start > upper)
                    or (choices and start not in choices)):
                last = self.tokens[self.pos-1].span
                span = Span(position.line, position.column, last.end_line, last.end_column)
                raise Diagnostic("E026", span, related=names[0][1])
        if self.word("decimals"):
            clause = self.tokens[self.pos-1]
            if kind not in ("real", "whole", "integer"):
                raise Diagnostic("E026", clause.span, "decimals_kind")
            value = self.signed(integral=True)
            if value < 0 or value > 2**31-1:
                raise Diagnostic("E026", clause.span, "decimals")
            decimals = int(value)
        if (kind in INTEGER_KINDS and start is not None and not float(start).is_integer()):
            raise Diagnostic("E026", names[0][1])
        if (lower is not None and upper is not None and lower == upper
                and decimals is not None and not _on_grid(lower, decimals)):
            raise Diagnostic("E026", head.span, "fixed_grid_mismatch")
        if scope == "group":
            if not self.word("by"):
                raise Diagnostic("E011", self.token.span)
            group = self.column()
        for name, span in names:
            self.block.parameters.append(Parameter(name, kind, lower, upper, start, choices,
                                                   search, False, scope, group, span,
                                                   decimals=decimals))

    def definition(self, fixed: bool) -> None:
        token = self.need("id")
        if fixed and self._metadata_name(token) is not None:
            raise Diagnostic("E020", token.span, token.text)
        base = self.names.record(token)
        self.block.reserve(base, token.span)
        self.binding_word()
        if not fixed:
            self.block.derived_names.add(base)
            self.block.definitions[base] = self.expression()
        elif self.token.kind == "string" and self.block.prediction is not None:
            # Text is Python context data, never a scalar formula operand.
            self.block.prediction.strings[base] = self.take().text
        elif self.token.kind == "[":
            values, axes = self.fixed_values()
            self.block.arrays[base] = axes
            for coordinates, value in zip(product(*axes), values, strict=True):
                name = indexed(base, coordinates)
                self.block.reserve(name, token.span)
                self.block.definitions[name] = Expr("number", value, span=token.span)
        else:
            self.block.definitions[base] = Expr("number", self.signed(), span=token.span)

    def fixed_values(self) -> tuple[tuple[float, ...], tuple[range, ...]]:
        if self.names.phase != "P7" or self.tokens[self.pos+1].kind != "[":
            values = self.values()
            return values, (range(1, len(values)+1),)
        self.take()
        values = []
        width = None
        while True:
            row = self.values()
            if width is not None and len(row) != width:
                raise Diagnostic("E028", self.token.span)
            if len(row) + len(values) > MAX_VALUES:
                raise Diagnostic("E013", self.token.span)
            width = len(row)
            values.extend(row)
            if not self.eat(","):
                break
        self.need("]")
        return tuple(values), (range(1, len(values)//width+1), range(1, width+1))

    def permutation(self) -> None:
        token = self.need("id")
        base = self.names.record(token)
        self.block.reserve(base, token.span)
        if not self.word("of"):
            raise Diagnostic("E011", self.token.span)
        values = self.values()
        if len(values) != len(set(values)) or any(abs(x) >= 2**53 for x in values):
            raise Diagnostic("E026", token.span)
        if len(values) ** 2 > 65_536 or len(values) + len(self.block.parameters) > MAX_PARAMETERS:
            raise Diagnostic("E013", token.span)
        axis = range(1, len(values)+1)
        self.block.arrays[base] = (axis,)
        lower, upper = min(values), max(values)
        for coordinate in axis:
            name = indexed(base, (coordinate,))
            self.block.reserve(name, token.span)
            self.block.parameters.append(Parameter(name, "choice", lower, upper, choices=values, span=token.span))
        ref = Expr("name", base, span=token.span)
        self.predicate(Expr("distinct", args=(ref,), span=token.span))

    def predicate(self, expression: Expr) -> None:
        test = Expr("_predicate", args=(expression,), span=expression.span)
        self.block.constraints.append(Relation(test, "=", Expr("number", 1.0, span=expression.span)))

    def table_from_columns(self, table):
        """Resolve only literal vectors already declared in this block."""
        block = self.block
        self.take()
        self.need("(")
        columns, size = [], None
        for i in range(len(table.columns)):
            if i:
                self.need(",", "E030")
            token = self.need("id", "E030")
            name = self.names.record(token)
            axes = block.arrays.get(name)
            if axes is None or len(axes) != 1:
                raise Diagnostic("E028", token.span, name)
            values = [block.definitions.get(indexed(name, (j,))) for j in axes[0]]
            if not values or any(v is None or v.op != "number" for v in values):
                raise Diagnostic("E028", token.span, name)
            if size is not None and size != len(values):
                raise Diagnostic("E030", token.span, name)
            size = len(values)
            if size*len(table.columns) > 250_000:
                raise Diagnostic("E053", token.span, "cells")
            columns.append((values, token.span))
        self.need(")", "E030")
        spans = tuple(loc for _, loc in columns)
        for i in range(size):
            table.rows.append(tuple(values[i].value for values, _ in columns))
            table.cell_spans.append(spans)
        table.from_columns = True
        log.debug("table from vectors rows=%d columns=%d", size, len(columns))

    def table(self, head: Token) -> None:
        block = self.block
        if block.columns and not block.allow_plan:
            raise Diagnostic("E025", head.span)
        if len(block.tables) >= 128:
            raise Diagnostic("E053", head.span, "tables")
        if self.token.keyword in ("from", "来自"):
            raise Diagnostic("E013", self.token.span)
        table = TableDraft(head.span, len(block.fits))
        if block.allow_plan and self.token.kind == "string":
            name = self.take()
            if not name.text.strip():
                raise Diagnostic("E052", name.span, "table_name")
            if any(t.name == name.text for t in block.tables):
                raise Diagnostic("E020", name.span, name.text)
            table.name = name.text
        block.tables.append(table)
        has_header = self.token.kind == "("
        if has_header:
            self.take()
            while True:
                if len(table.columns) >= MAX_COLUMNS:
                    raise Diagnostic("E013", self.token.span)
                table.columns.append(self.column(header=True))
                if not self.eat(","):
                    break
            self.need(")", "E033")
        seen_source = seen_rows = seen_with = False
        while True:
            token = self.token
            if block.allow_plan and token.keyword in ("source", "来源"):
                if seen_source:
                    raise Diagnostic("E052", token.span, "table_source")
                seen_source = True
                self.take()
                origin = self.need("string", "E033")
                if not origin.text.strip():
                    raise Diagnostic("E052", origin.span, "table_name")
                table.source = origin.text
                continue
            if block.allow_plan and token.keyword in ("rows", "行号"):
                if seen_rows:
                    raise Diagnostic("E052", token.span, "table_rows")
                seen_rows = True
                self.take()
                self.need("[")
                positions = []
                seen = set()
                while True:
                    position_token = self.need("number", "E030")
                    if (not position_token.text.isdecimal()
                            or not 1 <= int(position_token.text) <= 2**53-1):
                        raise Diagnostic("E030", position_token.span, "table_rows")
                    position = int(position_token.text)
                    if position in seen or len(positions) >= MAX_ROWS:
                        raise Diagnostic("E030", position_token.span, "table_rows")
                    seen.add(position)
                    positions.append(position)
                    if not self.eat(","):
                        break
                self.need("]", "E030")
                table.row_numbers = tuple(positions)
                continue
            if block.allow_plan and token.keyword in ("fitrows", "fitwhere"):
                from ._selection import read_rule
                read_rule(self, table)
                continue
            if (block.prediction is not None or block.allow_plan) and is_context_word(token, "with"):
                if seen_with:
                    raise Diagnostic("E052", token.span, "table_conditions")
                seen_with = True
                self.take()
                self.table_conditions(table)
                continue
            break
        if block.allow_plan and self.token.keyword in ("from", "来自"):
            if not has_header:
                raise Diagnostic("E033", self.token.span, "table_header")
            self.table_from_columns(table)
        else:
            if has_header:
                self.table_rows(table)
            else:
                self.table_rows_implicit(table)
        if len(block.rows)+len(table.rows) > MAX_ROWS:
            raise Diagnostic("E013", head.span)
        if table.row_numbers and len(table.row_numbers) != len(table.rows):
            raise Diagnostic("E030", head.span, "table_rows")
        block.rows.extend(table.rows)
        block.cell_spans.extend(table.cell_spans)

    def table_conditions(self, table) -> None:
        self.need("(")
        if self.token.kind == ")":
            raise Diagnostic("E011", self.token.span, "with")
        seen = {}
        while True:
            name_token = self.need("id")
            name = normalize("NFC", name_token.text)
            if name in seen:
                raise Diagnostic("E020", name_token.span, name, related=seen[name])
            seen[name] = name_token.span
            if not (self.eat("=") or self.word("as")):
                raise Diagnostic("E011", self.token.span, "condition_value")
            value_token = self.token
            if value_token.kind == "[":
                array = self.tokens[self.pos+1].kind == "["
                if array:
                    self.take()
                values = self.values()
                if array:
                    self.need("]")
                last = self.tokens[self.pos-1].span
                condition = ConditionDraft(
                    name, "array" if array else "values", values,
                    Span(name_token.span.line, name_token.span.column, last.end_line, last.end_column),
                )
            elif value_token.kind in ("+", "-", "number"):
                value = self.signed()
                last = self.tokens[self.pos-1].span
                condition = ConditionDraft(
                    name, "number", value,
                    Span(name_token.span.line, name_token.span.column, last.end_line, last.end_column),
                )
            elif value_token.kind in ("id", "string"):
                reference = self.take()
                is_text = reference.kind == "string"
                condition = ConditionDraft(
                    name, "string" if is_text else "name",
                    reference.text if is_text else normalize("NFC", reference.text),
                    Span(name_token.span.line, name_token.span.column,
                         reference.span.end_line, reference.span.end_column),
                )
            else:
                raise Diagnostic("E011", value_token.span, "condition_value")
            table.conditions.append(condition)
            if not self.eat(","):
                break
            if self.token.kind == ")":
                raise Diagnostic("E011", self.token.span, "condition_value")
        self.need(")")

    def table_rows_implicit(self, table) -> None:
        self.need("[")
        delimiter = None
        width = None
        while not self.eat("]"):
            if len(self.block.rows)+len(table.rows) >= MAX_ROWS:
                raise Diagnostic("E013", self.token.span)
            line = self.token.span.line
            row_start = self.pos
            while self.token.kind not in ("end", "]") and self.token.span.line == line:
                self.take()
            if row_start == self.pos:
                raise Diagnostic("E011", self.token.span)
            fields = self.tokens[row_start:self.pos]
            if width is None:
                chosen = None
                for candidate in (2, 3):
                    try:
                        values, spans, next_delimiter = _row(fields, None, candidate, delimiter)
                    except Diagnostic:
                        continue
                    chosen = (candidate, values, spans, next_delimiter)
                    break
                if chosen is None:
                    raise Diagnostic("E033", fields[0].span, "implicit_header_width")
                width, values, spans, delimiter = chosen
                names = ("x", "y") if width == 2 else ("x", "y", "z")
                for name, span in zip(names, spans, strict=True):
                    table.columns.append(name)
                    table.column_spans.append(span)
                    if name not in self.block.columns:
                        self.block.reserve(name, span)
                        self.block.columns.append(name)
            else:
                values, spans, delimiter = _row(fields, None, width, delimiter)
            table.rows.append(values)
            table.cell_spans.append(spans)
        if not table.rows:
            raise Diagnostic("E031", table.span)

    def table_rows(self, table):
        self.need("[")
        delimiter = None
        while not self.eat("]"):
            if len(self.block.rows)+len(table.rows) >= MAX_ROWS:
                raise Diagnostic("E013", self.token.span)
            line = self.token.span.line
            row_start = self.pos
            while self.token.kind not in ("end", "]") and self.token.span.line == line:
                self.take()
            if row_start == self.pos:
                raise Diagnostic("E011", self.token.span)
            fields = self.tokens[row_start:self.pos]
            values, spans, delimiter = _row(fields, None, len(table.columns), delimiter)
            table.rows.append(values)
            table.cell_spans.append(spans)
        if not table.rows:
            raise Diagnostic("E031", table.span)

    def fit_column(self) -> tuple[str, Span]:
        if self.token.kind not in ("id", "quoted"):
            raise Diagnostic("E011", self.token.span, "response")
        token = self.take()
        return self.names.record(token), token.span

    def prediction_table_ref(self, *, allow_bare: bool = False) -> TableRefDraft:
        first = self.need("id")
        if not is_context_word(first, "table"):
            raise Diagnostic("E011", first.span, "table_reference")
        if self.token.kind != "[":
            if allow_bare:
                return TableRefDraft("tables", span=first.span)
            raise Diagnostic("E011", self.token.span, "table_reference")
        self.take()
        table_id = None
        table_name = None
        if self.token.kind == "number":
            token = self.take()
            if not token.text.isdecimal() or int(token.text) > 2**31 - 1:
                raise Diagnostic("E028", token.span, "table_id")
            table_id = int(token.text)
            if table_id < 1:
                raise Diagnostic("E028", token.span, "table_id")
        elif self.token.kind in ("string", "quoted"):
            token = self.take()
            table_name = normalize("NFC", token.text)
            if not table_name:
                raise Diagnostic("E033", token.span, "table_name")
        else:
            raise Diagnostic("E028", self.token.span, "table_id")
        closing = self.need("]", "E028")
        ref = TableRefDraft(
            "table", table_id=table_id, table_name=table_name,
            span=Span(first.span.line, first.span.column,
                      closing.span.end_line, closing.span.end_column),
        )
        if self.token.kind == "[":
            self.take()
            if self.token.kind in ("string", "quoted") and self.tokens[self.pos+1].kind == "]":
                column_token = self.take()
                column = normalize("NFC", column_token.text)
                if not column:
                    raise Diagnostic("E033", column_token.span, "column")
                closing = self.need("]", "E028")
                ref.kind = "slice"
                ref.start = 1
                ref.stop = None
                ref.column = column
            else:
                range_start = self.token.span
                start = self.integer()
                if start < 1:
                    raise Diagnostic("E028", range_start, "table_slice")
                if not (self.eat(":") or self.eat("..")):
                    raise Diagnostic("E028", self.token.span, "table_slice")
                stop = self.integer()
                if stop < start:
                    raise Diagnostic("E028", range_start, "table_slice")
                column = ""
                if self.eat(","):
                    column_token = self.token
                    if column_token.kind == "id":
                        self.take()
                        column = self.names.record(column_token)
                    elif column_token.kind == "quoted":
                        self.take()
                        column = self.names.record(column_token)
                    elif column_token.kind == "string":
                        self.take()
                        column = normalize("NFC", column_token.text)
                        if not column:
                            raise Diagnostic("E033", column_token.span, "column")
                    else:
                        raise Diagnostic("E028", column_token.span, "column")
                closing = self.need("]", "E028")
                ref.kind = "slice"
                ref.start = start
                ref.stop = stop
                ref.column = column
            ref.span = Span(first.span.line, first.span.column,
                            closing.span.end_line, closing.span.end_column)
        return ref

    def prediction_args(self) -> tuple[ArgDraft, ...]:
        self.need("(")
        if self.eat(")"):
            return ()
        result = []
        while True:
            if len(result) >= 256:
                raise Diagnostic("E053", self.token.span, "prediction_args")
            first = self.token
            if first.kind in ("+", "-", "number"):
                value = self.signed()
                last = self.tokens[self.pos-1].span
                result.append(ArgDraft(
                    "number", Span(first.span.line, first.span.column, last.end_line, last.end_column),
                    value=value,
                ))
            elif is_context_word(first, "table"):
                ref = self.prediction_table_ref(allow_bare=True)
                result.append(ArgDraft(
                    "tables" if ref.kind == "tables" else "table_ref", ref.span, ref=ref,
                ))
            elif first.kind == "id" and first.keyword in ("pi", "π"):
                token = self.take()
                result.append(ArgDraft("number", token.span, value=math.pi))
            elif first.kind in ("id", "quoted"):
                token = self.take()
                name = self.names.record(token)
                result.append(ArgDraft("name", token.span, name=name))
            elif first.kind == "[":
                values = self.values()
                last = self.tokens[self.pos-1].span
                result.append(ArgDraft(
                    "vector", Span(first.span.line, first.span.column, last.end_line, last.end_column),
                    value=values,
                ))
            else:
                raise Diagnostic("E011", first.span, "prediction_argument")
            if not self.eat(","):
                break
            if self.token.kind == ")":
                raise Diagnostic("E011", self.token.span, "prediction_argument")
        self.need(")")
        return tuple(result)

    def prediction_fit(self, head: Token, outputs: list[tuple[str, str | None, Span, Span | None]]) -> None:
        block = self.block
        state = block.prediction
        name_token = self.take()
        entry = state.entry_name(name_token)
        args = self.prediction_args()
        on_ref = None
        axis = ""
        axis_span = Span()
        method = ""
        post_weight = None
        post_weight_span = None
        while self.token.kind != "end":
            token = self.token
            if is_context_word(token, "align"):
                if axis:
                    raise Diagnostic("E025", token.span, "prediction_align")
                self.take()
                axis_token = self.token
                if axis_token.kind not in ("id", "quoted"):
                    raise Diagnostic("E011", axis_token.span, "align_axis")
                self.take()
                axis = self.names.record(axis_token)
                axis_span = axis_token.span
                if self.token.kind == "id" and not is_context_word(
                        self.token, "on", "weight", "align"):
                    name = self.take()
                    selected = align_method(name.text)
                    if selected is None:
                        raise Diagnostic("E052", name.span, "align_method")
                    method = selected
                else:
                    method = "linear"
                continue
            if is_context_word(token, "on"):
                if on_ref is not None:
                    raise Diagnostic("E025", token.span, "prediction_on")
                self.take()
                on_ref = self.prediction_table_ref()
                continue
            if is_context_word(token, "weight"):
                if post_weight is not None:
                    raise Diagnostic("E020", token.span, post_weight)
                self.take()
                post_weight, post_weight_span = self.fit_column()
                continue
            break
        self.finish()
        if len(outputs) > 1 and post_weight is not None:
            raise Diagnostic("E052", post_weight_span, "weight_per_output")
        final_outputs = []
        for name, weight, span, weight_span in outputs:
            if post_weight is not None:
                if weight is not None:
                    raise Diagnostic("E020", weight_span, post_weight)
                weight = post_weight
            final_outputs.append(Fit(name, Expr("prediction", entry, span=name_token.span), weight))
        start = block.tables[-1].fit_mark if block.tables and block.allow_plan else 0
        if len(block.fits) + len(final_outputs) > MAX_COLUMNS:
            raise Diagnostic("E013", head.span)
        for fit in final_outputs:
            prior = next((item for item in block.fits[start:] if item.column == fit.column), None)
            if prior is not None:
                raise Diagnostic("E020", fit.expr.span, fit.column, related=prior.expr.span)
        block.fits.extend(final_outputs)
        last = self.tokens[self.pos-1].span
        state.add_call(CallDraft(
            name=entry,
            args=args,
            outputs=tuple(name for name, *_ in outputs),
            expr_span=name_token.span,
            span=Span(name_token.span.line, name_token.span.column, last.end_line, last.end_column),
            on_ref=on_ref,
            axis=axis,
            axis_span=axis_span,
            method=method,
        ))

    def fit(self, head: Token) -> None:
        block = self.block
        block.select(head)
        if len(block.fits) >= MAX_COLUMNS:
            raise Diagnostic("E013", head.span)
        outputs = []
        while True:
            if len(outputs) >= MAX_COLUMNS:
                raise Diagnostic("E013", self.token.span)
            name, span = self.fit_column()
            weight = None
            weight_span = None
            if is_context_word(self.token, "weight"):
                self.p4()
                self.take()
                weight, weight_span = self.fit_column()
            if any(item[0] == name for item in outputs):
                prior = next(item[2] for item in outputs if item[0] == name)
                raise Diagnostic("E020", span, name, related=prior)
            outputs.append((name, weight, span, weight_span))
            if not self.eat(","):
                break
            if self.token.kind == "=":
                raise Diagnostic("E011", self.token.span, "response")
        self.need("=")
        prediction = (
            block.prediction is not None
            and block.prediction.is_entry_token(self.token)
            and self.tokens[self.pos+1].kind == "("
        )
        if prediction:
            return self.prediction_fit(head, outputs)
        if len(outputs) != 1:
            raise Diagnostic("E011", outputs[1][2], "prediction_outputs")
        name, pre_weight, span, weight_span = outputs[0]
        if pre_weight is not None:
            raise Diagnostic("E011", weight_span, "fit_weight")
        start = block.tables[-1].fit_mark if block.tables and block.allow_plan else 0
        prior = next((item for item in block.fits[start:] if item.column == name), None)
        if prior is not None:
            raise Diagnostic("E020", span, name, related=prior.expr.span)
        block.needed_columns.setdefault(name, span)
        expr = self.expression(weight_suffix=True)
        weight = None
        if is_context_word(self.token, "weight"):
            self.p4()
            self.take()
            weight = self.column()
        block.fits.append(Fit(name, expr, weight))

    def data_option(self, head):
        block = self.block
        word = head.keyword
        if word in _PLOT:
            prior = block.plot_spec
            if prior and (prior.kind != "slot" or _PLOT[word] != "slot"):
                raise Diagnostic("E025", head.span, "plot_columns", related=block.plot_span)
            self.need("(")
            indexes = []
            while True:
                pos = self.token.span
                value = self.integer()
                if not 1 <= value <= MAX_COLUMNS or value in indexes:
                    raise Diagnostic("E028", pos, "plot_columns")
                indexes.append(value)
                if not self.eat(","):
                    break
            self.need(")")
            if len(indexes) < 2:
                raise Diagnostic("E028", head.span, "plot_columns")
            if prior:
                if indexes[0] != prior.columns[0] or set(prior.columns).intersection(indexes[1:]):
                    raise Diagnostic("E028", head.span, "plot_columns", related=block.plot_span)
                indexes = [*prior.columns, *indexes[1:]]
            block.plot_span = head.span
            block.plot_spec = PlotSpec(_PLOT[word], tuple(indexes))
        else:
            if block.loss is not None:
                raise Diagnostic("E052", head.span, "loss", related=block.loss_span)
            self.eat("=")
            kind = self.need("id", "E052")
            if is_context_word(kind, "python"):
                if block.prediction is None:
                    raise Diagnostic("E052", kind.span, "prediction_required")
                entry = self.need("id")
                block.prediction.loss_entry = normalize("NFC", entry.text)
                block.prediction.loss_span = entry.span
                block.loss = "python"
            elif kind.keyword in _LOSSES:
                block.loss = _LOSSES[kind.keyword]
            else:
                raise Diagnostic("E052", kind.span, "loss")
            block.loss_span = head.span
        self.finish()

    def strategy(self, head, word):
        policy = self.block.strategy

        def integer(minimum, maximum):
            token = self.need("number", "E052")
            if not token.text.isdecimal() or not minimum <= int(token.text) <= maximum:
                raise Diagnostic("E052", token.span)
            return int(token.text)

        if word == "tune":
            field = self.need("id", "E052")
            key = _PLAN.get(field.keyword, field.keyword)
            if (key not in ("seed", "max_fe", "max_rhs", "max_analysis", "patience", "min_delta", "eq_atol", "eq_rtol", "target", "rounding", "fast_fit", "fast_refine", "polish")
                    or getattr(policy, key) is not None):
                raise Diagnostic("E052", field.span)
            self.need("=")
            if key in ("target", "min_delta", "eq_atol", "eq_rtol"):
                value = self.signed(code="E052")
                if key != "target" and (value < 0 or (key == "eq_rtol" and value >= 1)):
                    raise Diagnostic("E052", field.span, key)
            elif key == "seed":
                value = integer(0, 2**32-1)
            elif key == "polish":
                if self.token.kind == "number":
                    value = bool(integer(0, 1))
                else:
                    token = self.need("id", "E052")
                    value = _SWITCH.get(token.text.casefold())
                    if value is None:
                        raise Diagnostic("E052", token.span, key)
            elif key == "fast_fit":
                value = integer(2, 100_000)
            elif key == "fast_refine":
                token = self.need("id", "E052")
                value = _REFINEMENTS.get(token.keyword)
                if value is None:
                    raise Diagnostic("E052", token.span, key)
            elif key == "rounding":
                token = self.need("id", "E052")
                spelling = token.keyword if token.text.isascii() else token.text
                value = ROUNDING_ALIASES.get(spelling)
                if value is None:
                    raise Diagnostic("E052", token.span, "rounding")
            else:
                value = integer(1, {"max_fe": MAX_EXACT_INTEGER, "max_rhs": 1_000_000}.get(key, 100_000))
            policy = replace(policy, **{key: value})
        elif policy.method or policy.stages:
            raise Diagnostic("E025", head.span)
        elif word == "using":
            policy = replace(policy, method=method_id(self.need("id").keyword))
        else:
            stages = []
            while True:
                if len(stages) >= 8:
                    raise Diagnostic("E053", self.token.span)
                method = method_id(self.need("id").keyword)
                self.need("(")
                limit = integer(1, MAX_EXACT_INTEGER)
                seed = integer(0, 2**32-1) if self.eat(",") else None
                self.need(")")
                stages.append((method, limit, seed))
                if not self.eat(","):
                    break
            if len(stages) < 2:
                raise Diagnostic("E011", head.span)
            policy = replace(policy, stages=tuple(stages))
        self.finish()
        self.block.strategy = policy

    def read(self, first: bool) -> None:
        head = self.take()
        word = head.keyword
        if word == "paramnames":
            return self.param_names_statement(head)
        if phrase_keyword(head, self.token) == "parameter_require":
            self.take()
            self.block.parameter_constraints.append(self._constraint(self.expression()))
            return self.finish()
        if any(head.keyword == first or head.text == first for first, _ in PHRASE_KEYWORDS):
            raise Diagnostic("E010", head.span, head.text)
        if is_context_word(head, "loss", "error") and not self.block.allow_plan:
            kind = self.tokens[self.pos + (self.token.kind == "=")]
            if is_context_word(kind, "python"):
                raise Diagnostic("E052", kind.span, "prediction_required")
        if self.block.allow_plan:
            if word in DATA_HEADS:
                return self.data_option(head)
            if word in ("readout", "读出"):
                label = self.need("id")
                key = self.names.record(label)
                if key in self.block.readouts:
                    raise Diagnostic("E020", label.span, key)
                if len(self.block.readouts) >= 128:
                    raise Diagnostic("E053", label.span, "readout")
                self.binding_word()
                self.block.readouts[key] = self.expression()
                return self.finish()
            mode = {"扫描": "sweep", "缺测": "missing", "待补": "input", "说明": "note"}.get(word, word)
            if mode in ("input", "note"):
                # An incomplete model or a documentation page must never dispatch a solver.
                raise Diagnostic("E052" if mode == "input" else "E050", head.span,
                                 "needs_input" if mode == "input" else "reference_note")
            if mode == "missing":
                value = self.need("id").keyword
                if self.block.missing_policy or value not in ("mask_response", "drop_row", "error"):
                    raise Diagnostic("E052", head.span, "missing")
                self.block.missing_policy = value
                return self.finish()
            if mode == "sweep":
                name = self.need("id")
                key = self.names.record(name)
                self.block.reserve(key, name.span)
                if not self.word("in"):
                    raise Diagnostic("E011", self.token.span)
                values = self.values()
                if len(self.block.sweeps) >= 8 or math.prod(map(len,self.block.sweeps.values()))*len(values)>10000:
                    raise Diagnostic("E053", name.span, "sweep")
                self.block.sweeps[key] = values
                self.block.definitions[key] = Expr("number", values[0], span=name.span)
                return self.finish()
        if self.block.allow_plan and _PLAN.get(word, word) in {"using", "tune", "chain"}:
            return self.strategy(head, _PLAN.get(word, word))
        if word not in HEADS and not (self.names.phase == "P7" and word in SCIENCE_HEADS):
            raise Diagnostic("E013" if word in RESERVED else "E010", head.span, head.text)
        if self.names.phase == "P3" and word not in P3:
            raise Diagnostic("E013", head.span, head.text)
        block = self.block
        if word == "model":
            if not first:
                raise Diagnostic("E025", head.span)
            block.title = self.need("string").text
        elif word == "table":
            self.table(head)
        elif word == "permutation":
            self.permutation()
        elif word in KINDS or word in ("row", "group"):
            self.parameter(head)
        elif word in ("given", "let"):
            if word == "let" and self.token.kind == "id" and self._metadata_name(self.token) is not None:
                return self.param_alias_statement(head)
            self.definition(word == "given")
        elif word == "fit":
            self.fit(head)
        elif word in ("minimize", "maximize", "show"):
            block.select(head)
            block.objective = self.expression()
        elif word in ("solve", "require"):
            if word == "solve":
                block.select(head)
            left = self.expression()
            if word == "require" and left.op in REQUIRE_PREDICATES and self.token.kind == "end":
                self.predicate(left)
                return
            if word == "solve":
                if self.token.kind != "=":
                    raise Diagnostic("E011", self.token.span)
                block.equations.append(Relation(left, self.take().kind, self.expression()))
            else:
                block.constraints.append(self._constraint(left))
        self.finish()


def _row(tokens: list[Token], comma: bool | None, width: int, current: str | None = None):
    """Parse one table row while retaining the historical (tokens, comma, width) call shape."""
    row, spans = [], []
    delimiter = current
    comma_mode = comma if comma is not None else any(t.kind == "," for t in tokens)
    if comma_mode:
        i = 0
        while i < len(tokens):
            t = tokens[i]
            if len(row) >= width:
                raise Diagnostic("E030", t.span)
            if t.kind == ",":
                delimiter = consistent(delimiter, COMMA, t.span)
                row.append(None)
                spans.append(Span(t.span.line, t.span.column, t.span.line, t.span.column))
            else:
                sign = 1
                if t.kind in ("+", "-"):
                    sign = -1 if t.kind == "-" else 1
                    i += 1
                if i == len(tokens) or tokens[i].kind != "number":
                    raise Diagnostic("E034", t.span)
                row.append(sign * number(tokens[i]))
                spans.append(Span(t.span.line, t.span.column, t.span.line, tokens[i].span.end_column))
                i += 1
            if i < len(tokens):
                if tokens[i].kind != ",":
                    raise Diagnostic("E030", tokens[i].span)
                delimiter = consistent(delimiter, COMMA, tokens[i].span)
                i += 1
                if i == len(tokens):
                    end = tokens[i-1].span
                    row.append(None)
                    spans.append(Span(end.line, end.end_column, end.line, end.end_column))
        if len(row) != width:
            raise Diagnostic("E030", tokens[0].span)
        return tuple(row), tuple(spans), delimiter
    i = 0
    while i < len(tokens):
        if len(row) >= width:
            raise Diagnostic("E030", tokens[i].span)
        t = tokens[i]
        if t.kind == ",":
            raise Diagnostic("E030", t.span)
        if row:
            detected = require_gap(tokens[i-1], t)
            delimiter = consistent(delimiter, detected, t.span)
        sign = 1
        if t.kind in ("+", "-"):
            sign = -1 if t.kind == "-" else 1
            i += 1
        if i == len(tokens) or tokens[i].kind != "number":
            raise Diagnostic("E034", t.span)
        row.append(sign * number(tokens[i]))
        spans.append(Span(t.span.line, t.span.column, t.span.line, tokens[i].span.end_column))
        i += 1
    if len(row) != width:
        raise Diagnostic("E030", tokens[0].span)
    return tuple(row), tuple(spans), delimiter


def _on_grid(value: float, decimals: int) -> bool:
    try:
        number = Decimal(str(value))
    except Exception:
        return False
    if not number.is_finite():
        return False
    if number.is_zero():
        return True
    digits = "".join(map(str, number.as_tuple().digits))
    trailing = len(digits) - len(digits.rstrip("0"))
    effective_exponent = number.as_tuple().exponent + trailing
    return effective_exponent + decimals >= 0


def _alias_values(block: Block, expression: Expr) -> tuple[float, ...]:
    if expression.op == "name":
        source = expression.value
        axes = block.arrays.get(source)
        if axes is not None:
            if len(axes) != 1:
                raise Diagnostic("E028", expression.span, source)
            values = []
            for coordinate in axes[0]:
                node = block.definitions.get(indexed(source, (coordinate,)))
                if node is None or node.op != "number":
                    raise Diagnostic("E028", expression.span, source)
                values.append(node.value)
            return tuple(values)
        node = block.definitions.get(source)
        if node is not None and node.op == "array" and node.args and all(
                item.op == "number" for item in node.args):
            return tuple(item.value for item in node.args)
    raise Diagnostic("E028", expression.span, "param_alias")


def finalize_parameters(block: Block) -> None:
    """Materialize batch metadata after all statements have been read."""
    if not block.param_data and not block.param_aliases:
        return
    for key, expression in block.param_aliases.items():
        block.param_data[key] = _alias_values(block, expression)
    first_span = next(iter(block.param_spans.values()), Span())
    names = block.param_data.get("names")
    if not isinstance(names, tuple) or not names:
        raise Diagnostic("E026", first_span, "param_names_required")
    for key in ("upper", "lower", "start"):
        if key not in block.param_data:
            raise Diagnostic("E026", first_span, "param_metadata_incomplete")
    count = len(names)
    if count > MAX_PARAMETERS or len(block.parameters) + count > MAX_PARAMETERS:
        raise Diagnostic("E013", first_span)
    for key in ("upper", "lower", "start", "decimals"):
        if key in block.param_data and len(block.param_data[key]) != count:
            raise Diagnostic("E028", block.param_spans[key], f"param_{key}_length")
    decimals_values = block.param_data.get("decimals")
    if decimals_values is not None:
        for value in decimals_values:
            if not math.isfinite(value) or value < 0 or not float(value).is_integer():
                raise Diagnostic("E026", block.param_spans["decimals"], "decimals")
    seen = set()
    for name, span in names:
        if name in seen:
            raise Diagnostic("E020", span, name)
        seen.add(name)

    origins = {
        "names": ("paramNames",),
        "upper": ("paramUpper",),
        "lower": ("paramLower",),
        "start": ("paramStart", "paramInitial"),
        "decimals": ("paramDecimals",),
    }
    for key, bases in origins.items():
        if key not in block.param_data:
            continue
        span = block.param_spans[key]
        for index, base in enumerate(bases):
            if base in block.declarations:
                raise Diagnostic("E020", span, base, related=block.declarations[base])
            block.reserve(base, span)
            block.arrays[base] = (range(1, count+1),)
            if key == "names":
                continue
            for position, value in enumerate(block.param_data[key], 1):
                element = indexed(base, (position,))
                block.reserve(element, span)
                block.definitions[element] = Expr("number", float(value), span=span)

    for position, (name, span) in enumerate(names):
        if name in block.declarations:
            raise Diagnostic("E020", span, name, related=block.declarations[name])
        block.reserve(name, span)
        lower = float(block.param_data["lower"][position])
        upper = float(block.param_data["upper"][position])
        start = float(block.param_data["start"][position])
        if lower > upper:
            raise Diagnostic("E026", span, "bounds_order")
        if not lower <= start <= upper:
            raise Diagnostic("E026", span, "start_outside_bounds")
        decimals = None if decimals_values is None else int(decimals_values[position])
        if lower == upper:
            if start != lower:
                raise Diagnostic("E026", span, "fixed_start_mismatch")
            if decimals is not None and not _on_grid(lower, decimals):
                raise Diagnostic("E026", span, "fixed_grid_mismatch")
        block.parameters.append(
            Parameter(name, "real", lower, upper, start, (), None, False,
                      "global", None, span, decimals=decimals)
        )


def read_statements(source: str, phase: str, *, disabled_toolboxes=(), prediction=None) -> Block:
    """Parse and finalize declarations. Task validation remains mandatory for a complete model."""
    extensions = phase == "P10"
    allow_plan = phase in ("P8", "P10") or prediction is not None
    if allow_plan:
        phase = "P7"
    block = Block(Names(phase), allow_plan=allow_plan, prediction=prediction)
    for i, tokens in enumerate(statements(source, phase=phase)):
        if extensions and tokens[0].keyword in ("toolbox", "工具箱"):
            from ..toolbox import require_toolbox
            if (block.names.toolbox is not None or i > 1 or (i == 1 and not block.title)):
                raise Diagnostic("E025", tokens[0].span)
            reader = Reader(tokens, block.names)
            reader.take()
            identifier = reader.need("id")
            version = 1
            if reader.eat("("):
                version = reader.integer()
                reader.need(")")
            reader.finish()
            info = require_toolbox(identifier.keyword, version=version, disabled=disabled_toolboxes,
                                   span=identifier.span)
            block.names.toolbox = info.name
            continue
        Statement(tokens, block).read(first=i == 0)
    finalize_parameters(block)
    return block


def read_block(source: str, phase: str, *, disabled_toolboxes=(), prediction=None) -> Block:
    block = read_statements(source, phase, disabled_toolboxes=disabled_toolboxes, prediction=prediction)
    if block.task == "show":
        if block.parameters or block.constraints or block.columns:
            raise Diagnostic("E025", block.task_span)
        block.task = "calculate"
    if not block.task:
        if not block.constraints and not block.parameter_constraints:
            raise Diagnostic("E025")
        block.task = "feasible"
    return block
