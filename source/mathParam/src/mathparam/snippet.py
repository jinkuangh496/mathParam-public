"""Localized multi-line editor snippets and safe statement-start detection.

Public API: ``catalog(language)`` returns insertable choices for manuals,
``snippet_suggestions(source, cursor, language)`` returns contextual offers, and
``popup_header(language)`` localizes the completion panel heading.
"""
from dataclasses import dataclass, replace as updated
from functools import lru_cache
import re
from time import perf_counter

from .logging_api import get_logger
from .catalog import OUTPUT_NAMES, OUTPUT_ZH, public_index
from .prediction_editor import in_fence, masked_source
from .snippet_i18n import POPUP_HEADER, TEXT

log = get_logger(__name__)

DEFAULT_LANGUAGE = "en_US"
_MAX_CONTEXT = 131_072
_BLOCK_HEADER = re.compile(
    r'^[ \t]*(?:question|model|问题|模型)(?:[ \t]+["“]|[ \t]*$)',
    re.IGNORECASE,
)
_ALLOWED_PREFIX = re.compile(r"^[ \t\ufeff]*$")
_PAIRS = {"[": "]", "(": ")"}


@dataclass(frozen=True, slots=True)
class SnippetLine:
    code: str
    comment: str = ""


@dataclass(frozen=True, slots=True)
class SnippetChoice:
    """A renderable, directly insertable block with localized line comments."""
    id: str
    trigger: str
    title: str
    summary: str
    language: str
    lines: tuple[SnippetLine, ...]
    indent: str = ""
    replace: tuple[int, int] | None = None

    def _render(self, continuation_indent: str) -> str:
        commented = [line for line in self.lines if line.comment]
        width = min(max((len(line.code) for line in commented), default=0) + 2, 48)
        rendered = []
        for index, line in enumerate(self.lines):
            row = line.code
            if line.comment:
                row = row + " " * max(2, width - len(row)) + "# " + line.comment
            if index and continuation_indent:
                row = continuation_indent + row
            rendered.append(row.rstrip())
        return "\n".join(rendered)

    @property
    def text(self) -> str:
        """Text to insert at the caret, including continuation indentation."""
        return self._render(self.indent)

    @property
    def code_lines(self) -> tuple[str, ...]:
        """Code lines without the localized comments, for tooling and manuals."""
        return tuple(line.code for line in self.lines)

    @property
    def comments(self) -> tuple[str, ...]:
        """Per-line localized comments; empty strings mark uncommented lines."""
        return tuple(line.comment for line in self.lines)


@dataclass(frozen=True, slots=True)
class _Template:
    id: str
    triggers: tuple[str, ...]
    code: tuple[tuple[str, int | None], ...]


def _template(template_id, triggers, code):
    return _Template(template_id, tuple(triggers), tuple(code))


_SAVE_OPTIONS = (
    ('  path = "results"', 2),
    ("  onExists = number", 3),
)

_OUTPUT_LINES = {
    "plotview": (
        ("plotView [", 0),
        ("  panel = 1 mode = point_line", 1),
        ("  xcolumn = 1 ycolumn = 2", 2),
        ("  xscale = linear yscale = linear", 3),
        ("  legend = true grid = true", 4),
        ("  tool = zoom actions = [zoom_in, back, forward]", 5),
        ("  select = [0, 0, 1, 1] pan = [0.1, 0]", 6),
        ("]", None),
    ),
    "saveresult": (
        ('saveResult "result.xlsx" [', 0),
        ("  scope = question", 1),
        *_SAVE_OPTIONS,
        ("]", None),
    ),
    "saveplot": (
        ('savePlot "plot.png" [', 0),
        ("  width = 1200 height = 800", 1),
        *_SAVE_OPTIONS,
        ("]", None),
    ),
    "savetable": (
        ('saveTable "fit.csv" [', 0),
        ("  view = output_fit_rows table = 1", 1),
        *_SAVE_OPTIONS,
        ("]", None),
    ),
    "copyplot": (
        ("copyPlot [", 0),
        ("  what = image", 1),
        ("]", None),
    ),
}


