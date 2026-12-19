"""Non-evaluating editor aids. Offsets always refer to the unmodified Python string."""
from dataclasses import dataclass
from itertools import chain
import re
from unicodedata import normalize

from . import _checked
from ._expression import MAX_INDEX
from ._lex import (
    CALCULUS, COMPARISON_OPS, CONSTANTS, FUNCTIONS, FUNCTION_OPS, FUNCTION_WORDS,
    HEADS, LOOP_ALIASES, LOOP_REDUCTIONS, LOOP_WORDS, MAX_NAME, PARAM_METADATA, PHRASE_KEYWORDS,
    P7_FUNCTIONS, PREDICATES, RESERVED, SCIENCE_HEADS, SCIENCE_WORDS,
    _CHINESE, _CONTEXT, _NUMBER,
    _STATEMENTS, _name_part, _name_start, SYSTEM_WORDS, PLAN_WORDS,
)
from ._syntax import KINDS
from ..catalog import OUTPUT_NAMES, OUTPUT_ZH
from ..prediction_editor import in_fence, masked_source, protected_ranges
from ..presentation_syntax import _OUTPUT_SCHEMAS

__all__ = ["highlight", "completion_span", "suggest"]

# A keystroke must never require building an AST or scanning an entire large data file.
_WINDOW = 32_768
_MAX_TAGS = 1500
_MAX_CHOICES = 64
_ZH = (_STATEMENTS | _CONTEXT | SCIENCE_WORDS | LOOP_WORDS | SYSTEM_WORDS | PLAN_WORDS
       | {"toolbox": "工具箱", "as": "作为", "param require": "参数 约束"})
_ZH.update({name: name for name in (
    "paramNames", "paramUpper", "paramLower", "paramStart", "paramInitial", "paramDecimals",
)})
_ZH.update(sweep="扫描", missing="缺测", readout="读出", max_rhs="右端上限", max_analysis="分析上限")
_ZH["from"] = "来自"
_ZH.update(fitrows="拟合行", fitwhere="拟合条件", detect="探测")
_ZH.update(question="问题", tablefile="文件表", sheet="工作表", range="区域",
           loss="损失", error="误差", groupplot="分表图", slotplot="跨表图",
           note="说明", input="待补")
_ZH.update(chart="图表", series="系列", style="图样", curvereport="曲线评价",
           historyplot="优化过程图", sensitivity="参数敏感性")
_ZH.update(OUTPUT_ZH)
_PREDICTION_ZH = {"predict": "预测", "align": "对齐", "on": "选表",
                  "with": "工况", "python": "python"}
_RESULT_HEADS = ("chart", "style", "curvereport", "historyplot", "sensitivity", *OUTPUT_NAMES)
_EXTENDED = ("timeline", "flow", "initial", "boundary", "observe", "using", "tune", "chain", "toolbox",
             "missing", "sweep", "readout", "tablefile", "loss", "error", "groupplot", "slotplot",
             "note", "input", "predict", *_RESULT_HEADS)
_RESULT_CAMEL = {"curvereport": "curveReport", "historyplot": "historyPlot", **OUTPUT_NAMES}
_RESULT_SERIES_SOURCES = ("observed", "predicted", "aligned", "residual")
_RESULT_MARKERS = ("square", "diamond", "triangle", "cross", "circle", "plus", "none")
_RESULT_LINES = ("dotted", "solid", "dashed", "none")
_RESULT_FILLS = ("none", "solid")
_RESULT_LEGENDS = ("right", "left", "top", "bottom", "none")
_RESULT_SCALES = ("linear", "log10")
_FIGURE_OPTIONS = (
    "legend", "grid", "xscale", "yscale", "xreverse", "yreverse",
    "xmin", "xmax", "ymin", "ymax", "xlabel", "ylabel",
)
_BOOL_OPTIONS = frozenset((
    "grid", "xreverse", "yreverse", "excelReference", "initialState", "smooth", "penalty",
))
# Keep these options contextual so generic names such as x and y remain model identifiers.
def _output_option(key):
    return "onExists" if key == "onexists" else key


