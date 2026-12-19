"""Tokens retain the original Unicode coordinates. No model is run here."""
from dataclasses import dataclass
import re
from typing import Iterator
from unicodedata import category

from ..model import Diagnostic, Span

MAX_CHARS = 2_000_000
MAX_TOKENS = 250_000
MAX_BLOCKS = 256
MAX_BOOK_BLOCKS = 4096  # Indexing or running one selected model does not prepare the entire file.
MAX_DEPTH = 64
MAX_NAME = 128

# Only the language's own spellings travel with the application.
_STATEMENTS = {
    "model": "模型", "table": "表格", "real": "实数", "fit": "拟合",
    "given": "已知", "let": "定义", "whole": "整数", "binary": "二元", "choice": "候选",
    "integer": "带符号整数",
    "minimize": "最小化", "maximize": "最大化", "solve": "求解", "require": "约束",
}
_CONTEXT = {
    "in": "在", "start": "初猜", "search": "起始区间", "row": "逐行", "group": "分组",
    "by": "按", "weight": "权重", "decimals": "小数位数",
}
BINDING_WORDS = {"as": "作为"}
SCIENCE_WORDS = {"each": "遍历", "at": "取点", "of": "取自", "permutation": "排列", "show": "显示"}
SYSTEM_WORDS = {"timeline": "时轴", "step": "步长", "flow": "微分", "initial": "初态",
                "boundary": "边界", "observe": "观测"}
PLAN_WORDS = {"using": "选用", "tune": "设置", "chain": "串联", "seed": "种子", "max_fe": "求值上限"}
PLAN_WORDS.update(fast_fit="快速拟合", fast_refine="精修方式", patience="停滞轮数", min_delta="最小改进量", eq_atol="等式绝对容差", eq_rtol="等式相对容差", target="目标阈值")
PLAN_WORDS.update(rounding="舍入模式", polish="局部精修")
# Prediction words are contextual, so an existing variable such as "on" remains valid.
PREDICTION_WORDS = {
    "predict": "预测", "python": "python", "from": "来自", "with": "工况",
    "align": "对齐", "on": "选表", "loss": "损失", "error": "误差",
}
PREDICTION_ALIASES = {**{zh: en for en, zh in PREDICTION_WORDS.items()},
                      "预测入口": "predict", "py": "python"}
PREDICT_HEAD = re.compile(r"^[ \t]*(?:predict|预测入口|预测)(?=[ \t]|$)", re.IGNORECASE)
ROUNDING_MODES = {"round": "四舍五入", "trunc": "截断", "floor": "向下取整"}
ROUNDING_ALIASES = {**{name: name for name in ROUNDING_MODES},
                    **{label: name for name, label in ROUNDING_MODES.items()}}
PARAM_METADATA = {
    "paramnames": "names", "paramupper": "upper", "paramlower": "lower",
    "paramstart": "start", "paraminitial": "start", "paramdecimals": "decimals",
}
PHRASE_KEYWORDS = {
    ("param", "require"): "parameter_require",
    ("参数", "require"): "parameter_require",
}
_CHINESE = {v: k for k, v in (_STATEMENTS | _CONTEXT | BINDING_WORDS | SCIENCE_WORDS).items()}
P3 = frozenset(("model", "table", "real", "fit"))
HEADS = frozenset(_STATEMENTS) | {"row", "group"}
RESERVED = {"show", "显示", "draw", "绘图", "timeline", "时轴", "flow", "微分",
            "initial", "初态", "boundary", "边界", "observe", "观测", "permutation", "排列",
            "using", "选用", "tune", "设置", "chain", "串联", "toolbox", "工具箱",
            "param", "参数", "as", "作为", "decimals", "小数位数"}
CONSTANTS = {"pi", "π"}
FUNCTIONS = {"abs", "sin", "cos", "exp", "log", "sqrt"}
REDUCTIONS = {"total", "product", "mean", "norm"}
PREDICATES = {"distinct", "same_bag"}
CALCULUS = {"derivative", "integral", "rootof"}
EXTENDED_ARITY = {
    **dict.fromkeys(("tan", "asin", "acos", "atan", "cosh", "sinh", "tanh", "log10", "erf",
                    "gamma", "expi", "lambertw", "floor", "ceil", "round", "trunc", "sign", "repart", "impart",
                    "conj", "rateof"), 1),
    **dict.fromkeys(("min", "max", "mod", "atan2", "gammaincc", "pick", "pair", "sample_at"), 2),
    "iflt": 4,
}
SCIENCE_FUNCTIONS = REDUCTIONS | PREDICATES | CALCULUS | {"dot", "transpose"} | set(EXTENDED_ARITY)
SCIENCE_HEADS = ("permutation", "show")