_TEMPLATES = (
    _template("sensitivity", ("sensitivity", "参数敏感性"), (
        ('sensitivity "SALib Morris" [', 0),
        ("  method = salibmorris", 1),
        ("  range = 10%", 2),
        ("  samples = 256", 3),
        ("  levels = 4", 4),
        ("  sampling = continuous", 5),
        ("  metric = mre", 6),
        ("  penalty = false", 7),
        ("  run = manual", 8),
        ("  plots = [ranking, sampleError]", 9),
        ("  seed = 23", 10),
        ("]", None),
    )),
    _template("chart", ("chart", "图表"), (
        ('chart "Curve" [', 0),
        ("  x = x", 1),
        ("  y = y", 2),
        ("  legend = right", 3),
        ("  grid = on", 4),
        ('  xlabel = "X"', 5),
        ('  ylabel = "Y"', 6),
        ("]", None),
    )),
    _template("historyplot", ("historyPlot", "historyplot", "优化过程图"), (
        ('historyPlot "Optimization history" [', 0),
        ("  x = generation", 1),
        ("  y = bestObjective", 2),
        ("  legend = none", 3),
        ("  grid = on", 4),
        ("]", None),
    )),
    *(_template(key, (OUTPUT_NAMES[key], OUTPUT_ZH[key]), code) for key, code in _OUTPUT_LINES.items()),
    _template("curvereport", ("curveReport", "curvereport", "曲线评价"), (
        ('curveReport "Curve evaluation" [', 0),
        ("  metrics = [mre, r]", 1),
        ("  include = all", 2),
        ("  excelReference = true", 3),
        ("  initialState = true", 4),
        ("]", None),
    )),
    _template("style", ("style", "图样"), (
        ('style "Triaxial" [', 0),
        ('  colors = ["#C00000", "#0070C0"]', 1),
        ("  observed = dotted", 2),
        ("  predicted = solid", 3),
        ("  markerSize = 3", 4),
        ("  lineWidth = 0.75", 5),
        ("]", None),
    )),
    _template("groupplot", ("groupPlot", "groupplot", "分表图"), (
        ("groupPlot(1, 2, 3)", 0),
    )),
    _template("slotplot", ("slotPlot", "slotplot", "跨表图"), (
        ("slotPlot(1, 2, 3)", 0),
    )),
    _template("predict", ("predict", "预测", "预测入口"), (
        ('predict python signal from "models/signal.py"', 0),
        ("real p1 in [-5, 5] start 0", 1),
        ("fit y = signal(x, p1) align x linear", 2),
        ("loss rmse", 3),
    )),
    _template("predict_soil", ("predict soil", "predict", "predict soil.py",
                               "预测 soil", "预测", "预测入口"), (
        ('predict python simulate from "soil.py"', 0),
        ('given material = "CSUH-Sand"', 1),
        ("given nodes = 300", 2),
        ("real crit in [0.8, 1.8] start 1.65 decimals 2", 3),
        ("real nu in [0.05, 0.45] start 0.3 decimals 2", 3),
        ("real kap in [0.002, 0.1] start 0.02 decimals 3", 3),
        ("real lam in [0.02, 0.4] start 0.09 decimals 3", 3),
        ("real intercept in [0.17, 3] start 1.15 decimals 3", 3),
        ("real zref in [0.17, 1.5] start 0.75 decimals 3", 3),
        ("real chi in [0, 0.99] start 0.35 decimals 2", 3),
        ("real dilat in [0, 15] start 1.5 decimals 1", 3),
        ("param require lam >= 1.5*kap", 7),
        ("param require lam <= 15*kap", 7),
        ("param require intercept >= zref", 7),
        ("param require intercept - zref <= log(20001)*lam", 7),
        ("param require dilat*(lam-kap)*(1+chi) <= 1-chi", 7),
        ("fit q, ev = simulate() align axial linear", 4),
        ('table "CD_1" (axial,q,p,ev,voidr) with (path="CD", p_iso=1, e_iso=0.467, mid=0, used=1) [', 8),
        ("  0 0 800 0 0.410887406", None),
        ("  2 1286.7835 1228.92783 1.08008695 0.395648595", None),
        ("  4 2056.55833 1485.51944 1.7408205 0.386326389", None),
        ("  6 2529.22452 1643.07484 2.07076654 0.381671222", None),
        ("  8 2818.90107 1739.63369 2.20156117 0.379825857", None),
        ("  10 2995.30394 1798.43465 2.22060708 0.379557141", None),
        ("]", None),
        ("loss python score", 5),
        ("using mpde", 6),
        ("tune seed = 23", 9),
        ("tune max_fe = 512", 10),
    )),
    _template("predict_inline", ("predict inline", "predict", "predict python inline",
                                 "预测 inline", "预测", "预测入口"), (
        ("predict python decay", 0),
        ("```", None),
        ("import math", 1),
        ("def decay(x, k):", 2),
        ("    axis = [0.002 * i for i in range(41)]", 3),
        ("    values = [math.exp(k * v) for v in axis]", 4),
        ('    return {"axis": axis, "values": {"y": values}}', 5),
        ("```", None),
        ("real k in [-150, -20] start -70", 6),
        ("fit y = decay(x, k) align x linear", 7),
        ("loss sse", 8),
        ("table (x, y) [", 9),
        ("  0.000  1.0000000000", None),
        ("  0.030  0.0497870684", None),
        ("  0.060  0.0024787522", None),
        ("]", None),
    )),
    _template("fit", ("fit", "拟合"), (
        ("real a, b in [-5, 5] start 0", 0),
        ("fit y = a*x + b", 1),
        ("loss rmse", 2),
        ("table (x, y) [", 3),
        ("  0 0", None),
        ("  1 1", None),
        ("]", None),
    )),
    _template("loss", ("loss", "损失"), (
        ("loss rmse", 0),
    )),
    _template("loss_python", ("loss python", "loss", "loss python score",
                              "损失 python", "损失", "损失 python score"), (
        ("loss python score", 0),
    )),
    _template("real", ("real", "实数"), (
        ("real p1, p2 in [-5, 5] start 0 decimals 3", 0),
    )),
    _template("whole", ("whole", "整数"), (
        ("whole n in [0, 10] start 0", 0),
    )),
    _template("given_nodes", ("given nodes", "given", "已知 nodes", "已知"), (
        ("given nodes = 300", 0),
    )),
    _template("parameters", ("paramNames", "paramnames", "参数名列表"), (
        ("paramNames as [p1, p2]", 0),
        ("real paramUpper as [5, 5]", 1),
        ("real paramLower as [-5, -5]", 2),
        ("real paramStart as [0, 0]", 3),
        ("whole paramDecimals as [3, 3]", 4),
    )),
    _template("param_require", ("param require", "参数 约束", "参数 require", "param 约束"), (
        ("param require p1 + p2 <= 4", 0),
    )),
    _template("table", ("table", "表格"), (
        ('table "Data" (x, y) [', 0),
        ("  0 0", None),
        ("  1 1", None),
        ("]", None),
    )),
    _template("tablefile", ("tablefile", "文件表"), (
        ('tablefile "data.xlsx" sheet "Sheet1" range "A1:C20" name "Data"', 0),
    )),
    _template("require", ("require", "约束"), (
        ("require p1 + p2 <= 4", 0),
    )),
    _template("minimize", ("minimize", "最小化"), (
        ("minimize (p1 - 1)^2", 0),
    )),
    _template("maximize", ("maximize", "最大化"), (
        ("maximize -(p1 - 1)^2", 0),
    )),
    _template("solve", ("solve", "求解"), (
        ("solve x^2 = 2", 0),
    )),
    _template("using", ("using", "选用"), (
        ("using mpde", 0),
        ("tune seed = 23", 1),
        ("tune max_fe = 200000", 2),
    )),
    _template("chain", ("chain", "串联"), (
        ("chain de(96, 17), powell(260, 9)", 0),
    )),
    _template("tune", ("tune", "设置"), (
        ("tune seed = 23", 0),
        ("tune max_fe = 200000", 1),
        ("tune patience = 100", 2),
    )),
    _template("sweep", ("sweep", "扫描"), (
        ("sweep scale in [1, 2]", 0),
        ("sweep upper in [2, 3]", 1),
        ("show integral(scale*t, t in 0..upper)", 2),
    )),
    _template("ode", ("timeline", "时轴"), (
        ("given k = 0.5", 0),
        ("timeline t = 0..2 step 0.1", 1),
        ("flow q' = -k*q", 2),
        ("initial q(0) = 6", 3),
        ("observe q", 4),
    )),
)