_RESULT_OPTIONS = {
    "chart": ("tables", "path", "x", "y", "style", "label", "start", *_FIGURE_OPTIONS),
    "series": ("label", "color", "marker", "fill", "size", "line", "width", "smooth"),
    "style": (
        "colors", "markers", "observed", "predicted", "aligned", "residual",
        "markerSize", "markerFill", "lineWidth",
        "observedWidth", "predictedWidth", "alignedWidth", "residualWidth",
        "observedColor", "predictedColor", "alignedColor", "residualColor",
        "label", "observedLabel", "predictedLabel", "alignedLabel", "residualLabel",
        "smooth",
    ),
    "curvereport": ("metrics", "include", "excelReference", "initialState",
                    "trajectory", "axis", "outputs"),
    "historyplot": ("x", "y", "style", "start", "label", "color", "marker",
                    "fill", "size", "lineStyle", "width", "smooth", *_FIGURE_OPTIONS),
    **{kind: tuple(map(_output_option, schema)) for kind, schema in _OUTPUT_SCHEMAS.items()},
    "sensitivity": ("method", "range", "lowerPercent", "upperPercent", "samples", "levels", "sampling", "metric",
                    "penalty", "run", "plots", "absolute", "seed", "center", "normalize"),
}
_RESULT_OPTION_ALIASES = {
    "series": {"markerfill": "fill", "markersize": "size", "linewidth": "width"},
    "style": {"fill": "markerFill", "size": "markerSize", "width": "lineWidth"},
    "historyplot": {"line": "lineStyle"},
}
_RESULT_VALUES = {
    ("series", "marker"): _RESULT_MARKERS,
    ("series", "fill"): _RESULT_FILLS,
    ("series", "line"): _RESULT_LINES,
    ("series", "smooth"): ("true", "false"),
    ("style", "markers"): _RESULT_MARKERS,
    ("style", "observed"): _RESULT_LINES,
    ("style", "predicted"): _RESULT_LINES,
    ("style", "aligned"): _RESULT_LINES,
    ("style", "residual"): _RESULT_LINES,
    ("style", "markerFill"): _RESULT_FILLS,
    ("style", "smooth"): ("true", "false"),
    ("curvereport", "metrics"): ("mre", "r"),
    ("curvereport", "include"): ("all",),
    ("curvereport", "excelReference"): ("true", "false"),
    ("curvereport", "initialState"): ("true", "false"),
    ("historyplot", "x"): ("generation", "fe"),
    ("historyplot", "y"): ("bestObjective", "objective"),
    **{(kind, _output_option(key)): choices if value_type == "enum" else ("true", "false")
       for kind, schema in _OUTPUT_SCHEMAS.items()
       for key, (value_type, choices) in schema.items() if value_type in ("enum", "bool")},
    ("plotview", "actions"): ("zoom_in", "zoom_out", "back", "forward", "reset_legend",
                              "clear_selection", "home", "grid", "legend"),
    ("sensitivity", "method"): ("css", "partial", "morris", "sobol", "scipysobol", "salibmorris"),
    ("sensitivity", "sampling"): ("continuous", "quantized"),
    ("sensitivity", "metric"): ("mre", "objective"),
    ("sensitivity", "penalty"): ("false", "true"),
    ("sensitivity", "run"): ("manual", "auto"),
    ("sensitivity", "plots"): ("ranking", "individual", "combined", "sampleError"),
    ("sensitivity", "normalize"): ("maximum",),
    ("chart", "legend"): _RESULT_LEGENDS,
    ("chart", "grid"): ("true", "false"),
    ("chart", "xreverse"): ("true", "false"),
    ("chart", "yreverse"): ("true", "false"),
    ("chart", "xscale"): _RESULT_SCALES,
    ("chart", "yscale"): _RESULT_SCALES,
    ("historyplot", "legend"): _RESULT_LEGENDS,
    ("historyplot", "grid"): ("true", "false"),
    ("historyplot", "marker"): _RESULT_MARKERS,
    ("historyplot", "fill"): _RESULT_FILLS,
    ("historyplot", "lineStyle"): _RESULT_LINES,
    ("historyplot", "smooth"): ("true", "false"),
    ("historyplot", "xreverse"): ("true", "false"),
    ("historyplot", "yreverse"): ("true", "false"),
    ("historyplot", "xscale"): _RESULT_SCALES,
    ("historyplot", "yscale"): _RESULT_SCALES,
}
_PARAM_METADATA = set(PARAM_METADATA) | {
    "paramnames", "paramupper", "paramlower", "paramstart", "paraminitial", "paramdecimals",
}
_PARAM_SNIPPETS = (
    "paramUpper as [5, 5, 5]",
    "paramLower as [-5, -5, -5]",
    "paramStart as [0, 0, 0]",
    "paramDecimals as [8, 8, 8]",
    "param require p1 + p2 <= 4",
    "whole n in [0, 4]",
    "integer k in [-3, 3]",
    "decimals 8",
    "real p1 in [5, 5] start 5",
    "real p1 in [-5, 5] start 0 decimals 8",
)
_REVERSE = {v: k for k, v in _ZH.items()}
_REVERSE["fastfit"] = "fast_fit"
_REVERSE["fastrefine"] = "fast_refine"
_REVERSE.update({v: k for k, v in _PREDICTION_ZH.items()})
_HEADS = (*_STATEMENTS, "row", "group")
_TYPES = tuple(word for word in _STATEMENTS if word in KINDS)
_ALIGN_METHODS = ("linear", "pchip", "previous", "nearest", "exact")
_ALIGN_ZH = {"linear": "线性", "pchip": "保形", "previous": "前值", "nearest": "最近", "exact": "精确"}
_ALIGN_WORDS = set(_ALIGN_METHODS) | set(_ALIGN_ZH.values())
_PREDICTION_WORDS = {
    "predict", "预测入口", "预测", "python", "py", "from", "来自", "align", "对齐",
    "on", "选表", "with", "工况", "table", "表格", "tablefile", "文件表",
    *_ALIGN_WORDS,
}
_NON_NAMES = RESERVED | CONSTANTS | HEADS | _PREDICTION_WORDS
_LOOPS = tuple(LOOP_WORDS)
_RELATIONS = {*COMPARISON_OPS, "≤", "≥"}
_VALUE_END = {"id", "quoted", "number", "]", ")"}
_COMMENT = re.compile(r"#[^\r\n]*")
_TABLE_REF_PREFIX = re.compile(r"(?:table|表格)\s*\[\s*[\"`]?$", re.I)


@dataclass(frozen=True, slots=True)
class _Piece:
    kind: str
    raw: str
    start: int
    end: int

    @property
    def word(self):
        if self.kind != "id":
            return ""
        if self.raw.casefold() in ("question", "问题"):
            return "model"
        if self.raw.isascii():
            return self.raw.lower()
        return _CHINESE.get(self.raw) or _REVERSE.get(self.raw) or self.raw


def _phrase(first, second):
    return (PHRASE_KEYWORDS.get((first.word, second.word))
            or PHRASE_KEYWORDS.get((first.raw, second.word)))


def _scan(text, start, stop):
    """Reuse token predicates but tolerate incomplete delimiters and illegal characters."""
    i = start
    while i < stop:
        ch = text[i]
        at = i
        i += 1
        if ch in " \t\ufeff":
            continue
        if ch in "\r\n":
            if ch == "\r" and i < stop and text[i] == "\n":
                i += 1
            kind = "newline"
        elif ch == "#":
            i = _COMMENT.match(text, at, stop).end()
            kind = "comment"
        elif ch in ('"', "`"):
            kind = "string" if ch == '"' else "quoted"
            while i < stop and text[i] not in "\r\n":
                if text[i] == ch:
                    i += 1
                    break
                if (ch == '"' and text[i] == "\\" and i+1 < stop and text[i+1] not in "\r\n"):
                    i += 1
                i += 1
        elif _name_start(ch):
            while i < stop and _name_part(text[i]):
                i += 1
            kind = "id"
        elif ch == "." and i < stop and text[i] == ".":
            i += 1
            kind = ".."
        elif number := _NUMBER.match(text, at, stop):
            i = number.end()
            kind = "number"
        else:
            kind = ch
        yield _Piece(kind, text[at:i], at, i)


def _lines(text, start, stop):
    depth, pieces = 0, []
    for token in _scan(text, start, stop):
        if token.kind == "newline":
            if not depth:
                yield start, pieces
                start, pieces = token.end, []
            continue
        pieces.append(token)
        if token.kind in ("(", "["):
            depth += 1
        elif token.kind in (")", "]"):
            depth = max(0, depth-1)
    yield start, pieces


def _basic_roles(tokens):
    """Identify syntax words and legal next keywords without treating every name as a keyword."""
    if not tokens:
        return {}, _HEADS
    head = tokens[0].word
    if head not in HEADS:
        return {}, ()
    marks = {0: head}
    if head == "fit":
        if len(tokens) < 4 or tokens[2].kind != "=":
            return marks, ()
        depth = 0
        for i in range(3, len(tokens)):
            t = tokens[i]
            if not depth and t.word == "weight" and tokens[i-1].kind in ("id", "quoted", "number", "]", ")"):
                marks[i] = "weight"
                return marks, ()
            if t.kind in ("(", "["):
                depth += 1
            elif t.kind in (")", "]"):
                depth = max(0, depth-1)
        suffix = not depth and tokens[-1].kind in ("id", "quoted", "number", "]", ")")
        return marks, ("weight",) if suffix else ()

    first = 1
    kind = head
    if head in ("row", "group"):
        if len(tokens) == 1:
            return marks, _TYPES
        kind = tokens[1].word
        if kind in KINDS:
            marks[1] = kind
        first = 2
    if (kind in ("real", "whole", "integer") and len(tokens) > first
            and tokens[first].word in _PARAM_METADATA):
        marks[first] = "metadata"
        if len(tokens) > first+1 and tokens[first+1].word == "as":
            marks[first+1] = "as"
        return marks, ()
    if kind not in KINDS or len(tokens) <= first:
        return marks, ()

    allowed = []
    if kind != "binary":
        allowed.append("in")
    if kind in ("real", "whole", "integer"):
        allowed.append("search")
    allowed.append("start")
    if kind in ("real", "whole", "integer"):
        allowed.append("decimals")
    if head == "group":
        allowed.append("by")
    depth = 0
    possible = ()
    for i in range(first, len(tokens)):
        token = tokens[i]
        if token.word in possible:
            marks[i] = token.word
            del allowed[:allowed.index(token.word)+1]
            possible = ()
            continue
        if token.kind == "[":
            depth += 1
        elif token.kind == "]":
            depth = max(0, depth-1)
        elif token.kind in ("<", ">", "≤", "≥") and "in" in allowed:
            allowed.remove("in")
        possible = ()
        if not depth and token.kind in ("]", "number", "id"):
            possible = allowed[:1] if kind == "choice" and "in" in allowed else allowed
    return marks, tuple(possible)


