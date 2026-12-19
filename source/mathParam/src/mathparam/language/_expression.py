"""Bounded expression syntax. AST construction never evaluates user input."""
from dataclasses import dataclass, field
from decimal import Decimal
import math
from unicodedata import normalize

from ..model import Diagnostic, Expr, Span
from ._lex import (CALCULUS, COMPARISON_OPS, CONSTANTS, FUNCTION_ARITY, FUNCTION_OPS, FUNCTIONS,
                   HEADS, LOOP_ALIASES, LOOP_REDUCTIONS, MAX_DEPTH, P7_FUNCTIONS, SCIENCE_HEADS,
                   UNARY_EXTREMA, Token)
from ._separators import COMMA, consistent, gap_kind

MAX_INDEX = 2**31 - 1
MAX_AXES = 8
MAX_EXPR_NODES = 4096
MAX_TOTAL_NODES = 65_536
_PRECEDENCE = {"+": 10, "-": 10, "*": 20, "/": 20, "@": 20, "^": 40}


@dataclass(slots=True)
class Names:
    """Remember original spellings alongside NFC identity for the whole block."""

    phase: str
    spelling: dict[str, tuple[str, Span]] = field(default_factory=dict)
    quoted: dict[str, Span] = field(default_factory=dict)
    indexed: dict[str, Span] = field(default_factory=dict)
    nodes: int = 0
    toolbox: str | None = None

    def record(self, token: Token) -> str:
        if (token.keyword in HEADS - {"row", "group"} or token.keyword in CONSTANTS
                or token.keyword in {"√", "as", "decimals", "param"}
                or token.text == "参数"
                or (self.phase == "P7" and token.keyword in SCIENCE_HEADS)):
            raise Diagnostic("E020", token.span, token.text)
        name = normalize("NFC", token.text)
        spelling, first = self.spelling.setdefault(name, (token.text, token.span))
        if spelling != token.text:
            raise Diagnostic("E020", token.span, token.text, related=first)
        if token.kind == "quoted":
            self.quoted.setdefault(name, token.span)
        return name


def indexed(base: str, indexes: tuple[int, ...]) -> str:
    return base + "[" + ",".join(map(str, indexes)) + "]"


def each_range(lo: int, hi: int, span: Span) -> range:
    if lo > hi:
        raise Diagnostic("E028", span)
    if hi - lo + 1 > MAX_EXPR_NODES:
        raise Diagnostic("E013", span)
    return range(lo, hi + 1)


def number(token: Token) -> float:
    value = float(token.text)
    # Underflow to zero would change strict bounds and data masks.
    mantissa, _, exponent = token.text.lower().partition("e")
    if (not math.isfinite(value) or len(exponent.lstrip("+-0")) > 5
            or (value == 0.0 and any(ch in "123456789" for ch in mantissa))):
        raise Diagnostic("E003", token.span)
    return value