def _normalized_trigger(value: str) -> str:
    return " ".join(value.split()).casefold()


_BY_TRIGGER = {}
for _item in _TEMPLATES:
    for _spelling in _item.triggers:
        _bucket = _BY_TRIGGER.setdefault(_normalized_trigger(_spelling), [])
        if _item not in _bucket:
            _bucket.append(_item)


def _resolved_language(language) -> str:
    if isinstance(language, str) and language in TEXT:
        return language
    log.debug("snippet language fallback requested=%r fallback=%s", language, DEFAULT_LANGUAGE)
    return DEFAULT_LANGUAGE


def _message(language: str, key: str) -> str:
    localized = TEXT[language]
    if key in localized:
        return localized[key]
    log.error("snippet localization missing language=%s key=%s", language, key)
    return TEXT[DEFAULT_LANGUAGE].get(key, key)


def popup_header(language="en_US") -> str:
    """Return the ten-language heading shown above snippet choices."""
    return POPUP_HEADER[_resolved_language(language)]


# These complete, tested examples share the same localized explanations as F1.
_REFERENCE = ("question","given","let","readout","row","group","integer","binary","choice",
              "permutation","toolbox","missing","flow","boundary","observe","show",
              "derivative","integral","rootof")
_EXTRA = {name:[name] for name in _REFERENCE}
_EXTRA.update({"show":["show","derivative","integral","rootof"],
               "show derivative":["derivative"], "show integral":["integral"], "show rootof":["rootof"],
               "series":["series"], "系列":["series"], "initial":["flow"]})