def _roles(tokens, scientific, extended=False):
    marks, choices = _basic_roles(tokens)
    if not scientific:
        return marks, choices
    if not tokens:
        return marks, (*_HEADS, *SCIENCE_HEADS) + (
            (*_EXTENDED, "paramNames", "param require") if extended else ()
        )
    head = tokens[0].word
    if extended and len(tokens) > 1 and _phrase(tokens[0], tokens[1]) == "parameter_require":
        marks[0] = marks[1] = "parameter_require"
        head = "require"
    if extended and head == "paramnames":
        marks[0] = "paramnames"
        if len(tokens) > 1 and tokens[1].word == "as":
            marks[1] = "as"
        return marks, ("as",) if len(tokens) == 1 else ()
    if extended and head == "let" and len(tokens) > 1 and tokens[1].word in _PARAM_METADATA:
        marks[1] = "metadata"
        if len(tokens) > 2 and tokens[2].word == "as":
            marks[2] = "as"
        return marks, ("as",) if len(tokens) == 2 else ()
    if extended:
        for i, token in enumerate(tokens):
            if token.word in _PARAM_METADATA:
                marks[i] = "metadata"
            elif token.word == "as":
                marks[i] = "as"
            elif token.word == "decimals" and i:
                marks[i] = "decimals"
    if extended and (head == "predict" or tokens[0].raw in ("预测入口", "预测")):
        marks[0] = "predict"
        if len(tokens) > 1 and tokens[1].word in ("python", "py"):
            marks[1] = "python"
        for i, token in enumerate(tokens[2:], 2):
            if token.word in ("from", "来自"):
                marks[i] = "from"
        return marks, ()
    if extended and head in ("table", "tablefile"):
        depth = 0
        for i, token in enumerate(tokens):
            word = _REVERSE.get(token.word, token.word)
            if not depth and word in ("fitrows", "fitwhere", "detect", "sheet", "range"):
                marks[i] = word
            depth += (token.kind in ("(", "[")) - (token.kind in (")", "]"))
    if extended and head == "table":
        open_index = next((i for i, tok in enumerate(tokens) if tok.kind == "["), len(tokens))
        with_index = next((i for i, tok in enumerate(tokens[:open_index])
                           if tok.word in ("with", "工况") or tok.raw in ("with", "工况")), None)
        if with_index is not None:
            marks[with_index] = "with"
        first_close = next((i for i, tok in enumerate(tokens[:open_index]) if tok.kind == ")"), None)
        if first_close is not None and with_index is None:
            if first_close + 1 == len(tokens):
                return marks, ("from",)
            if tokens[first_close + 1].word in ("from", "来自"):
                marks[first_close + 1] = "from"
        return marks, ()
    if extended and head == "fit":
        equal = next((i for i, token in enumerate(tokens) if token.kind == "="), None)
        if equal is not None:
            depth = 0
            for i in range(equal + 1, len(tokens)):
                token = tokens[i]
                if token.kind in ("(", "["):
                    depth += 1
                elif token.kind in (")", "]"):
                    depth = max(0, depth - 1)
                elif depth == 0:
                    if token.word in ("align", "对齐") or token.raw in ("align", "对齐"):
                        marks[i] = "align"
                        if (i + 2 < len(tokens)
                                and (tokens[i + 2].word in _ALIGN_WORDS
                                     or tokens[i + 2].raw in _ALIGN_WORDS)):
                            marks[i + 2] = "align"
                    elif token.word in ("on", "选表") or token.raw in ("on", "选表"):
                        marks[i] = "on"
                        if i + 1 < len(tokens) and tokens[i + 1].word in ("table", "表格"):
                            marks[i + 1] = "table"
                    elif token.word in ("weight", "权重") or token.raw in ("weight", "权重"):
                        marks[i] = "weight"
    if extended and head in _RESULT_HEADS:
        marks[0] = head
        _result_marks(tokens, head, marks)
        return marks, ()
    if extended and _REVERSE.get(head, head) in _EXTENDED:
        head = _REVERSE.get(head, head)
        marks[0] = head
        if head == "tune":
            options = ("seed", "max_fe", "max_rhs", "max_analysis", "patience", "min_delta", "eq_atol", "eq_rtol", "target", "rounding", "fast_fit", "fast_refine", "polish")
            if len(tokens) > 1 and _REVERSE.get(tokens[1].word,tokens[1].word) in options:
                marks[1] = _REVERSE.get(tokens[1].word, tokens[1].word)
            return marks, options if len(tokens) == 1 else ()
        if head == "timeline":
            for j, tok in enumerate(tokens):
                if j > 2 and _REVERSE.get(tok.word, tok.word) == "step":
                    marks[j] = "step"
            return marks, ("step",) if len(marks) == 1 and tokens[-1].kind == "number" else ()
        if head != "readout":
            return marks, ()
    if head in SCIENCE_HEADS:
        marks[0] = head
    if head == "permutation":
        if len(tokens) > 2 and tokens[2].word == "of":
            marks[2] = "of"
        return marks, ("of",) if len(tokens) == 2 else ()
    # A comma finishes the first argument only at its own nesting level.
    # In particular the comma in p[i,1:5] is not a second argument of sum.
    calls = []
    suffix = ()
    relation = False
    for i, token in enumerate(tokens):
        if token.word in suffix:
            marks[i] = LOOP_ALIASES.get(token.word, token.word)
            if marks[i] == "each":
                if calls:
                    calls[-1] = ""
                else:
                    relation = False
        suffix = ()
        if token.kind in ("(", "["):
            word = tokens[i-1].word if i and token.kind == "(" else ""
            calls.append(FUNCTION_OPS.get(word, word))
        elif token.kind in (")", "]") and calls:
            if calls.pop() == "derivative" and token.kind == ")":
                suffix = ("at",)
        elif token.kind == "," and calls and calls[-1] in LOOP_REDUCTIONS:
            calls[-1] = ""
        elif not calls and head == "require" and token.kind in _RELATIONS:
            relation = True
        if token.kind == "id" and i > 0 and (marks.get(i-1) == "each" or
                (calls and calls[-1] in ("integral", "rootof") and tokens[i-1].kind == ",")):
            suffix = ("in",)
        elif (not suffix and i not in marks and token.kind in _VALUE_END
              and (calls[-1] in LOOP_REDUCTIONS if calls else relation)):
            suffix = _LOOPS
    return marks, suffix or choices


