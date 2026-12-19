"""Code generation from trusted AST operation IDs only. Never run the generated text."""
import keyword
import re
from unicodedata import normalize

from .formula_export_functions import literal_condition, modeling_call
from .language._expression import MAX_TOTAL_NODES
from .language._lex import (ARRAY_REDUCTIONS, LOGICAL_OPS, LOGIC_REDUCTIONS,
                            PAIRED_REDUCTIONS, REDUCTIONS)
from .model import Diagnostic, Expr

_REDUCTIONS = REDUCTIONS | ARRAY_REDUCTIONS | LOGIC_REDUCTIONS
_MODELING = ARRAY_REDUCTIONS | PAIRED_REDUCTIONS | LOGICAL_OPS | LOGIC_REDUCTIONS | {"if"}
_MATLAB_KEYWORDS = frozenset("""
    arguments break case catch classdef continue else elseif end enumeration events for function
    global if methods otherwise parfor persistent properties return spmd switch try while
""".split())
_MAPLE_KEYWORDS = frozenset("""
    and assuming break by catch description do done elif else end error export fi finally for
    from global if implies in intersect local minus mod module next not od option options or
    proc quit read return save stop then to try union use while xor I Pi infinity
""".split())
_WOLFRAM_CONSTANTS = frozenset("Pi E I Infinity True False Null D N C".split())
# Keys absent from a language intentionally have no assumed built-in spelling.
_CALLS = {
    "python": {
        **{op: op for op in "abs sin cos exp log sqrt tan sinh cosh tanh log10 floor ceil trunc sign conj mean transpose dot".split()},
        "asin": "arcsin", "acos": "arccos", "atan": "arctan", "atan2": "arctan2",
        "round": "rint", "mod": "remainder", "repart": "real", "impart": "imag",
        "min": "minimum", "max": "maximum", "total": "sum", "product": "prod", "norm": "linalg.norm",
    },
    "matlab": {
        **{op: op for op in ("abs sin cos exp log sqrt tan asin acos atan sinh cosh tanh log10 erf gamma floor ceil "
                             "sign conj min max atan2 mod transpose").split()},
        "trunc": "fix", "repart": "real", "impart": "imag", "pair": "complex",
    },
    "mathematica": {
        **{op: op.capitalize() for op in ("abs sin cos exp log sqrt tan sinh cosh tanh erf gamma floor round sign "
                                          "min max mod mean norm dot total transpose").split()},
        "asin": "ArcSin", "acos": "ArcCos", "atan": "ArcTan", "ceil": "Ceiling", "trunc": "IntegerPart",
        "repart": "Re", "impart": "Im", "conj": "Conjugate", "expi": "ExpIntegralEi",
        "lambertw": "ProductLog", "gammaincc": "GammaRegularized",
    },
    "maple": {
        **{op: op for op in "abs sin cos exp sqrt tan sinh cosh tanh log10 erf floor ceil trunc min max".split()},
        "log": "ln", "asin": "arcsin", "acos": "arccos", "atan": "arctan", "atan2": "arctan",
        "gamma": "GAMMA", "lambertw": "LambertW", "expi": "Ei", "sign": "signum",
        "repart": "Re", "impart": "Im", "conj": "conjugate", "transpose": "LinearAlgebra:-Transpose",
    },
}
_SPECIAL = {"erf", "gamma", "gammaincc", "expi", "lambertw"}
_PRECEDENCE = {"+": 10, "-": 10, "*": 20, "/": 20, "@": 20, "^": 40}


def _unsupported(node):
    raise Diagnostic("E035", node.span, "formula_target")


def _number(x):
    return str(int(x)) if x == int(x) and abs(x) < 1e16 else repr(x)