for _word, (_alias, _sample) in public_index()["statements"].items():
    if _word in _EXTRA:
        _EXTRA[_alias] = _EXTRA[_word]


@lru_cache(maxsize=10)
def _examples(language):
    from .help_index import all_index_rows
    from .keyword_help import lookup
    notes = {key.casefold():desc for group in all_index_rows(language) for key,_,desc in group}
    choices = []
    for name in _REFERENCE:
        entry = lookup(name,language)
        lines = []
        for raw in entry.example.splitlines():
            word = raw.partition(" ")[0].casefold()
            if name in {"integral","rootof","derivative","toolbox"} and word=="show":
                word = name if name!="toolbox" else "drift_reading"
            lines.append(SnippetLine(raw,notes.get(word,"")))
        choices.append(SnippetChoice(name,name,entry.title,notes[name],language,tuple(lines)))
    series = (SnippetLine('series observed("T", x, y) [marker=circle line=none]',notes["series"]),
              SnippetLine('series predicted("T", x, y) [marker=none line=solid]',notes["chart"]))
    choices.append(SnippetChoice("series","series","series",notes["series"],language,series))
    return tuple(choices)


@lru_cache(maxsize=10)
def catalog(language="en_US") -> tuple[SnippetChoice, ...]:
    """Return every localized snippet for manuals, previews, or offline help."""
    code = _resolved_language(language)
    started = perf_counter()
    log.debug("snippet catalog started language=%s", code)
    try:
        items = _localized_catalog(code)
    except Exception:
        log.exception("snippet catalog failed language=%s elapsed=%.6f", code, perf_counter()-started)
        raise
    log.debug("snippet catalog completed language=%s items=%d elapsed=%.6f",
              code, len(items), perf_counter()-started)
    return items


def _localized_catalog(code):
    choices = []
    for item in _TEMPLATES:
        lines = tuple(
            SnippetLine(source, _message(code, f"{item.id}.{note}") if note is not None else "")
            for source, note in item.code
        )
        choices.append(SnippetChoice(
            id=item.id,
            trigger=item.triggers[0],
            title=_message(code, f"{item.id}.title"),
            summary=_message(code, f"{item.id}.summary"),
            language=code,
            lines=lines,
        ))
    return (*choices,*_examples(code))