def _highlight(text, scientific, extended=False, protected=None):
    tags = []
    functions = FUNCTIONS | P7_FUNCTIONS if scientific else FUNCTIONS
    if extended:
        functions = functions | {"drift_reading"}
    stop = min(_WINDOW, len(text))
    spans = protected
    if spans is None:
        spans = protected_ranges(text) if "```" in text else ()
    scan = masked_source(text, ranges=spans) if spans else text
    for _, pieces in _lines(scan, 0, stop):
        marked, _ = _roles(pieces, scientific, extended)
        for i, piece in enumerate(pieces):
            if piece.end == stop < len(text) and piece.kind in ("id", "number"):
                break
            if i in marked:
                style = "keyword"
            elif piece.kind in ("quoted", "string"):
                style = "string"
            elif piece.kind in ("comment", "number"):
                style = piece.kind
            elif piece.word in CONSTANTS:
                style = "number"
            elif (i+1 < len(pieces) and pieces[i+1].kind == "("
                  and (piece.kind == "√" or piece.word in functions
                       or (scientific and piece.word in FUNCTION_OPS))):
                style = "function"
            else:
                continue
            tags.append((style, piece.start, piece.end))
            if len(tags) >= _MAX_TAGS:
                return tags
    return tags


def highlight(text: str, *, phase: str = "P4", protected=None) -> list[tuple[str, int, int]]:
    """Highlight a bounded prefix. Never change the source to recover from a syntax error."""
    return _checked("highlight", text, lambda: _highlight(text, phase in ("P7", "P8", "P10"),
                                                         phase in ("P8", "P10"), protected))


def _cursor(text, cursor):
    """Return token range, suppression flag and the current physical line start."""
    cursor = min(len(text), max(0, cursor))
    lo = max(0, cursor-_WINDOW)
    line = max(text.rfind("\n", lo, cursor), text.rfind("\r", lo, cursor)) + 1
    if lo and line == 0:
        return cursor, cursor, True, cursor
    if "```" in text and in_fence(text, cursor):
        return cursor, cursor, True, line
    stop = min(len(text), cursor+MAX_NAME+1)
    for p in _scan(text, line, stop):
        if p.start > cursor or p.kind == "newline":
            break
        if p.start <= cursor <= p.end:
            table_ref = bool(_TABLE_REF_PREFIX.search(text[line:p.start]))
            if (p.kind in ("string", "quoted") and table_ref
                    and p.start < cursor < p.end and len(p.raw) >= 2
                    and p.raw[0] == p.raw[-1]):
                return p.start + 1, p.end - 1, False, line
            if p.kind == "number" and table_ref:
                return p.start, p.end, False, line
            if p.kind in ("comment", "string", "quoted", "number"):
                return cursor, cursor, True, line
            if p.kind in ("id", "√"):
                if p.end-p.start > MAX_NAME:
                    return cursor, cursor, True, line
                return p.start, p.end, False, line
    return cursor, cursor, False, line


def completion_span(text: str, cursor: int) -> tuple[int, int]:
    """Replace a whole identifier, even if the caret is in its middle."""
    return _checked("completion_span", text, lambda: _cursor(text, cursor)[:2])


def _strip_name(piece):
    if piece.kind in ("string", "quoted") and len(piece.raw) >= 2 and piece.raw[0] == piece.raw[-1]:
        return piece.raw[1:-1]
    return piece.raw


def _table_header(tokens):
    open_index = next((i for i, token in enumerate(tokens) if token.kind == "["), len(tokens))
    return tokens[:open_index]


def _table_header_columns(header):
    limit = next((i for i, token in enumerate(header)
                  if token.word in ("with", "工况") or token.raw in ("with", "工况")), len(header))
    first_open = False
    depth = 0
    columns = []
    for token in header[1:limit]:
        if token.kind == "(":
            first_open = True
            depth += 1
        elif token.kind == ")":
            if first_open and depth == 1:
                break
            depth = max(0, depth - 1)
        elif first_open and depth > 0 and token.kind in ("id", "quoted"):
            columns.append(_strip_name(token))
    return columns


def _table_catalog(lines):
    catalog = []
    for _, tokens in lines:
        if not tokens or tokens[0].word != "table":
            continue
        header = _table_header(tokens)
        name = ""
        if len(header) > 1 and header[1].kind in ("string", "quoted"):
            name = _strip_name(header[1])
        catalog.append((len(catalog) + 1, name, _table_header_columns(header)))
    return catalog


def _fit_responses(tokens, skip=None):
    responses = []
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
        elif depth == 0 and (token.word in ("weight", "权重") or token.raw in ("weight", "权重")):
            i += 2
            continue
        elif token.kind in ("id", "quoted"):
            name = _strip_name(token)
            if token.start != skip and name not in responses and token.word not in ("fit", "拟合"):
                responses.append(name)
        i += 1
    return responses


def _scope(lines, index, skip, scientific, extended=False):
    """Collect spellings only from this block. Later headers are valid sources of column names."""
    names, columns, observed = {}, {}, set()
    if scientific:
        names.update(dict.fromkeys(_active_indexes(lines[index][1], skip, extended)))
    rows = _block_rows(lines, index)
    if extended:
        for _, tokens in rows:
            if not tokens or tokens[0].word == "model":
                continue
            head = tokens[0].word
            if head in ("predict", "预测入口", "预测"):
                continue
            if head == "table":
                for column in _table_header_columns(_table_header(tokens)):
                    columns[column] = None
                continue
            if head == "fit":
                for response in _fit_responses(tokens, skip):
                    observed.add(response)
                    columns.setdefault(response, None)
                equal = next((i for i, token in enumerate(tokens) if token.kind == "="), None)
                if equal is None:
                    continue
                suffix = []
                depth = 0
                for i in range(equal + 1, len(tokens)):
                    token = tokens[i]
                    if token.kind in ("(", "["):
                        depth += 1
                    elif token.kind in (")", "]"):
                        depth = max(0, depth - 1)
                    elif depth == 0 and (
                            token.word in ("align", "对齐", "on", "选表", "weight", "权重")
                            or token.raw in ("align", "对齐", "on", "选表", "weight", "权重")):
                        suffix.append((i, token.word or token.raw))
                expr_stop = suffix[0][0] if suffix else len(tokens)
                marked, _ = _roles(tokens, scientific, extended=True)
                local = {tokens[i+1].raw for i, name in marked.items()
                         if name == "each" and i+1 < len(tokens)}
                for i in range(equal + 1, expr_stop):
                    token = tokens[i]
                    if (i in marked or token.kind != "id" or token.start == skip
                            or token.raw in local or len(token.raw) > MAX_NAME or token.word in _NON_NAMES
                            or (i + 1 < len(tokens) and tokens[i + 1].kind == "(")):
                        continue
                    names[token.raw] = None
                for position, word in suffix:
                    if position + 1 >= len(tokens):
                        continue
                    following = tokens[position + 1]
                    if word in ("align", "对齐", "weight", "权重") and following.kind in ("id", "quoted"):
                        columns.setdefault(_strip_name(following), None)
                continue
            if head not in HEADS and head not in SCIENCE_HEADS and head != "param":
                continue
            marked, _ = _roles(tokens, scientific, extended=True)
            local = {tokens[i+1].raw for i, name in marked.items()
                     if name == "each" and i+1 < len(tokens)}
            if scientific:
                local.update(tokens[i-1].raw for i, name in marked.items() if name == "in" and
                             i and head not in KINDS and head not in ("group", "row"))
                local.update(tokens[i-2].raw for i, name in marked.items()
                             if name == "at" and i >= 2 and tokens[i-1].kind == ")")
            for i, token in enumerate(tokens):
                if (i in marked or token.kind != "id" or token.start == skip or token.raw in local
                        or len(token.raw) > MAX_NAME or token.word in _NON_NAMES
                        or (i + 1 < len(tokens) and tokens[i + 1].kind == "(")):
                    continue
                names[token.raw] = None
        return names, columns, observed
    for _, tokens in rows:
        if not tokens or tokens[0].word == "model":
            continue
        head = tokens[0].word
        if head not in HEADS and not (scientific and head in SCIENCE_HEADS):
            continue
        if head == "table" and (len(tokens) < 2 or tokens[1].kind != "("):
            continue
        if head == "fit" and len(tokens) > 1 and tokens[1].start != skip:
            observed.add(tokens[1].raw)
        marked, _ = _roles(tokens, scientific)
        local = {tokens[i+1].raw for i, name in marked.items() if name == "each" and i+1 < len(tokens)}
        if scientific:
            local.update(tokens[i-1].raw for i, name in marked.items() if name == "in" and
                         i and head not in KINDS and head not in ("group", "row"))
            local.update(tokens[i-2].raw for i, name in marked.items()
                         if name == "at" and i >= 2 and tokens[i-1].kind == ")")
        for i, t in enumerate(tokens):
            if head == "table" and t.kind == ")":
                break
            if (i in marked or t.kind != "id" or t.start == skip or t.raw in local or len(t.raw) > MAX_NAME or
                    t.word in _NON_NAMES or (i+1 < len(tokens) and tokens[i+1].kind == "(")):
                continue
            if head == "table":
                columns[t.raw] = None
            else:
                names[t.raw] = None
    return names, columns, observed