class Reader:
    """Read a single logical statement with an explicit end token."""

    def __init__(self, tokens: list[Token], names: Names):
        self.tokens = tokens
        self.names = names
        self.pos = 0

    @property
    def token(self) -> Token:
        return self.tokens[self.pos]

    def take(self) -> Token:
        token = self.token
        if token.kind == "end":
            raise Diagnostic("E011", token.span)
        self.pos += 1
        return token

    def eat(self, symbol: str) -> bool:
        if self.token.kind == symbol:
            self.pos += 1
            return True
        return False

    def word(self, keyword: str) -> bool:
        word = self.token.keyword
        if word == keyword or (keyword == "each" and word in LOOP_ALIASES):
            self.pos += 1
            return True
        return False

    def need(self, kind: str, code: str = "E011") -> Token:
        if self.token.kind != kind:
            raise Diagnostic(code, self.token.span, self.token.text)
        return self.take()

    def finish(self) -> None:
        if self.token.kind != "end":
            raise Diagnostic("E011", self.token.span, self.token.text)

    def p4(self) -> None:
        if self.names.phase not in ("P4", "P7"):
            raise Diagnostic("E013", self.token.span, self.token.text)

    def sign(self) -> int:
        if self.eat("-"):
            return -1
        self.eat("+")
        return 1

    def integer(self) -> int:
        sign = self.sign()
        token = self.need("number", "E028")
        if not token.text.isdecimal() or int(token.text) > MAX_INDEX:
            raise Diagnostic("E028", token.span)
        return sign * int(token.text)

    def signed(self, *, integral: bool = False, code: str = "E003") -> float:
        sign = self.sign()
        token = self.need("number", code)
        value = number(token)
        if integral and (abs(value) > 2**53-1 or not value.is_integer() or Decimal(token.text) != int(value)):
            raise Diagnostic("E026", token.span)
        return sign * value

    def _subscript(self) -> Expr:
        token = self.token
        if token.kind == "id":
            return Expr("name", self.names.record(self.take()), span=token.span)
        first = Expr("number", float(self.integer()), span=token.span)
        if not (self.eat("..") or (self.names.phase == "P7" and self.eat(":"))):
            return first
        end = self.token.span
        last = Expr("number", float(self.integer()), span=end)
        return Expr("_slice", args=(first, last), span=token.span)

    def reference(self, token: Token) -> Expr:
        name = self.names.record(token)
        if token.kind == "id" and self.token.kind == "[":
            self.p4()
            self.take()
            if self.names.phase == "P7":
                axes = [self._subscript()]
                while self.eat(","):
                    if len(axes) >= MAX_AXES:
                        raise Diagnostic("E013", self.token.span)
                    axes.append(self._subscript())
                self.need("]", "E028")
                return Expr("_index", name, tuple(axes), token.span)
            subscripts = [self.integer()]
            while self.eat(","):
                if len(subscripts) >= MAX_AXES:
                    raise Diagnostic("E013", self.token.span)
                subscripts.append(self.integer())
            self.need("]", "E028")
            name = indexed(name, tuple(subscripts))
            self.names.indexed.setdefault(name, token.span)
        return Expr("name", name, span=token.span)

    def expression(self, *, weight_suffix: bool = False, each_suffix: bool = False) -> Expr:
        start = self.names.nodes
        result, _ = self._expr(0, 1, start)
        if ((weight_suffix and self.token.keyword == "weight")
                or (each_suffix and self.token.keyword in LOOP_ALIASES)):
            return result
        self._reject_implicit()
        return result

    def _loop_bound(self) -> Expr:
        token = self.token
        if token.kind == "id":
            return Expr("name", self.names.record(self.take()), span=token.span)
        return Expr("number", float(self.integer()), span=token.span)

    def _each(self, *bodies: Expr) -> tuple[Expr, ...]:
        """Read one closed range shared by every operand in the loop."""
        var = self.need("id")
        key = self.names.record(var)
        if not self.word("in"):
            raise Diagnostic("E011", self.token.span)
        lo = self._loop_bound()
        self.need("..", "E028")
        hi = self._loop_bound()
        if lo.op == hi.op == "number":
            each_range(int(lo.value), int(hi.value), var.span)
        return tuple(Expr("_each", key, (body, lo, hi), var.span) for body in bodies)

    def _reject_implicit(self) -> None:
        if self.token.kind in ("number", "id", "quoted", "("):
            raise Diagnostic("E012", self.token.span, self.token.text)

    def _argument(self, depth: int, start: int) -> tuple[Expr, int]:
        """Read an enclosed expression. Only here may a comparison yield a value."""
        left, height = self._expr(0, depth, start)
        if self.names.phase != "P7" or self.token.kind not in COMPARISON_OPS:
            return left, height
        op = self.take()
        self._count(start, op.span)
        right, other = self._expr(0, depth+1, start)
        if self.token.kind in COMPARISON_OPS:
            raise Diagnostic("E011", self.token.span, self.token.text)
        return Expr(COMPARISON_OPS[op.kind], args=(left, right), span=op.span), max(height, other)+1

    def _count(self, start: int, span: Span) -> None:
        self.names.nodes += 1
        limit = MAX_EXPR_NODES * (4 if self.names.phase == "P7" else 1)
        if self.names.nodes - start > limit or self.names.nodes > MAX_TOTAL_NODES:
            raise Diagnostic("E013", span)

    def _array(self, token: Token, depth: int, start: int) -> tuple[Expr, int]:
        items, height = [], 1
        delimiter = None
        while True:
            if self.token.kind in (",", "]"):
                raise Diagnostic("E028", self.token.span)
            if len(items) >= MAX_EXPR_NODES:
                raise Diagnostic("E013", self.token.span)
            item, size = self._expr(0, depth+1, start)
            height = max(height, size+1)
            items.append(item)
            if self.token.kind == "]":
                break
            if self.token.kind == ",":
                delimiter = consistent(delimiter, COMMA, self.token.span)
                self.take()
                continue
            detected = gap_kind(self.tokens[self.pos-1], self.token)
            if detected is None:
                self._reject_implicit()
                break
            delimiter = consistent(delimiter, detected, self.token.span)
        self.need("]")
        return Expr("array", args=tuple(items), span=token.span), height

    def _calculus(self, token: Token, body: Expr, depth: int, start: int) -> Expr:
        self.need(",", "E022")
        var = self.need("id")
        key = self.names.record(var)
        if token.keyword in ("integral", "rootof"):
            if not self.word("in"):
                raise Diagnostic("E011", self.token.span)
            def endpoint():
                point = self.token.span
                value, _ = self._expr(0, depth+1, start)
                if value.op in ("-", "+") and len(value.args) == 1 and value.args[0].op == "number":
                    return Expr("number", (-1 if value.op == "-" else 1)*value.args[0].value, span=point)
                return value

            lower = endpoint()
            self.need("..")
            upper = endpoint()
            self.need(")")
            return Expr(token.keyword, key, (body, lower, upper), token.span)
        self.need(")")
        if not self.word("at"):
            raise Diagnostic("E011", self.token.span)
        actual = self.need("id")
        if self.names.record(actual) != key:
            raise Diagnostic("E021", actual.span, actual.text, related=var.span)
        self.need("=")
        point = self.token.span
        return Expr("derivative", key, (body, Expr("number", self.signed(), span=point)), token.span)

    def _function(self, token: Token, depth: int, start: int) -> tuple[Expr, int]:
        op = "sqrt" if token.text == "√" else token.keyword
        if self.names.phase == "P7":
            op = FUNCTION_OPS.get(op, op)
        if self.names.toolbox is not None and op == "drift_reading":
            from ..toolbox import expand_function
            args, heights = [], []
            for i in range(5):
                if i:
                    self.need(",", "E022")
                if self.token.kind in (",", ")", "end"):
                    raise Diagnostic("E022", token.span, op)
                arg, height = self._argument(depth+1, start)
                args.append(arg)
                heights.append(height)
            self.need(")", "E022")
            for _ in range(3):
                self._count(start, token.span)
            tree = expand_function(op, tuple(args), token.span, toolbox=self.names.toolbox)
            return tree, max(h+d for h,d in zip(heights, (3,2,3,2,2), strict=True))
        if op not in FUNCTIONS and not (self.names.phase == "P7" and op in P7_FUNCTIONS):
            raise Diagnostic("E022", token.span, token.text)
        if self.token.kind in (")", ","):
            raise Diagnostic("E022", token.span, token.text)
        first, height = self._argument(depth+1, start)
        if op in CALCULUS:
            return self._calculus(token, first, depth, start), height+1
        if op in LOOP_REDUCTIONS and self.word("each"):
            args = self._each(first)
            height += 1
        else:
            minimum, maximum = FUNCTION_ARITY.get(op, (1, 1))
            values = [first]
            while self.eat(","):
                if len(values) == maximum or self.token.kind in (")", ",", "end"):
                    raise Diagnostic("E022", token.span, token.text)
                if len(values) >= MAX_EXPR_NODES:
                    raise Diagnostic("E013", self.token.span)
                value, size = self._argument(depth+1, start)
                values.append(value)
                height = max(height, size)
            if len(values) < minimum:
                raise Diagnostic("E022", token.span, token.text)
            args = tuple(values)
        if len(args) == 1:
            op = UNARY_EXTREMA.get(op, op)
        if self.token.kind == ",":
            raise Diagnostic("E022", token.span, token.text)
        self._reject_implicit()
        self.need(")")
        return Expr(op, args=args, span=token.span), height+1

    def _expr(self, minimum: int, depth: int, start: int) -> tuple[Expr, int]:
        if depth > MAX_DEPTH:
            raise Diagnostic("E013", self.token.span)
        token = self.take()
        self._count(start, token.span)
        height = 1
        if token.kind == "number":
            left = Expr("number", number(token), span=token.span)
        elif token.kind == "[" and self.names.phase == "P7":
            left, height = self._array(token, depth, start)
        elif token.kind in ("+", "-"):
            child, height = self._expr(30, depth+1, start)
            left = Expr(token.kind, args=(child,), span=token.span)
            height += 1
        elif token.kind == "(":
            left, height = self._argument(depth+1, start)
            self._reject_implicit()
            self.need(")")
        elif token.kind == "id" and self.eat("("):
            left, height = self._function(token, depth, start)
        elif token.keyword in CONSTANTS:
            left = Expr("number", math.pi, span=token.span)
        elif token.kind in ("id", "quoted"):
            left = self.reference(token)
        else:
            raise Diagnostic("E011", token.span, token.text)

        # Both recursive calls and left-associated trees need independent depth guards.
        while (binding := _PRECEDENCE.get(self.token.kind, -1)) >= minimum:
            op = self.take()
            self._count(start, op.span)
            right, rhs_height = self._expr(binding if op.kind == "^" else binding+1, depth+1, start)
            height = 1 + max(height, rhs_height)
            if height > MAX_DEPTH:
                raise Diagnostic("E013", op.span)
            left = Expr(op.kind, args=(left, right), span=op.span)
        if height > MAX_DEPTH:
            raise Diagnostic("E013", token.span)
        return left, height


def identifiers(expr: Expr):
    stack = [expr]
    while stack:
        node = stack.pop()
        if node.op == "name":
            yield node
        stack.extend(reversed(node.args))
