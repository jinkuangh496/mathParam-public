"""Display layouts for the same formula tree used by the code exporters."""
from html import escape
import re

from .formula_export_code import _number
from .language._lex import COMPARISON_OPS, UNARY_EXTREMA

_MATHML = "http://www.w3.org/1998/Math/MathML"
_OMML = "http://schemas.openxmlformats.org/officeDocument/2006/math"
_ESCAPE = {"\\": r"\textbackslash{}", "^": r"\textasciicircum{}", "~": r"\textasciitilde{}",
           **{ch: "\\"+ch for ch in "{}%$&_*#"}}
_SCRIPT = str.maketrans("0123456789+-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻")
_SUB = str.maketrans("0123456789+-", "₀₁₂₃₄₅₆₇₈₉₊₋")
_SYMBOL = {"*": "·", "@": "×", "<=": "≤", ">=": "≥", "-": "−"}
_TEX = {"*": r"\cdot ", "@": r"\times ", "<=": r"\leq ", ">=": r"\geq ",
        "∀": r"\forall ", "∃": r"\exists ", "∈": r"\in ",
        "∫": r"\int ", "∑": r"\sum ", "∏": r"\prod ", "π": r"\pi ", "∞": r"\infty ",
        "…": r"\ldots ", "′": r"\prime ", "⟨": r"\langle ", "⟩": r"\rangle "}
_TEX_CALL = {"log10": "log", "log": "ln", "asin": "arcsin", "acos": "arccos", "atan": "arctan",
             **{name: name for name in "sin cos tan exp sinh cosh tanh min max".split()}}
_ORDER = {"+": 10, "-": 10, "*": 20, "/": 20, "@": 20, "^": 40}
_COMPARISONS = {op: symbol for symbol, op in COMPARISON_OPS.items()}
_EXTREMA = {op: name for name, op in UNARY_EXTREMA.items()}


def _tex_name(value):
    return "".join(_ESCAPE.get(c,c) for c in value)


def _om(tag, body):
    return f"<m:{tag}>{body}</m:{tag}>"


def _row(text):
    return "<mrow>" + text + "</mrow>"