def _localized(word, zh):
    if not zh:
        return word
    return _PREDICTION_ZH.get(word, _ZH.get(word, word))


def _matching(words, lower):
    normalized = normalize("NFC", lower).casefold()
    return list(dict.fromkeys(
        word for word in words
        if normalize("NFC", word).casefold().startswith(normalized)
    ))[:_MAX_CHOICES]


def _align_choices(zh):
    return [_ALIGN_ZH[name] for name in _ALIGN_METHODS] if zh else list(_ALIGN_METHODS)


def _condition_keys(tokens):
    header = _table_header(tokens)
    with_index = next((i for i, token in enumerate(header)
                       if token.word in ("with", "工况") or token.raw in ("with", "工况")), None)
    if with_index is None:
        return []
    depth = 0
    expect_name = True
    keys = []
    for token in header[with_index + 1:]:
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
            keys.append(_strip_name(token))
            expect_name = False
        elif token.kind == "=":
            expect_name = False
    return keys


def _given_names(lines, index):
    found = []
    for _, tokens in _block_rows(lines, index):
        if not tokens:
            continue
        head = tokens[0].word
        if head in ("given", "let") and len(tokens) > 1 and tokens[1].kind == "id":
            found.append(_strip_name(tokens[1]))
    return list(dict.fromkeys(name for name in found if name not in _NON_NAMES))


def _block_rows(lines, index):
    start = 0
    stop = len(lines)
    for i, (_, tokens) in enumerate(lines):
        if tokens and tokens[0].word == "model":
            if i <= index:
                start = i
            else:
                stop = i
                break
    return lines[start:stop]


def _condition_names(lines, index):
    found = []
    for _, tokens in _block_rows(lines, index):
        if tokens and tokens[0].word == "table":
            found.extend(_condition_keys(tokens))
    return list(dict.fromkeys(name for name in found if name not in _NON_NAMES))


def _active_indexes(tokens, pos, extended):
    """A postfix binder is visible to its preceding body, not later expressions."""
    if not any(t.word in LOOP_ALIASES and t.start >= pos for t in tokens):
        return
    marked, _ = _roles(tokens, True, extended)
    starts = [0]
    for i, token in enumerate(tokens[:-1]):
        if token.kind == "(":
            starts.append(token.end)
        elif token.kind == ")" and len(starts) > 1:
            starts.pop()
        elif (marked.get(i) == "each" and starts[-1] <= pos <= token.start
              and tokens[i+1].kind == "id"):
            yield tokens[i+1].raw


def _loop_suggest(lines, index, before, marked, prefix, functions, extended):
    """Suggest a local subscript or a literal integer bound, never a new global name."""
    binder = max((i for i, role in marked.items() if role == "each"), default=-1)
    tail = before[binder+1:]
    if not tail:
        if functions:
            return []
        indexes = []
        depth = 0
        for token in before[:binder]:
            if token.kind == "[":
                depth += 1
            elif token.kind == "]":
                depth = max(depth-1, 0)
            elif depth and token.kind == "id":
                indexes.append(token.raw)
        # A binder cannot shadow a declaration, another active index, or
        # the local index of the inner reduction just entered.
        others = lines.copy()
        others[index] = (lines[index][0], [])
        names, columns, _ = _scope(others, index, -1, True, extended)
        taken = names.keys() | columns.keys() | CONSTANTS
        taken.update(before[i+1].raw for i, role in marked.items() if role == "each" and i < binder)
        taken.update(_active_indexes(lines[index][1], before[binder].end, extended))
        free = [key for key in dict.fromkeys(indexes) if key not in taken]
        return [key for key in free or ("i", "j", "k")
                if key not in taken and key.startswith(prefix)][:_MAX_CHOICES]
    if len(tail) < 2 or marked.get(binder+2) != "in":
        return None
    bounds = tail[2:]
    if any(t.kind in (")", "]", ",") for t in bounds):
        return None
    if functions or (bounds and bounds[-1].kind != ".."):
        return []
    candidates = []
    for _, row in _block_rows(lines, index):
        if len(row) < 4 or row[0].word not in ("given", "let") or row[1].kind != "id":
            continue
        value = [tok for tok in row[3:] if tok.kind != "comment"]
        if value and value[0].kind in ("+", "-") and row[0].word == "given":
            value = value[1:]
        if len(value) == 1 and value[0].kind == "number":
            bound = float(value[0].raw)
            if bound.is_integer() and bound <= MAX_INDEX and row[1].raw.startswith(prefix):
                candidates.append(row[1].raw)
    return candidates[:_MAX_CHOICES]


def _result_option(scope, word):
    folded = word.casefold()
    alias = _RESULT_OPTION_ALIASES.get(scope, {}).get(folded)
    if alias is not None:
        return alias
    for option in _RESULT_OPTIONS.get(scope, ()):
        if option.casefold() == folded:
            return option
    return None


def _result_option_at(tokens, index, scope):
    token = tokens[index]
    if token.kind != "id":
        return None
    option = _result_option(scope, token.word)
    if option is None:
        return None
    following = tokens[index + 1] if index + 1 < len(tokens) else None
    if following is not None and following.kind == "=":
        return option, True
    boolean = (option in _BOOL_OPTIONS or
               scope in _OUTPUT_SCHEMAS and _OUTPUT_SCHEMAS[scope][option.casefold()][0] == "bool")
    if boolean and (index == 0 or tokens[index - 1].kind != "="):
        return option, False
    return None


