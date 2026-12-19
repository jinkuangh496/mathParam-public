"""Parse and strip top-level MP presentation declarations; extract returns masked source and specs."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from unicodedata import category

from .model import Diagnostic, Span

__all__ = ["extract"]

MAX_CHARS = 2_000_000
MAX_NAME = 128
MAX_STRING = 4096
MAX_TOKENS = 200_000

_LINE = re.compile(r"[^\r\n]*(?:\r\n|[\r\n]|\Z)")
_NUMBER = re.compile(r"(?:[0-9]+(?:\.(?!\.)[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_FENCE = re.compile(r"^[ \t]*(`{3,})[ \t]*$")
_COLOR = re.compile(r"#[0-9A-Fa-f]{6}\Z")

_HEADS = {
    "plotview": "plotview", "图形视图": "plotview",
    "saveresult": "saveresult", "保存结果": "saveresult",
    "saveplot": "saveplot", "保存图形": "saveplot",
    "savetable": "savetable", "保存表格": "savetable",
    "copyplot": "copyplot", "复制图形": "copyplot",
    "chart": "chart",
    "style": "style",
    "curvereport": "curvereport",
    "historyplot": "historyplot",
    "sensitivity": "sensitivity",
    "图表": "chart",
    "图样": "style",
    "曲线评价": "curvereport",
    "优化过程图": "historyplot",
    "参数敏感性": "sensitivity",
}
_MARKERS = frozenset(("square", "diamond", "triangle", "cross", "circle", "plus", "none"))
_LINES = frozenset(("dotted", "solid", "dashed", "none"))
_FILLS = frozenset(("none", "solid"))
_LEGENDS = frozenset(("right", "left", "top", "bottom", "none"))
_SCALES = frozenset(("linear", "log10"))
_METHODS = frozenset(("css", "partial", "morris", "sobol", "scipysobol", "salibmorris"))
_SAMPLINGS = frozenset(("continuous", "quantized"))
_NORMALIZATIONS = frozenset(("maximum",))
_SOURCES = frozenset(("observed", "predicted", "aligned", "residual"))

_OPTION_BLOCK = re.compile(r"[ \t]*\[")
_SAVE = frozenset(("saveresult", "saveplot", "savetable"))
_DESTINATION = {
    "path": ("directory", None),
    "onexists": ("enum", ("error", "overwrite", "number")),
}
_OUTPUT_SCHEMAS = {
    "saveresult": {"scope": ("enum", ("question", "run")), **_DESTINATION},
    "saveplot": {"width": ("posint", None), "height": ("posint", None), "selected": ("bool", None), **_DESTINATION},
    "savetable": {
        "view": ("enum", ("summary", "parameters", "stats_metrics", "selection_stats", "output_fit_rows",
                          "observed_table", "aligned_table", "trajectory_table",
                          "table_data", "residuals", "equations", "violations", "simulation",
                          "model_text", "scan_values", "derived_values", "solution_count",
                          "stage", "evaluations", "points", "trajectory")),
        "table": ("posint", None), **_DESTINATION,
    },
    "copyplot": {"what": ("enum", ("image", "all", "selected"))},
    "plotview": {
        "panel": ("posint", None), "mode": ("enum", ("point_point", "point_line", "line_line", "xy", "residual")),
        "xcolumn": ("nonnegint", None), "ycolumn": ("nonnegint", None),
        "xscale": ("enum", ("linear", "auto", "ln", "log10")),
        "yscale": ("enum", ("linear", "auto", "ln", "log10")),
        "legend": ("bool", None), "grid": ("bool", None),
        "tool": ("enum", ("pan", "zoom", "select")),
        "actions": ("idlist", None), "pan": ("vector", None), "select": ("vector", None),
        "zoom": ("vector", None), "additive": ("bool", None),
        "legendposition": ("vector", None), "legendstart": ("posint", None),
    },
}

_COMMON_FIGURE = {
    "legend": ("enum", _LEGENDS),
    "grid": ("bool", None),
    "xscale": ("enum", _SCALES),
    "yscale": ("enum", _SCALES),
    "xreverse": ("bool", None),
    "yreverse": ("bool", None),
    "xmin": ("finite", None),
    "xmax": ("finite", None),
    "ymin": ("finite", None),
    "ymax": ("finite", None),
    "xlabel": ("string", None),
    "ylabel": ("string", None),
}

_CHART_SCHEMA = {
    **_COMMON_FIGURE,
    "tables": ("tablelist", None),
    "path": ("string", None),
    "x": ("expression", None),
    "y": ("expression", None),
    "style": ("string", None),
    "label": ("string", None),
    "start": ("posint", None),
}

_SERIES_SCHEMA = {
    "label": ("string", None),
    "color": ("color", None),
    "marker": ("enum", _MARKERS),
    "fill": ("enum", _FILLS),
    "size": ("positive", None),
    "line": ("enum", _LINES),
    "width": ("nonnegative", None),
    "smooth": ("bool", None),
}
_SERIES_ALIASES = {
    "markerfill": "fill",
    "markersize": "size",
    "linewidth": "width",
}

_STYLE_SCHEMA = {
    "colors": ("colorlist", None),
    "markers": ("markerlist", None),
    "observed": ("enum", _LINES),
    "predicted": ("enum", _LINES),
    "aligned": ("enum", _LINES),
    "residual": ("enum", _LINES),
    "markersize": ("positive", None),
    "markerfill": ("enum", _FILLS),
    "linewidth": ("nonnegative", None),
    "observedwidth": ("nonnegative", None),
    "predictedwidth": ("nonnegative", None),
    "alignedwidth": ("nonnegative", None),
    "residualwidth": ("nonnegative", None),
    "observedcolor": ("color", None),
    "predictedcolor": ("color", None),
    "alignedcolor": ("color", None),
    "residualcolor": ("color", None),
    "label": ("string", None),
    "observedlabel": ("string", None),
    "predictedlabel": ("string", None),
    "alignedlabel": ("string", None),
    "residuallabel": ("string", None),
    "smooth": ("bool", None),
}
_STYLE_ALIASES = {
    "fill": "markerfill",
    "size": "markersize",
    "width": "linewidth",
}

_CURVE_REPORT_SCHEMA = {
    "metrics": ("metriclist", None),
    "include": ("include", None),
    "excelreference": ("bool", None),
    "initialstate": ("bool", None),
    "trajectory": ("name", None),
    "axis": ("name", None),
    "outputs": ("namelist", None),
}

_HISTORY_SCHEMA = {
    **_COMMON_FIGURE,
    "x": ("expression", None),
    "y": ("expression", None),
    "style": ("string", None),
    "start": ("posint", None),
    "label": ("string", None),
    "color": ("color", None),
    "marker": ("enum", _MARKERS),
    "fill": ("enum", _FILLS),
    "size": ("positive", None),
    "linestyle": ("enum", _LINES),
    "width": ("nonnegative", None),
    "smooth": ("bool", None),
}
_HISTORY_ALIASES = {"line": "linestyle"}

_SENSITIVITY_SCHEMA = {
    "method": ("enum", _METHODS),
    "range": ("range", None),
    "lowerpercent": ("finite", None),
    "upperpercent": ("finite", None),
    "samples": ("posint", None),
    "levels": ("posint", None),
    "sampling": ("enum", _SAMPLINGS),
    "metric": ("identifier", None),
    "penalty": ("bool", None),
    "run": ("identifier", None),
    "plots": ("idlist", None),
    "absolute": ("positive", None),
    "seed": ("nonnegint", None),
    "center": ("identifier", None),
    "normalize": ("enum", _NORMALIZATIONS),
}

_TRUE = frozenset(("true", "on", "yes"))
_FALSE = frozenset(("false", "off", "no"))


def _name_start(ch: str) -> bool:
    return ch == "_" or category(ch).startswith("L")


def _name_part(ch: str) -> bool:
    return _name_start(ch) or category(ch).startswith("M") or ch.isdecimal()


@dataclass(frozen=True, slots=True)
class _Line:
    number: int
    start: int
    content: str
    ending: str
    visible: str
    bom: int


def _lines(source: str) -> list[_Line]:
    result = []
    for number, match in enumerate(_LINE.finditer(source), 1):
        raw = match.group()
        if raw == "" and match.start() == len(source) and number > 1:
            break
        if raw.endswith("\r\n"):
            content, ending = raw[:-2], "\r\n"
        elif raw.endswith(("\r", "\n")):
            content, ending = raw[:-1], raw[-1]
        else:
            content, ending = raw, ""
        bom = 1 if number == 1 and content.startswith("\ufeff") else 0
        result.append(_Line(number, match.start(), content, ending, content[bom:], bom))
    return result


def _head(line: _Line) -> tuple[str, int, int] | None:
    text = line.visible
    pos = 0
    while pos < len(text) and text[pos] in " \t":
        pos += 1
    if pos >= len(text) or text[pos] == "#" or not _name_start(text[pos]):
        return None
    end = pos + 1
    while end < len(text) and _name_part(text[end]):
        end += 1
    word = text[pos:end]
    kind = _HEADS.get(word.casefold() if word.isascii() else word)
    if kind is None:
        return None
    after = end
    while after < len(text) and text[after] in " \t":
        after += 1
    if after >= len(text) or text[after] == "#":
        return None
    following = text[after]
    if kind == "style":
        if following != '"':
            return None
    elif following not in ('"', "["):
        return None
    offset = line.bom + pos
    return kind, offset, offset + 1


def _update_depth(text: str, depth: int) -> int:
    pos = 0
    while pos < len(text):
        ch = text[pos]
        if ch == "#":
            break
        if ch == '"':
            pos += 1
            while pos < len(text):
                if text[pos] == "\\":
                    pos += 2
                elif text[pos] == '"':
                    pos += 1
                    break
                else:
                    pos += 1
            continue
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        pos += 1
    return depth


@dataclass(frozen=True, slots=True)
class _Token:
    kind: str
    text: str
    value: object
    span: Span


class _Lexer:
    def __init__(self, source: str, offset: int, line: int, column: int):
        self.source = source
        self.index = offset
        self.line = line
        self.column = column
        self.count = 0

    def _span(self, line: int, column: int) -> Span:
        return Span(line, column, self.line, self.column)

    def _advance(self) -> str:
        ch = self.source[self.index]
        if ch == "\r" and self.index + 1 < len(self.source) and self.source[self.index + 1] == "\n":
            self.index += 2
            self.line += 1
            self.column = 1
        elif ch in "\r\n":
            self.index += 1
            self.line += 1
            self.column = 1
        else:
            self.index += 1
            self.column += 1
        return ch

    def _skip_trivia(self) -> None:
        while self.index < len(self.source):
            ch = self.source[self.index]
            if ch in " \t\r\n":
                self._advance()
                continue
            if ch == "#":
                while self.index < len(self.source) and self.source[self.index] not in "\r\n":
                    self._advance()
                continue
            break

    def token(self, *, directory=False) -> _Token:
        self._skip_trivia()
        self.count += 1
        if self.count > MAX_TOKENS:
            raise Diagnostic("E013", Span(self.line, self.column, self.line, self.column))
        if self.index >= len(self.source):
            span = Span(self.line, self.column, self.line, self.column)
            return _Token("eof", "", None, span)
        line, column = self.line, self.column
        start = self.index
        ch = self.source[self.index]
        if ch == '"':
            return self._string(line, column, directory=directory)
        if _name_start(ch):
            self._advance()
            while self.index < len(self.source) and _name_part(self.source[self.index]):
                self._advance()
            text = self.source[start:self.index]
            span = self._span(line, column)
            if len(text) > MAX_NAME:
                raise Diagnostic("E013", span, "name")
            return _Token("id", text, text, span)
        if ch.isdigit() or (ch == "." and self.index + 1 < len(self.source)
                            and self.source[self.index + 1].isdigit()):
            match = _NUMBER.match(self.source, self.index)
            assert match is not None
            while self.index < match.end():
                self._advance()
            text = self.source[start:self.index]
            span = self._span(line, column)
            if len(text) > 128:
                raise Diagnostic("E003", span, "number")
            try:
                value = float(text)
            except ValueError:
                raise Diagnostic("E003", span, "number") from None
            if not math.isfinite(value):
                raise Diagnostic("E003", span, "number")
            return _Token("number", text, value, span)
        if ch in "=,()[]/%-+":
            self._advance()
            return _Token(ch, ch, ch, self._span(line, column))
        self._advance()
        raise Diagnostic("E001", self._span(line, column), ch)

    def _string(self, line: int, column: int, *, directory=False) -> _Token:
        opening = Span(line, column, line, column + 1)
        self._advance()
        chars = []
        while self.index < len(self.source):
            ch = self.source[self.index]
            if ch in "\r\n":
                raise Diagnostic("E002", opening, "string")
            if ch == '"':
                self._advance()
                value = "".join(chars)
                return _Token("string", value, value, self._span(line, column))
            if not directory and ch == "\\":
                escape_line, escape_column = self.line, self.column
                self._advance()
                if self.index >= len(self.source) or self.source[self.index] in "\r\n":
                    raise Diagnostic("E002", Span(escape_line, escape_column, self.line, self.column), "string")
                escaped = self._advance()
                if escaped not in ('"', "\\"):
                    raise Diagnostic(
                        "E002",
                        Span(escape_line, escape_column, self.line, self.column),
                        "escape",
                    )
                chars.append(escaped)
            else:
                chars.append(self._advance())
            if len(chars) > MAX_STRING:
                raise Diagnostic("E013", self._span(line, column), "string")
        raise Diagnostic("E002", opening, "string")


class _Parser:
    def __init__(self, source: str, offset: int, line: int, column: int):
        self.lexer = _Lexer(source, offset, line, column)
        self.current: _Token | None = None
        self.previous: _Token | None = None

    def peek(self) -> _Token:
        if self.current is None:
            self.current = self.lexer.token()
        return self.current

    def take(self) -> _Token:
        token = self.peek()
        self.previous = token
        self.current = None
        return token

    def _fail(self, token: _Token, detail: str, code: str = "E028") -> None:
        raise Diagnostic(code, token.span, detail)

    def _expect(self, kind: str, detail: str, *, code: str = "E028",
                anchor: Span | None = None) -> _Token:
        token = self.peek()
        if token.kind == kind:
            return self.take()
        if code == "E011" and anchor is not None:
            raise Diagnostic(code, anchor, detail)
        self._fail(token, detail, code)
        raise AssertionError

    def parse(self) -> tuple[dict, Span]:
        head = self.take()
        kind = _HEADS.get(head.text.casefold() if head.text.isascii() else head.text)
        if kind is None:
            self._fail(head, "declaration")
        if kind in _OUTPUT_SCHEMAS:
            return self._output(kind, head)
        if kind == "style":
            title_token = self._expect("string", "style_title")
            title = str(title_token.value)
            if not title:
                raise Diagnostic("E028", title_token.span, "style_title")
        else:
            title = str(self.take().value) if self.peek().kind == "string" else ""
        opening = self._expect("[", f"{kind}_block")
        options: dict = {}
        if kind == "chart":
            self._chart(options, opening.span)
            if "series" not in options:
                options["series"] = []
        elif kind == "style":
            self._options(options, _STYLE_SCHEMA, "style", opening.span, aliases=_STYLE_ALIASES)
        elif kind == "curvereport":
            self._options(options, _CURVE_REPORT_SCHEMA, "curvereport", opening.span)
        elif kind == "historyplot":
            self._options(options, _HISTORY_SCHEMA, "historyplot", opening.span, aliases=_HISTORY_ALIASES)
        else:
            self._options(options, _SENSITIVITY_SCHEMA, "sensitivity", opening.span)
        closing = self.take()
        if closing.kind != "]":
            self._fail(closing, kind, "E011")
        spec = {"kind": kind, "title": title, "line": head.span.line, "end_line": closing.span.end_line}
        spec.update(options)
        return spec, closing.span

    def _output(self, kind: str, head: _Token) -> tuple[dict, Span]:
        from .output_commands import validate
        options = {}
        title, last = "", head
        if kind in _SAVE:
            last = self._expect("string", kind)
            title = str(last.value)
        # [] is optional after a filename. Never consume the next line's statement.
        if kind not in _SAVE or _OPTION_BLOCK.match(self.lexer.source, self.lexer.index):
            opening = self._expect("[", f"{kind}_block")
            self._options(options, _OUTPUT_SCHEMAS[kind], kind, opening.span)
            last = self._expect("]", kind, code="E011")
        spec = dict(kind=kind, title=title, line=head.span.line, column=head.span.column,
                    end_line=last.span.end_line, end_column=last.span.end_column, **options)
        validate(spec)
        return spec, last.span

    def _options(self, result: dict, schema: dict, kind: str, opening: Span, *,
                 aliases: dict[str, str] | None = None) -> None:
        aliases = aliases or {}
        while True:
            token = self.peek()
            if token.kind == "]":
                return
            if token.kind == "eof":
                raise Diagnostic("E011", opening, kind)
            if token.kind == ",":
                self.take()
                continue
            if token.kind != "id":
                self._fail(token, f"{kind}_option")
            key_token = self.take()
            raw_key = key_token.text.casefold()
            key = aliases.get(raw_key, raw_key)
            if key not in schema:
                raise Diagnostic("E028", key_token.span, raw_key)
            if key in result:
                raise Diagnostic("E028", key_token.span, key)
            if self.peek().kind == "=":
                self.take()
                value = self._value(schema[key], key)
            elif schema[key][0] == "bool":
                value = True
            else:
                self._fail(self.peek(), key)
                raise AssertionError
            result[key] = value

    def _chart(self, result: dict, opening: Span) -> None:
        while True:
            token = self.peek()
            if token.kind == "]":
                return
            if token.kind == "eof":
                raise Diagnostic("E011", opening, "chart")
            if token.kind == ",":
                self.take()
                continue
            if token.kind != "id":
                self._fail(token, "chart_option")
            key_token = self.take()
            key = key_token.text.casefold()
            if key in ("series", "系列"):
                result.setdefault("series", []).append(self._series(opening))
                continue
            if key not in _CHART_SCHEMA:
                raise Diagnostic("E028", key_token.span, key)
            if key in result:
                raise Diagnostic("E028", key_token.span, key)
            if key == "path" and "tables" in result:
                raise Diagnostic("E028", key_token.span, "path")
            if key == "tables" and "path" in result:
                raise Diagnostic("E028", key_token.span, "tables")
            if self.peek().kind == "=":
                self.take()
                value = self._value(_CHART_SCHEMA[key], key)
            elif _CHART_SCHEMA[key][0] == "bool":
                value = True
            else:
                self._fail(self.peek(), key)
                raise AssertionError
            result[key] = value

    def _series(self, chart_opening: Span) -> dict:
        source_token = self._expect("id", "series", anchor=chart_opening)
        source = source_token.text.casefold()
        if source not in _SOURCES:
            raise Diagnostic("E028", source_token.span, "source")
        opening = self._expect("(", "series", anchor=chart_opening)
        table = self._table_argument()
        self._expect(",", "series", anchor=opening.span)
        x = self._expression("x")
        self._expect(",", "series", anchor=opening.span)
        y = self._expression("y")
        self._expect(")", "series", anchor=opening.span)
        series = {"source": source, "table": table, "x": x, "y": y}
        if self.peek().kind == "[":
            options_open = self.take()
            self._options(series, _SERIES_SCHEMA, "series", options_open.span, aliases=_SERIES_ALIASES)
            if self.peek().kind != "]":
                self._fail(self.peek(), "series", "E011")
            self.take()
        return series

    def _table_argument(self) -> str:
        token = self.peek()
        if token.kind == "string":
            self.take()
            if not token.value:
                raise Diagnostic("E028", token.span, "table")
            return str(token.value)
        if token.kind == "id":
            self.take()
            return token.text
        self._fail(token, "table")
        raise AssertionError

    def _expression(self, key: str) -> str:
        left = self.peek()
        if left.kind != "id":
            self._fail(left, key)
        self.take()
        if self.peek().kind in ("+", "-", "*", "%", "("):
            self._fail(self.peek(), key)
        if self.peek().kind != "/":
            return left.text
        self.take()
        right = self.peek()
        if right.kind != "id":
            self._fail(right, key)
        self.take()
        if self.peek().kind in ("/", "+", "-", "*", "%", "("):
            self._fail(self.peek(), key)
        return f"{left.text} / {right.text}"

    def _signed_number(self, key: str) -> tuple[float, _Token, _Token]:
        sign = 1.0
        first = self.peek()
        if first.kind in ("+", "-"):
            self.take()
            if first.kind == "-":
                sign = -1.0
        number = self.peek()
        if number.kind != "number":
            self._fail(number, key)
        self.take()
        return sign * float(number.value), first, number

    def _numbered_span(self, first: _Token, number: _Token) -> Span:
        return Span(first.span.line, first.span.column, number.span.end_line, number.span.end_column)

    def _value(self, spec: tuple[str, object], key: str) -> object:
        kind, extra = spec
        if kind == "directory":
            # Preserve pasted Windows paths, including a trailing separator.
            token = self.lexer.token(directory=True)
            if token.kind != "string":
                self._fail(token, key)
            self.previous = token
            return token.value
        token = self.peek()
        if kind == "bool":
            if token.kind != "id":
                self._fail(token, key)
            word = token.text.casefold()
            if word in _TRUE:
                self.take()
                return True
            if word in _FALSE:
                self.take()
                return False
            self._fail(token, key)
        if kind == "string":
            if token.kind != "string":
                self._fail(token, key)
            self.take()
            return token.value
        if kind == "color":
            if token.kind != "string":
                self._fail(token, key)
            self.take()
            if not isinstance(token.value, str) or not _COLOR.fullmatch(token.value):
                raise Diagnostic("E028", token.span, key)
            return token.value
        if kind == "enum":
            if token.kind != "id":
                self._fail(token, key)
            self.take()
            value = token.text.casefold()
            if value not in extra:
                raise Diagnostic("E028", token.span, key)
            return value
        if kind == "identifier":
            if token.kind != "id":
                self._fail(token, key)
            self.take()
            return token.text.casefold()
        if kind == "name":
            if token.kind != "id":
                self._fail(token, key)
            self.take()
            return token.text
        if kind == "expression":
            return self._expression(key)
        if kind == "finite":
            value, first, number = self._signed_number(key)
            if not math.isfinite(value):
                raise Diagnostic("E003", self._numbered_span(first, number), key)
            return value
        if kind in ("positive", "nonnegative"):
            value, first, number = self._signed_number(key)
            if not math.isfinite(value):
                raise Diagnostic("E003", self._numbered_span(first, number), key)
            if (kind == "positive" and value <= 0) or (kind == "nonnegative" and value < 0):
                raise Diagnostic("E028", self._numbered_span(first, number), key)
            return value
        if kind in ("int", "posint", "nonnegint"):
            value, first, number = self._signed_number(key)
            if not math.isfinite(value) or not value.is_integer():
                raise Diagnostic("E028", self._numbered_span(first, number), key)
            integer = int(value)
            if kind == "posint" and integer <= 0:
                raise Diagnostic("E028", self._numbered_span(first, number), key)
            if kind == "nonnegint" and integer < 0:
                raise Diagnostic("E028", self._numbered_span(first, number), key)
            return integer
        if kind == "range":
            value, first, number = self._signed_number(key)
            span = self._numbered_span(first, number)
            if not math.isfinite(value):
                raise Diagnostic("E003", span, key)
            if self.peek().kind == "%":
                unit = self.take()
                span = Span(span.line, span.column, unit.span.end_line, unit.span.end_column)
            if value <= 0:
                raise Diagnostic("E028", span, key)
            return value
        if kind == "tablelist":
            return self._list("tablelist", key)
        if kind == "colorlist":
            return self._list("colorlist", key)
        if kind == "markerlist":
            return self._list("markerlist", key)
        if kind == "metriclist":
            return self._list("metriclist", key)
        if kind == "vector":
            return self._list("vector", key)
        if kind == "idlist":
            return self._list("idlist", key)
        if kind == "namelist":
            return self._list("namelist", key)
        if kind == "include":
            if token.kind == "[":
                return self._list("includelist", key)
            if token.kind == "id":
                self.take()
                return token.text.casefold()
            if token.kind == "string":
                self.take()
                return token.value
            self._fail(token, key)
        raise AssertionError(kind)

    def _list(self, kind: str, key: str) -> list:
        opening = self._expect("[", key)
        values = []
        while True:
            token = self.peek()
            if token.kind == "]":
                self.take()
                break
            if token.kind == "eof":
                raise Diagnostic("E011", opening.span, key)
            if token.kind == ",":
                self.take()
                continue
            if kind in ("tablelist", "includelist", "namelist"):
                if token.kind not in ("string", "id"):
                    self._fail(token, key)
                self.take()
                value = token.value if token.kind == "string" else token.text
            elif kind == "colorlist":
                if token.kind != "string" or not isinstance(token.value, str) or not _COLOR.fullmatch(token.value):
                    self._fail(token, key)
                self.take()
                value = token.value
            elif kind == "markerlist":
                if token.kind != "id":
                    self._fail(token, key)
                self.take()
                value = token.text.casefold()
                if value not in _MARKERS:
                    raise Diagnostic("E028", token.span, key)
            elif kind == "vector":
                value = self._value(("finite", None), key)
            elif kind in ("metriclist", "idlist"):
                if token.kind != "id":
                    self._fail(token, key)
                self.take()
                value = token.text.casefold()
            else:
                raise AssertionError(kind)
            values.append(value)
        if not values:
            raise Diagnostic("E028", opening.span, key)
        return values


def extract(source: str) -> tuple[str, list[dict]]:
    """Return line-preserving source with declarations blanked and normalized declaration dicts."""
    if not isinstance(source, str):
        raise Diagnostic("E001")
    if len(source) > MAX_CHARS:
        raise Diagnostic("E013")
    lines = _lines(source)
    output = [line.content + line.ending for line in lines]
    specs = []
    depth = 0
    fence_ticks = 0
    index = 0
    while index < len(lines):
        line = lines[index]
        match = _FENCE.fullmatch(line.visible)
        if fence_ticks:
            if match and len(match.group(1)) == fence_ticks:
                fence_ticks = 0
            index += 1
            continue
        if match:
            fence_ticks = len(match.group(1))
            index += 1
            continue
        if depth:
            depth = _update_depth(line.visible, depth)
            index += 1
            continue
        candidate = _head(line)
        if candidate is None:
            depth = _update_depth(line.visible, depth)
            index += 1
            continue
        kind, offset, column = candidate
        parser = _Parser(source, line.start + offset, line.number, column)
        spec, close = parser.parse()
        closing_line = lines[spec["end_line"] - 1]
        tail = closing_line.content[close.end_column - 1:]
        extra = 0
        while extra < len(tail) and tail[extra] in " \t":
            extra += 1
        if extra < len(tail) and tail[extra] != "#":
            start_column = close.end_column + extra
            end_column = start_column + len(tail) - extra
            raise Diagnostic(
                "E028",
                Span(spec["end_line"], start_column, spec["end_line"], end_column),
                kind,
            )
        for blank in range(index, spec["end_line"]):
            output[blank] = lines[blank].ending
        specs.append(spec)
        index = spec["end_line"]
    return "".join(output), specs