# Contextual spellings are distinct from statement keywords. In particular a
# declaration or array named "sum" or "for" retains its spelling and identity.
FUNCTION_WORDS = {
    "total": "总和", "sum": "求和", "mean": "均值", "average": "平均值",
    "min": "最小值", "max": "最大值", "count": "计数", "sumproduct": "乘积和",
    "sumif": "条件求和", "countif": "条件计数", "averageif": "条件平均",
    "if": "条件判断", "and": "逻辑与", "or": "逻辑或", "not": "逻辑非",
    "any": "任一成立", "all": "全部成立",
}
FUNCTION_ALIASES = {"sum": "total", "average": "mean"}
FUNCTION_OPS = {word: FUNCTION_ALIASES.get(en, en)
                for en, zh in FUNCTION_WORDS.items() for word in (en, zh)}
MODELING_FUNCTIONS = frozenset(FUNCTION_WORDS)
P7_FUNCTIONS = SCIENCE_FUNCTIONS | MODELING_FUNCTIONS
LOOP_WORDS = {"each": SCIENCE_WORDS["each"], "for": "逐项"}
LOOP_ALIASES = {word: "each" for pair in LOOP_WORDS.items() for word in pair}
COMPARISON_OPS = {"=": "eq", "<": "lt", "<=": "le", ">": "gt", ">=": "ge"}
LOGIC_REDUCTIONS = {"any", "all"}
UNARY_EXTREMA = {"min": "min_all", "max": "max_all"}
ARRAY_REDUCTIONS = {"count", "countif", *UNARY_EXTREMA.values()}
PAIRED_REDUCTIONS = {"sumproduct", "sumif", "averageif"}
LOOP_REDUCTIONS = REDUCTIONS | LOGIC_REDUCTIONS | {"count", "countif", *UNARY_EXTREMA}
LOGICAL_OPS = {"and", "or", "not", *COMPARISON_OPS.values()}
# Inclusive arity limits. Unbounded argument lists share the expression budget.
FUNCTION_ARITY = {
    **{name: (n, n) for name, n in EXTENDED_ARITY.items()},
    **dict.fromkeys(("dot", "same_bag", *PAIRED_REDUCTIONS), (2, 2)),
    **dict.fromkeys(UNARY_EXTREMA, (1, 2)),
    "if": (3, 3), "and": (2, None), "or": (2, None),
}

_NUMBER = re.compile(r"(?:[0-9]+(?:\.(?!\.)[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufeff]")
_LINE = re.compile(r"[^\r\n]*(?:\r\n|[\r\n]|\Z)")
_GLYPHS = {"×": "*", "≤": "<=", "≥": ">="}


@dataclass(frozen=True, slots=True)
class Token:
    kind: str
    text: str
    span: Span
    leading: str = ""

    @property
    def keyword(self) -> str:
        if self.kind != "id":
            return ""
        if self.text.casefold() in ("question", "问题"):
            return "model"
        return self.text.lower() if self.text.isascii() else _CHINESE.get(self.text, self.text)


_CHINESE.update({"拟合行": "fitrows", "拟合条件": "fitwhere", "探测": "detect"})


@dataclass(frozen=True, slots=True)
class FenceRegion:
    """A matched standalone backtick fence with original source offsets."""
    start_line: int
    end_line: int
    ticks: int
    start_offset: int
    content_end_offset: int
    end_offset: int
    code_start: int
    code_end: int
    span: Span = Span()


def _name_start(ch: str) -> bool:
    return ch == "_" or category(ch).startswith("L")


def _name_part(ch: str) -> bool:
    return _name_start(ch) or category(ch).startswith("M") or ch.isdecimal()


def phrase_keyword(first: Token, second: Token) -> str | None:
    """Match a registered two-word keyword without merging longer identifiers."""
    if first.kind != "id" or second.kind != "id":
        return None
    return (PHRASE_KEYWORDS.get((first.keyword, second.keyword))
            or PHRASE_KEYWORDS.get((first.text, second.keyword)))


def _quote(line: str, pos: int, number: int, *, directory=False) -> tuple[Token, int]:
    delimiter = line[pos]
    start = Span(number, pos+1, number, pos+2)
    out = []
    i = pos + 1
    path_line = line.lstrip().casefold().startswith(("tablefile", "文件表")) or PREDICT_HEAD.match(line)
    while i < len(line):
        ch = line[i]
        i += 1
        if ch == delimiter:
            if delimiter == "`" and not out:
                raise Diagnostic("E033", start)
            kind = "string" if delimiter == '"' else "quoted"
            return Token(kind, "".join(out), Span(number, pos+1, number, i+1)), i
        if ch == "\\" and delimiter == '"' and not directory:
            if i >= len(line) or line[i] not in ('"', "\\"):
                if path_line:
                    out.append(ch)
                    if len(out)>1024:
                        raise Diagnostic("E013",start)
                    continue
                raise Diagnostic("E002", Span(number, i, number, i+1))
            ch = line[i]
            i += 1
        out.append(ch)
        if len(out) > (MAX_NAME if delimiter == "`" else 1024):
            raise Diagnostic("E013", start)
    raise Diagnostic("E002", start)