def _result_walk(tokens, head):
    """Summarize the tolerant block structure used by highlight and completion."""
    empty = {
        "active": False, "closed": False, "depth": 0, "scope": None,
        "used": {}, "last": {}, "events": [], "stage": 0, "series_index": None,
    }
    if not tokens:
        return empty
    main_open = next((i for i in range(1, len(tokens)) if tokens[i].kind == "["), None)
    if main_open is None:
        return empty
    used, last, events = {}, {}, []
    if head != "chart":
        depth, closed = 0, False
        for i in range(main_open, len(tokens)):
            token = tokens[i]
            if token.kind == "[":
                depth += 1
                continue
            if token.kind == "]":
                depth = max(0, depth - 1)
                if depth == 0:
                    closed = True
                    break
                continue
            if depth != 1:
                continue
            recognized = _result_option_at(tokens, i, head)
            if recognized is None:
                continue
            option, assigned = recognized
            events.append((i, option))
            if assigned:
                used.setdefault(head, []).append(option)
                last[head] = (option, i + 1)
            else:
                used.setdefault(head, []).append(option)
        scope = head if depth else None
        return {
            "active": not closed and depth > 0, "closed": closed, "depth": depth,
            "scope": scope, "used": used, "last": last, "events": events,
            "stage": 0, "series_index": None,
        }

    chart_depth, series_depth = 0, 0
    stage, series_args, series_index = 0, 0, None
    closed = False
    for i in range(main_open, len(tokens)):
        token = tokens[i]
        if series_depth:
            if token.kind == "[":
                series_depth += 1
                continue
            if token.kind == "]":
                series_depth = max(0, series_depth - 1)
                if series_depth == 0:
                    stage = 0
                continue
            if series_depth != 1:
                continue
            recognized = _result_option_at(tokens, i, "series")
            if recognized is None:
                continue
            option, assigned = recognized
            events.append((i, option))
            used.setdefault("series", []).append(option)
            if assigned:
                last["series"] = (option, i + 1)
            continue
        if chart_depth == 0:
            if token.kind == "[":
                chart_depth = 1
            continue
        if chart_depth == 1:
            if stage == 1:
                if token.kind == "id" and token.word in _RESULT_SERIES_SOURCES:
                    events.append((i, token.word))
                    stage = 2
                    continue
                stage = 0
            elif stage == 2:
                if token.kind == "(":
                    stage = 3
                    series_args = 1
                    continue
                stage = 0
            elif stage == 3:
                if token.kind == "(":
                    series_args += 1
                elif token.kind == ")":
                    series_args -= 1
                    if series_args == 0:
                        stage = 4
                continue
            elif stage == 4:
                if token.kind == "[":
                    series_depth = 1
                    used["series"] = []
                    last.pop("series", None)
                    stage = 0
                    continue
                stage = 0
        if token.kind == "[":
            chart_depth += 1
            continue
        if token.kind == "]":
            chart_depth = max(0, chart_depth - 1)
            if chart_depth == 0:
                closed = True
                break
            continue
        if chart_depth != 1 or token.kind != "id":
            continue
        if token.word == "series":
            series_index = i
            events.append((i, "series"))
            stage = 1
            continue
        recognized = _result_option_at(tokens, i, "chart")
        if recognized is None:
            continue
        option, assigned = recognized
        events.append((i, option))
        used.setdefault("chart", []).append(option)
        if assigned:
            last["chart"] = (option, i + 1)
    scope = "series" if series_depth else ("chart" if chart_depth else None)
    depth = series_depth if series_depth else chart_depth
    return {
        "active": not closed and scope is not None, "closed": closed, "depth": depth,
        "scope": scope, "used": used, "last": last, "events": events,
        "stage": stage, "series_index": series_index,
    }


def _result_marks(tokens, head, marks):
    for index, role in _result_walk(tokens, head)["events"]:
        marks[index] = role


def _result_table_names(lines):
    return list(dict.fromkeys(
        f'"{name}"' for _, name, _ in _table_catalog(lines) if name
    ))


def _result_style_names(lines):
    names = []
    for _, tokens in lines:
        if (len(tokens) > 1 and tokens[0].word == "style"
                and tokens[1].kind in ("string", "quoted")):
            name = _strip_name(tokens[1])
            if name:
                names.append(f'"{name}"')
    return list(dict.fromkeys(names))


def _result_columns(lines, selected=None):
    columns = []
    for table_id, name, table_columns in _table_catalog(lines):
        if selected and selected not in (str(table_id), name):
            continue
        columns.extend(table_columns)
    return list(dict.fromkeys(columns))


def _result_choice_values(scope, option, before, equal_index, lines):
    if scope == "plotview" and option == "actions":
        # A sequence can repeat an action, for example zoom_in twice.
        return _RESULT_VALUES[scope, option]
    if scope == "chart":
        if option == "tables":
            choices = _result_table_names(lines)
        elif option == "style":
            choices = _result_style_names(lines)
        elif option in ("x", "y"):
            choices = _result_columns(lines)
        else:
            choices = _RESULT_VALUES.get((scope, option), ())
    elif scope == "historyplot" and option == "style":
        choices = _result_style_names(lines)
    else:
        choices = _RESULT_VALUES.get((scope, option), ())
    seen = set()
    for token in before[equal_index + 1:]:
        if token.kind not in ("id", "quoted", "string", "number"):
            continue
        value = _strip_name(token)
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1]
        seen.add(value.casefold())
    remaining = []
    for value in choices:
        plain = value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value
        if plain.casefold() not in seen:
            remaining.append(value)
    return remaining


def _series_suggest(before, lower, lines):
    if len(before) == 1:
        return _matching(_RESULT_SERIES_SOURCES, lower)
    if len(before) < 2 or before[1].word not in _RESULT_SERIES_SOURCES:
        return []
    open_index = next((i for i in range(2, len(before)) if before[i].kind == "("), None)
    if open_index is None:
        return []
    args = [[]]
    depth = 0
    closed = False
    for token in before[open_index:]:
        if token.kind == "(":
            depth += 1
            if depth == 1:
                continue
        elif token.kind == ")":
            depth -= 1
            if depth == 0:
                closed = True
                break
        if depth == 1 and token.kind == ",":
            args.append([])
        elif depth >= 1:
            args[-1].append(token)
    if closed:
        return []
    if len(args) == 1:
        return _matching(_result_table_names(lines), lower)
    if len(args) in (2, 3):
        selected = ""
        if len(args[0]) == 1 and args[0][0].kind in ("id", "quoted", "string"):
            selected = _strip_name(args[0][0])
        return _matching(_result_columns(lines, selected or None), lower)
    return []


def _result_suggest(head, before, lines, line, lower, functions):
    if functions or not before or head not in _RESULT_HEADS:
        return []
    info = _result_walk(before, head)
    if head == "chart":
        if info["stage"] == 1:
            return _matching(_RESULT_SERIES_SOURCES, lower)
        if info["stage"] == 3 and info["series_index"] is not None:
            return _series_suggest(before[info["series_index"]:], lower, lines)
        if info["stage"] == 2:
            return []
    if not info["active"] or info["closed"]:
        return []
    scope, depth = info["scope"], info["depth"]
    last = info["last"].get(scope)
    line_tokens = [token for token in before if token.start >= line]
    if last is not None:
        option, equal_index = last
        if (depth > 1 or
                (line_tokens and any(token.kind == "=" for token in line_tokens)
                 and before[-1].kind in ("=", "/"))):
            choices = _result_choice_values(scope, option, before, equal_index, lines)
            return _matching(choices, lower)
    used = set(info["used"].get(scope, ()))
    remaining = [option for option in _RESULT_OPTIONS[scope] if option not in used]
    if scope == "saveplot" and before[1].kind == "string":
        filename = _strip_name(before[1]).casefold()
        if filename.endswith(".png"):
            remaining = [name for name in remaining if name != "selected"]
        elif filename.endswith(".tsv"):
            remaining = [name for name in remaining if name not in ("width", "height")]
    if scope == "chart":
        remaining.append("series")
        if not lower.isascii():
            remaining.append("系列")
    return _matching(remaining, lower)