def _find_block_start(source: str, line_start: int) -> int | None:
    """Find the nearest question/model header without scanning the whole document."""
    floor = max(0, line_start - _MAX_CONTEXT)
    position = line_start
    while position > floor:
        cut = position - 1
        while cut > 0 and source[cut - 1] == "\r":
            cut -= 1
        previous = max(source.rfind("\n", 0, cut), source.rfind("\r", 0, cut)) + 1
        if previous < floor:
            return None
        line = source[previous:position].strip("\r\n")
        if _BLOCK_HEADER.match(line):
            return previous
        if previous == 0:
            return 0
        position = previous
    return 0 if floor == 0 else None


def _at_top_level(source: str, line_start: int) -> bool:
    if line_start == 0:
        return True
    block_start = _find_block_start(source, line_start)
    if block_start is None:
        return False
    prefix = source[block_start:line_start]
    if "```" in prefix:
        prefix = masked_source(prefix)
    stack = []
    index = 0
    length = len(prefix)
    while index < length:
        char = prefix[index]
        if char == "#":
            newline = prefix.find("\n", index)
            if newline < 0:
                break
            index = newline + 1
            continue
        if char in ('"', "`"):
            index += 1
            while index < length:
                current = prefix[index]
                if char == '"' and current == "\\" and index + 1 < length:
                    index += 2
                    continue
                if current == char:
                    index += 1
                    break
                if current in "\r\n":
                    break
                index += 1
            continue
        if char in _PAIRS:
            stack.append(char)
        elif char in (")", "]"):
            if not stack or _PAIRS[stack[-1]] != char:
                return False
            stack.pop()
        index += 1
    return not stack


def _chart_context(prefix):
    """Check structural tokens, excluding comments, strings and embedded modules."""
    from .language.editor import _scan
    level = 0
    chart = False
    for line in prefix.splitlines():
        raw = list(_scan(line,0,len(line)))
        if level == 0 and raw:
            chart = raw[0].word in {"chart","图表"}
        level += sum((t.kind=="[")-(t.kind=="]") for t in raw)
        if level < 0:
            return False
    return level == 1 and chart


def _local_example(choice, prefix, trigger):
    from .language.editor import _scan
    # In a blank question a complete example can run immediately. Inside an
    # existing problem, don't append another main task or unrelated sample table.
    standalone = {"given","let","readout","row","group","integer","binary","choice",
                  "permutation","missing","flow","boundary","observe","fit"}
    if choice.id in standalone and re.search(
            r"(?mi)^[ \t]*(?!(?:question|model|问题|模型)\b)[^\s#]",prefix):
        word = "initial" if trigger in ("initial","初态") else choice.id
        selected = tuple(line for line in choice.lines if line.code.split(" ",1)[0]==word)
        if selected:
            return updated(choice,lines=selected)
    if choice.id not in {"chart","series","sensitivity","historyplot","style"}:
        return choice
    lines = list(choice.lines)
    # Use actual names when the first table has a simple, unambiguous header.
    response = None
    axes = None
    tags = set()
    for line in prefix.splitlines():
        if not re.match(r'^\s*(?:table|fit|chart|historyplot|style|sensitivity|表格|拟合|图表|图样|优化过程图|参数敏感性)\b',line,re.I):
            continue
        parts = list(_scan(line,0,len(line)))
        if len(parts)<2:
            continue
        head = parts[0].word
        if head == choice.id and parts[1].kind=="string":
            tags.add(parts[1].raw)
        if head == "fit" and parts[1].kind=="id" and response is None:
            response = parts[1].raw
        if head=="table" and axes is None:
            named = parts[1].kind=="string"
            pos=2 if named else 1
            if len(parts)<=pos or parts[pos].kind!="(":
                continue
            columns=[]
            for p in parts[pos+1:]:
                if p.kind==")":
                    break
                if p.kind=="id":
                    columns.append(p.raw)
                elif p.kind!=",":
                    columns=[]
                    break
            if len(columns)>1:
                y = response if response in columns else columns[1]
                x = next((key for key in columns if key!=y),None)
                if x:
                    axes = parts[1].raw if named else '"1"',x,y
    if axes:
        name,x,y=axes
        if choice.id=="chart":
            lines[1]=updated(lines[1],code="  x = "+x)
            lines[2]=updated(lines[2],code="  y = "+y)
            lines[5]=updated(lines[5],code=f'  xlabel = "{x}"')
            lines[6]=updated(lines[6],code=f'  ylabel = "{y}"')
        elif choice.id=="series":
            lines=[updated(line,code=line.code.replace('"T", x, y',f"{name}, {x}, {y}")) for line in lines]
    if choice.id=="sensitivity" and response is None and re.search(
            r"(?mi)^\s*(minimize|maximize|最小化|最大化)\s",prefix):
        from .i18n import tr
        lines[6]=updated(lines[6],code="  metric = objective",comment=tr(choice.language,"target"))
        lines[7]=updated(lines[7],comment=tr(choice.language,"profile_penalty"))
    title = re.search(r'"([^"]+)"', lines[0].code)
    if choice.id!="series" and title and title[0] in tags:
        i=2
        while f'"{title[1]} {i}"' in tags:
            i+=1
        lines[0]=updated(lines[0],code=lines[0].code.replace(title[0],f'"{title[1]} {i}"',1))
    return updated(choice,lines=tuple(lines))