def _tokens(line: str, number: int, scientific: bool) -> Iterator[Token]:
    pos = 0
    leading = ""
    while pos < len(line):
        ch = line[pos]
        if ch in " \t":
            leading += ch
            pos += 1
            continue
        if ch == "#":
            return
        if ch in ('"', "`"):
            token, pos = _quote(line, pos, number)
            token = Token(token.kind, token.text, token.span, leading)
            leading = ""
            yield token
            continue
        end = pos + 1
        if _name_start(ch):
            while end < len(line) and _name_part(line[end]):
                end += 1
            if end - pos > MAX_NAME:
                raise Diagnostic("E013", Span(number, pos+1, number, end+1))
            kind = "id"
        elif number_match := _NUMBER.match(line, pos):
            end = number_match.end()
            if end-pos > 128 or (end < len(line) and line[end] in "eE" and
                (end+1 == len(line) or not _name_start(line[end+1]))):
                raise Diagnostic("E003", Span(number, pos+1, number, end+1))
            kind = "number"
        elif line[pos:pos+2] in ("..", "<=", ">=") or (scientific and line[pos:pos+2] == "!="):
            kind = line[pos:pos+2]
            end += 1
        elif ch == "√":
            kind = "id"
        elif ch in "+-*/^=()[],<>×≤≥" or (scientific and ch in "@':%"):
            kind = _GLYPHS.get(ch, ch)
        else:
            raise Diagnostic("E013" if ch == "@" else "E001",
                             Span(number, pos+1, number, end+1), ch)
        yield Token(kind, line[pos:end], Span(number, pos+1, number, end+1), leading)
        leading = ""
        pos = end


def _lines(source: str) -> Iterator[tuple[int, int, str]]:
    if not isinstance(source, str):
        raise Diagnostic("E001")
    if len(source) > MAX_CHARS:
        raise Diagnostic("E013")
    for number, match in enumerate(_LINE.finditer(source), 1):
        raw = match.group()
        if raw == "" and match.start() == len(source) and number > 1:
            break
        line = raw.removesuffix("\n").removesuffix("\r")
        if number == 1:
            line = line.removeprefix("\ufeff")
        if bad := _INVALID.search(line):
            raise Diagnostic("E001", Span(number, bad.start()+1, number, bad.end()+1))
        if line:
            yield number, match.start(), line


_FENCE_LINE = re.compile(r"^[ \t]*(`{3,})[ \t]*$")


def _physical_lines(source: str):
    if not isinstance(source, str):
        raise Diagnostic("E001")
    if len(source) > MAX_CHARS:
        raise Diagnostic("E013")
    for number, match in enumerate(_LINE.finditer(source), 1):
        raw = match.group()
        if raw == "" and match.start() == len(source) and number > 1:
            break
        ending = 2 if raw.endswith("\r\n") else 1 if raw.endswith(("\r", "\n")) else 0
        content = raw[:-ending] if ending else raw
        visible = content.removeprefix("\ufeff") if number == 1 else content
        if bad := _INVALID.search(visible):
            raise Diagnostic("E001", Span(number, bad.start()+1, number, bad.end()+1))
        yield number, match.start(), content, visible, match.end(), ending


def fence_regions(source: str, *, limit: int = MAX_BLOCKS) -> tuple[FenceRegion, ...]:
    """Find matched standalone backtick fences and their exact source slices."""
    regions = []
    active = None
    for number, start, content, visible, end, ending in _physical_lines(source):
        matched = _FENCE_LINE.fullmatch(visible)
        if active is not None:
            open_line, ticks, open_start, open_content_end, open_end, span = active
            if matched and len(matched.group(1)) == ticks:
                regions.append(FenceRegion(
                    open_line, number, ticks, open_start, start + len(content), end,
                    open_end, start, span,
                ))
                active = None
            continue
        if matched:
            if len(regions) >= limit:
                raise Diagnostic("E053", Span(number, matched.start(1)+1, number, matched.end(1)+1), "fences")
            ticks = len(matched.group(1))
            span = Span(number, matched.start(1)+1, number, matched.end(1)+1)
            active = (number, ticks, start, start + len(content), end, span)
    if active is not None:
        raise Diagnostic("E002", active[-1], "fence")
    return tuple(regions)