def _prediction_suggest(masked, line, begin, prefix, lower, chinese, functions,
                        lines, index, before, scientific):
    """Contextual predict/align/with/on completion. ``None`` delegates to normal DSL."""
    zh = (not prefix.isascii()) if prefix else chinese
    head = before[0].word if before else ""

    if head in ("predict", "预测入口", "预测") or (before and before[0].raw in ("预测入口", "预测")):
        if functions:
            return []
        if len(before) == 1:
            return _matching(["python"], lower)
        if len(before) == 2:
            return []
        if any(token.word in ("from", "来自") or token.raw in ("from", "来自")
               for token in before[2:]):
            return []
        return _matching([_localized("from", zh)], lower)

    same_line = masked[line:begin]
    if _TABLE_REF_PREFIX.search(same_line):
        if functions:
            return []
        catalog = _table_catalog(lines)
        quoted = same_line.endswith(('"', "`"))
        if quoted:
            candidates = [name for _, name, _ in catalog if name]
        else:
            candidates = [f'"{name}"' for _, name, _ in catalog if name]
            candidates.extend(str(table_id) for table_id, _, _ in catalog)
        return _matching(candidates, lower)

    if head == "table":
        if functions:
            return []
        if any(token.kind == "[" for token in before):
            return None
        with_index = next((i for i, token in enumerate(before)
                           if token.word in ("with", "工况") or token.raw in ("with", "工况")), None)
        if with_index is None:
            depth = 0
            closing = False
            invalid = False
            for token in before[1:]:
                if token.kind == "(":
                    depth += 1
                elif token.kind == ")":
                    if depth == 0:
                        invalid = True
                        break
                    depth -= 1
                    closing = True
                elif token.kind in ("[", "]", "="):
                    invalid = True
                    break
            ready = len(before) >= 2 and not invalid and depth == 0 and (
                closing or before[1].kind in ("string", "quoted") or len(before) > 2)
            return _matching([_localized("with", zh)], lower) if ready else None
        after_with = before[with_index + 1:]
        if not after_with or after_with[0].kind != "(":
            return []
        depth = 0
        closed = False
        used = []
        expect_name = True
        for token in after_with:
            if token.kind == "(":
                depth += 1
            elif token.kind == ")":
                depth -= 1
                if depth == 0:
                    closed = True
            elif depth == 1:
                if token.kind == ",":
                    expect_name = True
                elif token.kind in ("id", "quoted") and expect_name:
                    used.append(_strip_name(token))
                    expect_name = False
                elif token.kind == "=":
                    expect_name = False
        if closed or depth <= 0:
            return []
        last = before[-1]
        if last.kind in ("(", ","):
            available = [
                name for name in (*_given_names(lines, index), *_condition_names(lines, index))
                if name not in used
            ]
            return _matching(available, lower)
        if last.kind == "=":
            return _matching(_given_names(lines, index), lower)
        return []

    if head != "fit":
        return None
    equal = None
    depth = 0
    for i, token in enumerate(before):
        if token.kind in ("(", "["):
            depth += 1
        elif token.kind in (")", "]"):
            depth = max(0, depth - 1)
        elif token.kind == "=" and depth == 0:
            equal = i
            break
    if equal is None:
        return None
    suffix_words = ("align", "对齐", "on", "选表", "weight", "权重")
    suffixes = []
    depth = 0
    for i in range(equal + 1, len(before)):
        token = before[i]
        if token.kind in ("(", "["):
            depth += 1
        elif token.kind in (")", "]"):
            depth = max(0, depth - 1)
        elif depth == 0 and (token.word in suffix_words or token.raw in suffix_words):
            suffixes.append((i, token.word or token.raw))
    if functions:
        return [] if suffixes else None
    if suffixes and suffixes[-1][0] == len(before) - 1:
        last_word = suffixes[-1][1]
        if last_word in ("on", "选表"):
            return _matching([_localized("table", zh)], lower)
        if last_word in ("weight", "权重"):
            return None
    if depth > 0:
        return None
    align = next(((i, word) for i, word in suffixes if word in ("align", "对齐")), None)
    if align is not None:
        ai, _ = align
        if len(before) == ai + 1:
            names, columns, observed = _scope(lines, index, begin, scientific, extended=True)
            axis = [name for name in columns if name not in observed]
            return _matching(axis, lower)
        if len(before) == ai + 2:
            return _matching(_align_choices(zh), lower)
        after_align = before[ai + 2:]
        if after_align and (after_align[0].word in _ALIGN_WORDS or after_align[0].raw in _ALIGN_WORDS):
            used = {word for _, word in suffixes}
            allowed = []
            if not any(word in ("on", "选表") for word in used):
                allowed.append(_localized("on", zh))
            if not any(word in ("weight", "权重") for word in used):
                allowed.append(_localized("weight", zh))
            return _matching(allowed, lower)
        return []
    # At the end of a complete right side, offer the legal suffix clauses.
    rhs = before[equal + 1:]
    if not rhs:
        return None
    last = rhs[-1]
    if last.kind in ("=", "+", "-", "*", "/", "^", ",", "(", "[", "..", "<", ">", "<=", ">="):
        return None
    used = {word for _, word in suffixes}
    allowed = []
    if not any(word in ("align", "对齐") for word in used):
        allowed.append(_localized("align", zh))
    if not any(word in ("on", "选表") for word in used):
        allowed.append(_localized("on", zh))
    if not any(word in ("weight", "权重") for word in used):
        allowed.append(_localized("weight", zh))
    return _matching(allowed, lower)