class _Code:
    def __init__(self, target, nodes):
        self.target = target
        self.rendered = 0
        self.imports = {}
        self.names = set()
        stack = [n for n in nodes if n]
        while stack:
            node = stack.pop()
            if isinstance(node.value, str):
                self.names.add(node.value)
            stack.extend(node.args)

    def module(self, module):
        if module not in self.imports:
            tentative = "np" if module == "numpy" else module.rpartition(".")[2]
            while tentative in self.names:
                tentative += "_"
            self.imports[module] = tentative
        return self.imports[module]

    def name(self, node):
        value = node.value
        if (not isinstance(value, str) or normalize("NFKC", value) != value or
                value.startswith("__") or not value.isidentifier()):
            _unsupported(node)
        if self.target == "python":
            if keyword.iskeyword(value) or value in {"__debug__", "range", "_"}:
                _unsupported(node)
            return value
        if self.target == "matlab":
            if (not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,62}", value)
                    or value in _MATLAB_KEYWORDS or value == "pi"):
                _unsupported(node)
        if self.target == "maple" and (not value.isascii() or value in _MAPLE_KEYWORDS):
            _unsupported(node)
        if self.target == "mathematica":
            if value in _WOLFRAM_CONSTANTS or not value.isascii() or value.startswith("_"):
                _unsupported(node)
            return value.replace("_", "$")
        return value

    def expression(self, n, enclosing=0):
        # Nested literal conditions can duplicate scalar subtrees. Bound
        # that work before assembling the final string.
        self.rendered += 1
        if self.rendered > MAX_TOTAL_NODES:
            raise Diagnostic("E053", n.span, "formula_output")
        op, args = n.op, n.args
        if op == "name":
            return self.name(n)
        if op == "prime":
            name = "d" * int(args[0].value) + "_" + n.value
            if name in self.names:
                _unsupported(n)
            return self.name(Expr("name", name, span=n.span))
        if op == "condition":
            _unsupported(n)
        if op == "pi":
            if self.target == "python":
                return self.module("numpy") + ".pi"
            return "pi" if self.target == "matlab" else "Pi"
        if op == "number":
            value = _number(n.value)
            if self.target == "mathematica":
                value = re.sub(r"e\+?", "*^", value)
            return f"({value})" if n.value < 0 and enclosing >= 30 else value
        if op == "array":
            return self.array(n)
        if op == "if":
            cells = literal_condition(n)
            if cells is not None:
                return self.array(cells)
        if op == "_index":
            return self.subscript(self.name(n), args)
        if op in _PRECEDENCE:
            if len(args) == 1:
                prec = 30
                result = op + self.expression(args[0], prec + 1)
            else:
                prec = _PRECEDENCE[op]
                symbol = op
                if op == "@":
                    symbol = {"python": "@", "matlab": "*", "mathematica": ".", "maple": "."}[self.target]
                elif self.target == "matlab" and op in ("*", "/", "^"):
                    symbol = "." + op
                elif self.target == "python" and op == "^":
                    symbol = "**"
                a = self.expression(args[0], prec + (op == "^"))
                b = self.expression(args[1], prec + 1)
                if (op == "@" and self.target == "matlab" and args[1].op == "array"
                        and all(v.op != "array" for v in args[1].args)):
                    b = f"transpose({b})"
                result = f"{a} {symbol} {b}"
            return f"({result})" if prec < enclosing else result
        if op in ("integral", "derivative"):
            return self.calculus(n)
        if op in _REDUCTIONS and args[0].op == "_each":
            return self.each(n)
        if op == "pick":
            return self.subscript(self.expression(args[0], 100), args[1:], pick=True)
        return self.call(n, [self.expression(a) for a in args])

    def array(self, node):
        def content(row):
            return ", ".join(self.expression(a) for a in row.args)
        matrix = any(a.op == "array" for a in node.args)
        if matrix:
            if (not all(a.op == "array" for a in node.args)
                    or len({len(a.args) for a in node.args}) != 1
                    or any(v.op == "array" for a in node.args for v in a.args)):
                _unsupported(node)
            rows = [content(row) for row in node.args]
        else:
            rows = [content(node)]
        if self.target == "matlab":
            return "[" + "; ".join(rows) + "]"
        left, right = ("{", "}") if self.target == "mathematica" else ("[", "]")
        elements = [left + row + right for row in rows]
        value = left + ", ".join(elements) + right if matrix else elements[0]
        if self.target == "python":
            return f"{self.module('numpy')}.array({value})"
        if self.target == "maple":
            return ("Matrix" if matrix else "Vector") + f"({value})"
        return value

    def subscript(self, base, axes, *, pick=False):
        # Snippets use arrays with label 1 at the first element, as in pick(v,1).
        parts = []
        for axis in axes:
            if axis.op == "_slice":
                lo, hi = (int(a.value) for a in axis.args)
                if lo < 1 or hi < lo:
                    _unsupported(axis)
                if self.target == "python":
                    parts.append(f"{lo-1}:{hi}")
                else:
                    sep = {"matlab": ":", "mathematica": ";;", "maple": ".."}[self.target]
                    parts.append(f"{lo}{sep}{hi}")
            elif axis.op in ("name", "number"):
                idx = self.expression(axis)
                if axis.op == "number" and (axis.value < 1 or axis.value != int(axis.value)):
                    _unsupported(axis)
                if self.target == "python":
                    idx = str(int(axis.value)-1) if axis.op == "number" else idx + " - 1"
                parts.append(idx)
            else:
                _unsupported(axis)
        if self.target == "matlab" and pick and not base.isidentifier():
            _unsupported(axes[0])
        left, right = {"matlab": ("(", ")"), "mathematica": ("[[", "]]")}.get(self.target, ("[", "]"))
        return base + left + ", ".join(parts) + right

    def calculus(self, node):
        variable = self.name(node)
        body, point, *rest = (self.expression(a) for a in node.args)
        if rest:
            stop = rest[0]
            if self.target == "python":
                return f"{self.module('scipy.integrate')}.quad(lambda {variable}: {body}, {point}, {stop})[0]"
            if self.target == "matlab":
                return f"integral(@({variable}) {body}, {point}, {stop})"
            if self.target == "mathematica":
                return f"Integrate[{body}, {{{variable}, {point}, {stop}}}]"
            return f"int({body}, {variable} = {point}..{stop})"
        if self.target == "python":
            return f"{self.module('scipy.differentiate')}.derivative(lambda {variable}: {body}, {point}).df"
        if self.target == "matlab":
            return f"subs(diff({body}, {variable}), {variable}, {point})"
        if self.target == "mathematica":
            return f"(D[{body}, {variable}] /. {variable} -> {point})"
        return f"eval(diff({body}, {variable}), {variable} = {point})"

    def each(self, node):
        loop = node.args[0]
        var = self.name(loop)
        body, low, high = loop.args
        if any(bound.op not in ("name", "number") or bound.value == loop.value for bound in (low, high)):
            _unsupported(loop)
        lo, hi = self.expression(low), self.expression(high)
        if low.op == "number" and low.value < 1:
            todo = [body]
            while todo:
                value = todo.pop()
                if ((value.op == "_index" and any(a.value == loop.value for a in value.args))
                        or (value.op == "pick" and value.args[1].value == loop.value)):
                    _unsupported(loop)
                todo.extend(value.args)
        expression = self.expression(body)
        if self.target == "python":
            stop = str(int(high.value) + 1) if high.op == "number" else hi + " + 1"
            values = f"[{expression} for {var} in range({lo}, {stop})]"
            return self.call(node, [values])
        if self.target == "matlab":
            return self.call(node, [f"arrayfun(@({var}) {expression}, {lo}:{hi})"])
        if self.target == "mathematica":
            return self.call(node, [f"Table[{expression}, {{{var}, {lo}, {hi}}}]"])
        if node.op in ("total", "product"):
            function = "add" if node.op == "total" else "mul"
            return f"{function}({expression}, {var} = {lo}..{hi})"
        if node.op in _MODELING or node.op == "mean":
            return self.call(node, [f"[seq({expression}, {var} = {lo}..{hi})]"])
        _unsupported(node)

    def call(self, node, args):
        op = node.op
        if op in _MODELING or (self.target == "maple" and op in ("total", "mean")):
            return modeling_call(self, node, args)
        if op in ("min", "max") and self.target in ("mathematica", "maple"):
            if self.target == "mathematica":
                return f"Function[Null, {op.capitalize()}[#1, #2], Listable][{', '.join(args)}]"
            return f"{op}~({', '.join(args)})"
        fn = _CALLS[self.target].get(op)
        if op == "iflt":
            a, b, yes, no = args
            if self.target == "python":
                return f"({yes} if {a} < {b} else {no})"
            if self.target == "mathematica":
                return f"If[{a} < {b}, {yes}, {no}]"
            if self.target == "maple":
                return f"piecewise({a} < {b}, {yes}, {no})"
            _unsupported(node)
        if op == "pair" and self.target != "matlab":
            unit = "1j" if self.target == "python" else "I"
            return f"({args[0]} + {unit} * ({args[1]}))"
        if self.target == "python":
            if op in _SPECIAL:
                fn = self.module("scipy.special") + "." + op
            elif op == "same_bag":
                np = self.module("numpy")
                return f"{np}.array_equal({np}.sort({args[0]}), {np}.sort({args[1]}))"
            elif op == "distinct":
                np = self.module("numpy")
                return f"(lambda v: {np}.unique(v).size == v.size)({np}.asarray({args[0]}))"
            elif fn:
                fn = self.module("numpy") + "." + fn
        if self.target == "matlab":
            if op == "round":
                return f'round({args[0]}, TieBreaker="even")'
            if op == "gammaincc":
                return f"gammainc({args[1]}, {args[0]}, 'upper')"
            if op == "dot":
                return f"sum(({args[0]}) .* ({args[1]}))"
            if op in ("total", "product", "mean"):
                fn = {"total": "sum", "product": "prod", "mean": "mean"}[op]
                return f"{fn}({args[0]}, 'all')"
            if op == "norm":
                return f"norm({args[0]}, 'fro')"
            if op == "same_bag":
                return f"isequal(sort({args[0]}), sort({args[1]}))"
        if self.target == "mathematica":
            if op == "log10":
                return f"Log[10, {args[0]}]"
            if op == "atan2":
                return f"ArcTan[{args[1]}, {args[0]}]"
            if op in _REDUCTIONS:
                values = f"Flatten[{args[0]}]"
                return f"(Times @@ {values})" if op == "product" else f"{fn}[{values}]"
            if op == "distinct":
                return f"DuplicateFreeQ[{args[0]}]"
            if op == "same_bag":
                return f"(Sort[{args[0]}] == Sort[{args[1]}])"
        if not fn:
            _unsupported(node)
        left, right = ("[", "]") if self.target == "mathematica" else ("(", ")")
        return fn + left + ", ".join(args) + right


def render_code(target, left, relation, right, weight, assignment):
    renderer = _Code(target, (left, right, weight))
    text = renderer.expression(right)
    if relation:
        operator = relation
        if relation == "=":
            if assignment:
                operator = ":=" if target == "maple" else "="
            elif target != "maple":
                operator = "=="
        text = f"{renderer.expression(left)} {operator} {text}"
    if target in ("matlab", "maple") and assignment:
        text += ";"
    if weight:
        note = f"weight = {renderer.expression(weight)}"
        if target == "mathematica":
            text += " (* " + note + " *)"
        else:
            text += ("  % " if target == "matlab" else "  # ") + note
    imports = [f"import {module} as {alias}" for module, alias in sorted(renderer.imports.items())]
    return "\n".join([*imports, text])