def _in_fence(number: int, regions: tuple[FenceRegion, ...], cursor: int) -> tuple[bool, int]:
    while cursor < len(regions) and regions[cursor].end_line < number:
        cursor += 1
    return (cursor < len(regions) and regions[cursor].start_line <= number <= regions[cursor].end_line), cursor


def statements(source: str, *, phase: str = "P4") -> Iterator[list[Token]]:
    if not isinstance(source, str):
        raise Diagnostic("E001")
    stack = []
    current = []
    waiting_for_data = False
    count = 0
    fences = fence_regions(source) if "```" in source else ()
    fence_index = 0
    for number, _, line in _lines(source):
        fenced, fence_index = _in_fence(number, fences, fence_index)
        if fenced:
            continue
        for token in _tokens(line, number, phase == "P7"):
            count += 1
            if count > MAX_TOKENS:
                raise Diagnostic("E013", token.span)
            if phase == "P7" and not stack:
                if not current:
                    waiting_for_data = token.keyword == "table"
                elif waiting_for_data and (token.keyword in ("from", "来自") or (
                        token.kind == "[" and current[-1].keyword not in
                        ("fitrows", "fitwhere", "rows", "行号", "source", "来源"))):
                    waiting_for_data = False
            if token.kind in ("(", "["):
                if len(stack) >= MAX_DEPTH:
                    raise Diagnostic("E013", token.span)
                stack.append(token)
            if token.kind in (")", "]"):
                expected = "(" if token.kind == ")" else "["
                if not stack or stack.pop().kind != expected:
                    raise Diagnostic("E011", token.span, token.text)
            current.append(token)
        if not stack and current and not waiting_for_data:
            last = current[-1].span
            current.append(Token("end", "", Span(number, last.end_column, number, last.end_column)))
            yield current
            current = []
    if stack:
        raise Diagnostic("E011", stack[-1].span, stack[-1].text)
    if current:
        last = current[-1].span
        current.append(Token("end", "", Span(last.end_line, last.end_column, last.end_line, last.end_column)))
        yield current


# Book indexing precedes presentation parsing. Directory separators are literal here too.
_OUTPUT_PATH = re.compile(r"(?:^|[\s,\[])path\s*=\s*$", re.I)
_STRUCTURE = re.compile(r'["`#()\[\]]')


def split(source: str, *, index_only=False) -> tuple[tuple[int, str], ...]:
    """Preserve physical text and line origins. Only top-level title tokens start blocks."""
    if not isinstance(source, str):
        raise Diagnostic("E001")
    starts = [(1, 0)]
    first = None
    depth = 0
    fences = (fence_regions(source, limit=MAX_BOOK_BLOCKS if index_only else MAX_BLOCKS)
              if "```" in source else ())
    fence_index = 0
    for number, offset, line in _lines(source):
        fenced, fence_index = _in_fence(number, fences, fence_index)
        if fenced:
            continue
        # Numeric table rows dominate many notebooks. Only quotes, delimiters,
        # comments and the first token at depth zero can affect their outline.
        pos = 0
        if depth == 0:
            pos = len(line) - len(line.lstrip(" \t"))
            if pos == len(line) or line[pos] == "#":
                continue
            end = pos
            while end < len(line) and _name_part(line[end]):
                end += 1
            head = line[pos:end]
            title = head in ("问题", "模型") or (head.isascii() and head.lower() in ("question", "model"))
            if first is None:
                first = title
            elif title:
                here = Span(number, pos+1, number, end+1)
                if not first:
                    raise Diagnostic("E025", here)
                if len(starts) >= (MAX_BOOK_BLOCKS if index_only else MAX_BLOCKS):
                    raise Diagnostic("E013", here, "" if index_only else "whole_book")
                starts.append((number, offset))
            pos = end
        while match := _STRUCTURE.search(line, pos):
            pos = match.start()
            ch = line[pos]
            if ch == "#":
                break
            if ch in ('"', "`"):
                directory = depth > 0 and _OUTPUT_PATH.search(line, 0, pos) is not None
                _, pos = _quote(line, pos, number, directory=directory)
                continue
            if ch in "([":
                if depth >= MAX_DEPTH:
                    raise Diagnostic("E013", Span(number, pos+1, number, pos+2))
                depth += 1
            elif depth:
                depth -= 1
            pos += 1
    stops = [offset for _, offset in starts[1:]] + [len(source)]
    return tuple((n, source[start:stop]) for (n, start), stop in zip(starts, stops))