def is_trigger(line):
    """Cheap current-line check before asking Tk for a complete notebook."""
    if not line or line[-1].isspace():
        return False
    key = _normalized_trigger(line.lstrip(" \t\ufeff"))
    return key in _BY_TRIGGER or key in _EXTRA


def snippet_suggestions(source: str, cursor: int, *, language="en_US") -> tuple[SnippetChoice, ...]:
    """Return snippets only when the caret ends an exact trigger at statement start.

    Comments, strings, inline Python fences, nested blocks, partial prefixes,
    trailing text, and oversized ambiguous prefixes never produce an offer.
    """
    if not isinstance(source, str) or not isinstance(cursor, int):
        return ()
    started = perf_counter()
    cursor = min(len(source), max(0, cursor))
    before = source[:cursor]
    line_start = max(before.rfind("\n"), before.rfind("\r")) + 1
    next_break = [position for position in (
        source.find("\n", cursor), source.find("\r", cursor)
    ) if position >= 0]
    line_end = min(next_break) if next_break else len(source)
    if cursor != line_end:
        return ()
    raw = source[line_start:cursor]
    if not raw:
        return ()
    match = re.match(r"[ \t\ufeff]*", raw)
    leading = match.group(0) if match else ""
    typed = raw[len(leading):]
    if not typed or _ALLOWED_PREFIX.fullmatch(typed):
        return ()
    if typed != typed.rstrip(" \t"):
        return ()
    trigger = _normalized_trigger(typed)
    matched = _BY_TRIGGER.get(trigger, ())
    related = _EXTRA.get(trigger, ())
    if not matched and not related:
        return ()
    if "```" in source and in_fence(source, cursor):
        return ()
    start = _find_block_start(source,line_start)
    if start is None:
        return ()
    prefix = masked_source(source[start:line_start])
    if trigger in ("series","系列"):
        if not _chart_context(prefix):
            return ()
    elif not _at_top_level(source, line_start):
        return ()
    code = _resolved_language(language)
    indent = leading.replace("\ufeff", "")
    replace_span = (line_start + len(leading), cursor)
    ids = [*related, *(item.id for item in matched)]
    by_id = {item.id:item for item in catalog(code)}
    choices = [with_offer(_local_example(by_id[name],prefix,trigger),indent=indent,replace=replace_span)
               for name in ids]
    log.debug("snippet trigger matched ids=%s language=%s cursor=%d elapsed=%.6f",
              ",".join(ids), code, cursor, perf_counter() - started)
    return tuple(choices)


def with_offer(choice: SnippetChoice, *, indent: str = "", replace=None) -> SnippetChoice:
    """Return a copy bound to editor offsets; useful to custom hosts reusing the catalog."""
    return updated(choice, indent=indent, replace=replace)


__all__ = [
    "DEFAULT_LANGUAGE",
    "SnippetChoice",
    "SnippetLine",
    "catalog",
    "is_trigger",
    "popup_header",
    "snippet_suggestions",
    "with_offer",
]