def _suggest(text, cursor, functions, chinese, scientific, extended=False):
    begin, end, blocked, line = _cursor(text, cursor)
    if blocked:
        return []
    prefix = text[begin:min(end, max(0, cursor))]
    lower = prefix.lower() if prefix.isascii() else prefix
    # If the whole document will not fit, never guess a scope across a truncated boundary.
    full = len(text) <= _WINDOW
    masked = masked_source(text) if "```" in text else text
    lines = list(_lines(masked, 0 if full else line, len(masked) if full else min(len(masked), line+_WINDOW)))
    index = max(i for i, (offset, _) in enumerate(lines) if offset <= begin)
    before = [t for t in lines[index][1] if t.end <= begin and t.kind != "comment"]
    marked, keywords = _roles(before, scientific, extended)
    head = before[0].word if before else ""
    zh = (not prefix.isascii()) if prefix else chinese
    if scientific and "each" in marked.values():
        options = _loop_suggest(lines, index, before, marked, prefix, functions, extended)
        if options is not None:
            return options
    if extended and len(before) > 1 and _phrase(before[0], before[1]) == "parameter_require":
        head = "require"
    if extended and head == "paramnames":
        if functions or len(before) != 1:
            return []
        return ["as"] if "as".startswith(lower) else []
    if (extended and len(before) >= 2 and before[0].word in ("real", "whole", "integer")
            and before[1].word in _PARAM_METADATA):
        if functions or len(before) != 2:
            return []
        return ["as"] if "as".startswith(lower) else []
    if extended and len(before) == 2 and before[0].word == "let" and before[1].word in _PARAM_METADATA:
        return ["as"] if "as".startswith(lower) else []
    if extended and not functions and head in ("table", "tablefile") and len(before) > 1:
        last = before[-1]
        if head == "tablefile" and _REVERSE.get(last.word, last.word) == "detect":
            return _matching(("block", "last", "column"), lower)
        if _REVERSE.get(last.word, last.word) == "fitrows":
            return _matching(("source",), lower)
        if last.kind in ("string", ")", "]") or last.word in ("block", "last"):
            choices = (["sheet", "range", "detect"] if head == "tablefile" else ["with", "from"])
            choices += ["fitRows", "fitWhere"]
            used = set(marked.values())
            if used.intersection({"fitrows", "fitwhere"}):
                choices = ["fitRows", "fitWhere"]
            items = [_localized(s.lower(), True) if zh else s for s in choices if s.lower() not in used]
            if lower or head == "tablefile":
                return _matching(items, lower)
    if extended and head in _RESULT_HEADS:
        return _result_suggest(head, before, lines, line, lower, functions)
    if extended:
        contextual = _prediction_suggest(
            masked, line, begin, prefix, lower, chinese, functions,
            lines, index, before, scientific,
        )
        if contextual is not None:
            return contextual
    if extended and _REVERSE.get(head, head) in _EXTENDED and head != "readout":
        head = _REVERSE.get(head, head)
        if functions:
            if head not in {"flow","initial","boundary"} or not any(t.kind == "=" for t in before):
                return []
            return sorted(f for f in FUNCTIONS if f.startswith(lower))
        if head == "using" and len(before) == 1:
            from ..strategy import METHODS
            return [word for word in METHODS if word.startswith(lower)]
        if head == "tune" and len(before) == 2 and _REVERSE.get(before[1].word, before[1].word) == "polish":
            return [word for word in ("on", "off") if word.startswith(lower)]
        if head == "tune" and len(before) == 2 and _REVERSE.get(before[1].word, before[1].word) == "fast_refine":
            return [] if functions else [word for word in ("local", "population", "hybrid") if word.startswith(lower)]
        if head == "tune" and len(before) == 2 and _REVERSE.get(before[1].word, before[1].word) == "rounding":
            if functions:
                return []
            return [word for word in ("round", "trunc", "floor") if word.startswith(lower)]
        if head == "toolbox" and len(before) == 1:
            return ["calibration"] if "calibration".startswith(lower) else []
        if head == "missing" and len(before) == 1:
            return [name for name in ("mask_response","drop_row","error") if name.startswith(lower)]
        if head in ("loss", "error") and len(before) in (1, 2):
            return [name for name in ("sse", "mse", "rmse", "mae", "std_sse", "range_sse", "rms_sse")
                    if name.startswith(lower)]
        if head == "tablefile" and before[-1].kind == "string":
            return [name for name in ("sheet", "range", "工作表", "区域") if name.startswith(lower)]
    if functions:
        if keywords == _LOOPS or keywords == ("in",):
            return []
        if head in KINDS or head in ("model", "table", "given", "group", "row", "permutation") or "weight" in marked.values():
            return []
        if head in ("fit", "let", "readout") and not any(t.kind == "=" for t in before):
            return []
        if prefix == "√":
            return ["sqrt"]
        eligible = FUNCTIONS
        if scientific:
            eligible = FUNCTIONS | (P7_FUNCTIONS - PREDICATES - CALCULUS - {"sample_at", "rateof"})
            if extended and head in {"fit", "solve", "minimize", "maximize", "require", "let"}:
                eligible |= {"integral", "rootof"}
                if head in {"require","solve"}:
                    eligible |= {"sample_at"}
            if head == "require" and len(before) == 1:
                eligible |= PREDICATES
            if head == "show" or head not in HEADS:
                eligible |= CALCULUS
        if extended and full:
            for _, row in reversed(lines[:index]):
                if not row or _REVERSE.get(row[0].word, row[0].word) not in {"model", "toolbox"}:
                    continue
                if (len(row) >= 2 and row[0].word != "model" and row[1].word == "calibration" and
                        [p.raw for p in row[2:] if p.kind != "comment"] in ([], ["(", "1", ")"])):
                    eligible = eligible | {"drift_reading"}
                break
        if zh:
            eligible = {FUNCTION_WORDS.get(key, key) for key in eligible}
        return _matching(sorted(eligible), lower)
    # In the original scientific profile keep the single canonical Chinese
    # choice on an empty prefix. Both aliases remain available when typed.
    if not extended and zh and not prefix and keywords == _LOOPS:
        keywords = ("each",)
    if extended:
        keywords = tuple("question" if key == "model" else key for key in keywords)
    camel = {"groupplot": "groupPlot", "slotplot": "slotPlot", **_RESULT_CAMEL}
    options = [_localized(key, zh) if zh else camel.get(key, key) for key in keywords]
    if extended and not before and not functions and not zh and lower:
        options.extend(snippet for snippet in _PARAM_SNIPPETS
                       if snippet.casefold().startswith(lower))
    if extended and not keywords and len(before) > 1 and _phrase(before[0], before[1]) == "parameter_require":
        names, columns, observed = _scope(lines, index, begin, scientific, extended=extended)
        if functions:
            return []
        user_prefix = normalize("NFC", prefix)
        return [name for name in chain(names, columns)
                if normalize("NFC", name).startswith(user_prefix)][:_MAX_CHOICES]
    if keywords or not before or not full:
        return [word for word in options if word.casefold().startswith(lower)]
    if head not in {"fit", "solve", "minimize", "maximize", "require", "let", "group", "readout"} and not (
            scientific and head == "show"):
        return []
    names, columns, observed = _scope(lines, index, begin, scientific, extended=extended)
    column_only = (head == "fit" and len(before) == 1) or marked.get(len(before)-1) in ("weight", "by")
    if column_only:
        candidates = (key for key in columns if key not in observed)
    elif head == "group" or (head in ("let", "fit", "readout") and not any(t.kind == "=" for t in before)):
        return []
    else:
        candidates = (key for key in chain(columns, names) if key not in observed)
    user_prefix = normalize("NFC", prefix)
    matches = dict.fromkeys(s for s in candidates if normalize("NFC", s).startswith(user_prefix))
    if not column_only and "pi".startswith(lower):
        matches["pi"] = None
    if scientific and head == "show" and "i".startswith(prefix):
        matches["i"] = None
    return list(matches)[:_MAX_CHOICES]


def suggest(text: str, cursor: int, *, functions: bool = False,
            chinese: bool = False, phase: str = "P4") -> list[str]:
    """Return insertable spellings matching the complete typed prefix at the caret."""
    return _checked("suggest", text, lambda: _suggest(text, cursor, functions, chinese,
                                                     phase in ("P7", "P8", "P10"), phase in ("P8", "P10")))