class _Layout:
    def __init__(self, target):
        self.fmt = target

    def atom(self, value, kind="mo"):
        if self.fmt == "latex":
            if kind == "fn":
                return ("\\" + _TEX_CALL[value] if value in _TEX_CALL
                        else r"\operatorname{" + _tex_name(value) + "}")
            if kind == "mi":
                return value if len(value) == 1 and value.isalpha() else r"\mathrm{" + _tex_name(value) + "}"
            return _TEX.get(value, value)
        actual = _SYMBOL.get(value, value) if kind == "mo" else value
        if self.fmt == "omml":
            return _om("r", _om("t", escape(actual, quote=False)))
        if self.fmt == "mathml":
            if kind == "fn":
                return '<mi mathvariant="normal">' + escape(actual, quote=False) + "</mi>"
            return f"<{kind}>" + escape(actual, quote=False) + f"</{kind}>"
        if self.fmt == "word_linear" and kind == "mo":
            return "*" if value == "*" else value if value == "-" else actual
        return actual

    def fence(self, text, left="(", right=")"):
        if self.fmt == "latex":
            return r"\left" + left + text + r"\right" + right
        return self.atom(left) + text + self.atom(right)

    def divide(self, a,b):
        if self.fmt == "latex":
            return r"\frac{" + a + "}{" + b + "}"
        if self.fmt == "mathml":
            return "<mfrac>" + _row(a)+_row(b) + "</mfrac>"
        if self.fmt == "omml":
            return _om("f", _om("num", a)+_om("den", b))
        return a + "/" + b

    def radical(self, content):
        if self.fmt == "latex":
            return r"\sqrt{" + content + "}"
        if self.fmt == "mathml":
            return "<msqrt>" + _row(content) + "</msqrt>"
        if self.fmt == "omml":
            return _om("rad", '<m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/>' + _om("e", content))
        return "√" + self.fence(content)

    def script(self, value, *, lower=None, upper=None):
        if self.fmt == "latex":
            lo = "_{"+lower+"}" if lower is not None else ""
            hi = "^{"+upper+"}" if upper is not None else ""
            return "{"+value+"}"+lo+hi
        tag = ("Sub" if lower is not None else "") + ("Sup" if upper is not None else "")
        if self.fmt == "mathml":
            name = "m" + tag.lower()
            return f"<{name}>" + "".join(_row(t) for t in (value,lower,upper) if t is not None) + f"</{name}>"
        if self.fmt == "omml":
            data = _om("e", value)
            if lower is not None:
                data += _om("sub", lower)
            if upper is not None:
                data += _om("sup", upper)
            return _om("s"+tag, data)
        for content, op, table in ((lower, "_", _SUB), (upper, "^", _SCRIPT)):
            if content is None:
                continue
            if self.fmt == "preview" and re.fullmatch(r"[+-]?\d+", content):
                value += content.translate(table)
            else:
                value += op + (content if content.isalnum() else "("+content+")")
        return value

    def array(self, args):
        if not args or any(row.op != "array" for row in args):
            return self.fence(self.list(args), "[", "]")
        if self.fmt == "latex":
            rows = [" & ".join(self.render(v) for v in row.args) for row in args]
            return r"\begin{bmatrix}" + r" \\ ".join(rows) + r"\end{bmatrix}"
        if self.fmt == "mathml":
            rows = ["<mtr>"+"".join("<mtd>"+self.render(v)+"</mtd>" for v in row.args)+"</mtr>" for row in args]
            content = "<mtable>"+"".join(rows)+"</mtable>"
        elif self.fmt == "omml":
            rows = [_om("mr", "".join(_om("e",self.render(v)) for v in row.args)) for row in args]
            content = _om("m", "".join(rows))
        else:
            content = self.list(args)
        return self.fence(content,"[","]")

    def list(self, args):
        return self.atom(",").join(self.render(a) for a in args)

    def render(self, n, enclosing=0):
        op, args = _EXTREMA.get(n.op, n.op), n.args
        if op in _COMPARISONS:
            term = self.render(args[0], 1) + self.atom(_COMPARISONS[op]) + self.render(args[1], 1)
            return self.fence(term) if enclosing else term
        if op == "binding_text":
            return self.atom(str(n.value), "mi")
        if op == "number":
            literal = _number(n.value)
            if "e" in literal:
                value, exponent = literal.split("e")
                product = (self.atom(value,"mn") + self.atom("@")
                           + self.script(self.atom("10","mn"),upper=self.atom(str(int(exponent)),"mn")))
                return self.fence(product) if enclosing > 20 else product
            return self.atom(literal,"mn")
        if op == "pi":
            return self.atom("π", "mi" if self.fmt == "mathml" else "mo")
        if op == "name":
            return self.atom(n.value,"mi")
        if op == "_index":
            return self.script(self.atom(n.value,"mi"),lower=self.list(args))
        if op == "_slice":
            return self.render(args[0]) + self.atom("…") + self.render(args[1])
        if op == "array":
            return self.array(args)
        if op in ("condition", "prime"):
            name = self.atom(n.value,"mi")
            if args[0].value:
                count = int(args[0].value)
                if self.fmt in ("preview", "word_linear"):
                    name += ("'" if self.fmt == "word_linear" else "′") * count
                else:
                    name = self.script(name,upper=self.atom("′")*count)
            return name + (self.fence(self.render(args[1])) if op == "condition" else "")
        if op == "^":
            unit = self.render(args[0], 41)
            power = self.script(unit,upper=self.render(args[1]))
            return self.fence(power) if enclosing > 40 else power
        if op == "/" and self.fmt not in ("preview","word_linear"):
            return self.divide(*[self.render(a) for a in args])
        if op in _ORDER:
            if len(args)==1:
                level = 30
                term = self.atom(op) + self.render(args[0], level+1)
            else:
                level = _ORDER[op]
                term = self.render(args[0],level) + self.atom(op) + self.render(args[1],level+1)
            return self.fence(term) if level < enclosing else term
        if op in ("integral","derivative"):
            term = self.calculus(n)
            return self.fence(term) if enclosing > 0 else term
        if args and args[0].op == "_each":
            loop = args[0]
            body, lo, hi = loop.args
            var = self.atom(loop.value,"mi")
            if op in ("all", "any"):
                interval = self.fence(self.render(lo) + self.atom("…") + self.render(hi), "[", "]")
                value = (self.atom("∀" if op == "all" else "∃") + var + self.atom("∈")
                         + interval + self.atom(",") + self.fence(self.render(body)))
                return self.fence(value) if enclosing else value
            if op in ("total","product"):
                bounds = self.script(self.atom("∑" if op=="total" else "∏"),
                                     lower=var+self.atom("=")+self.render(lo),upper=self.render(hi))
                value = bounds+self.fence(self.render(body))
                return self.fence(value) if enclosing>0 else value
            part = self.render(body)+self.atom(",")+var+self.atom("=")+self.render(lo)+self.atom("…")+self.render(hi)
            return self.atom(op,"fn")+self.fence(part)
        if op == "sqrt":
            return self.radical(self.render(args[0]))
        if op == "abs":
            return self.fence(self.render(args[0]),"|","|")
        if op == "log10":
            return self.script(self.atom("log10" if self.fmt=="latex" else "log","fn"),
                               lower=self.atom("10","mn")) + self.fence(self.render(args[0]))
        return self.atom(op,"fn") + self.fence(self.list(args))

    def calculus(self, node):
        var = self.atom(node.value,"mi")
        body, point, *rest = [self.render(a) for a in node.args]
        d = self.atom("d","mi")
        if rest:
            sign = self.script(self.atom("∫"),lower=point,upper=rest[0])
            return sign + self.fence(body) + d + var
        diff = self.divide(d,self.fence(d+var) if self.fmt in ("preview","word_linear") else d+var)
        return diff + self.fence(body) + self.script(self.atom("|"),lower=var+self.atom("=")+point)


def render_layout(target, left, relation, right, weight, assignment):
    renderer = _Layout(target)

    def operand(node):
        group = node.op in _COMPARISONS or (node.op in ("all", "any") and node.args[0].op == "_each")
        return renderer.render(node, 1 if relation and group else 0)

    result = operand(right)
    if relation:
        result = operand(left) + renderer.atom(relation) + result
    if weight:
        result += renderer.atom(",") + renderer.atom("weight","fn") + renderer.fence(renderer.render(weight))
    if target == "mathml":
        return f'<math xmlns="{_MATHML}">' + _row(result) + "</math>"
    if target == "omml":
        return f'<m:oMath xmlns:m="{_OMML}">' + result + "</m:oMath>"
    return result.rstrip() if target == "latex" else result
