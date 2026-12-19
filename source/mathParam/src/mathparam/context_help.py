"""Read-only F1 context help for the line and token under the cursor.

Public interface:
  line_context_help(line, term="", language="zh_CN", *, column=None,
                    block="", selection="", in_python=None) -> str
  cursor_context_help(source, line_number, column=0, language="zh_CN", *,
                      selection="", block="") -> str

Both parse only the given text with the tolerant editor scanner, reuse the
existing keyword/help catalogue, and never import, read, or execute user code.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from time import perf_counter

from .context_help_options import OPTION_ALIASES, OPTION_TEXT
from .context_help_text import POSITION as _POSITION
from .context_help_text import TEXT as _TEXT
from .help_index import context_help as _context_help
from .keyword_help import lookup, selected_entries
from .language.editor import _scan
from .logging_api import get_logger

log = get_logger(__name__)

__all__ = ("line_context_help", "cursor_context_help")

_ALIASES = {
    "predict": "predict", "预测": "predict", "预测入口": "predict",
    "python": "python", "py": "python",
    "from": "from", "来自": "from",
    "given": "given", "已知": "given",
    "let": "let", "定义": "let",
    "loss": "loss", "损失": "loss",
    "error": "error", "误差": "error",
    "fit": "fit", "拟合": "fit",
    "as": "as", "作为": "as",
    "align": "align", "对齐": "align",
    "on": "on", "选表": "on",
    "weight": "weight", "权重": "weight",
}
_DEF_HEAD = re.compile(r"^[ \t]*(?:async[ \t]+)?def[ \t]+([^\s(]+)\s*(?:\(([^)]*)\))?", re.I)
_PREDICT_LINES = re.compile(
    r"^[ \t]*(?:predict|预测入口|预测)[ \t]+(?:python|py)[ \t]+([^\s#]+)",
    re.I | re.M,
)
_LOSS_LINES = re.compile(
    r"^[ \t]*(?:loss|error|损失|误差)[ \t]*(?:=[ \t]*)?(?:python|py)[ \t]+([^\s#]+)",
    re.I | re.M,
)
_SOIL_PREDICT = re.compile(
    r"(?:predict|预测入口|预测)[ \t]+(?:python|py)[ \t]+simulate[ \t]+(?:from|来自)[ \t]+"
    r'"([^"\r\n]+)"',
    re.I,
)
_SOIL_SIG = re.compile(r"def[ \t]+simulate[ \t]*\([^)]*detail[^)]*step_scale", re.I)
_RESULT_HEAD = re.compile(
    r"^[ \t]*(?:chart|series|style|curveReport|historyPlot|sensitivity|"
    r"图表|系列|图样|曲线评价|优化过程图|参数敏感性)\b",
    re.I | re.M,
)
_AMBIGUOUS_OPTIONS = frozenset((
    "x", "y", "start", "label", "style", "color", "colors", "line", "linestyle",
    "size", "width", "linewidth", "fill", "marker", "markers", "markersize",
    "markerfill", "smooth", "observed", "predicted", "aligned", "residual",
    "observedcolor", "predictedcolor", "alignedcolor", "residualcolor",
    "observedwidth", "predictedwidth", "alignedwidth", "residualwidth",
    "observedlabel", "predictedlabel", "alignedlabel", "residuallabel",
    "tables", "path", "axis", "outputs", "include", "method",
    "penalty", "run", "seed", "center", "absolute",
))
_BOOLEAN_OPTIONS = frozenset((
    "grid", "xreverse", "yreverse", "penalty", "excelreference", "initialstate",
    "smooth",
))
_COVERED_KEYWORDS = frozenset(("predict", "python", "from", "given", "let", "loss", "error", "fit"))
_MP_ATTR = re.compile(r"\bmp\.(current|params|names|given|derived|table|meta|obs|curve|grid)\b")
_MP_IMPORT = re.compile(r"^[ \t]*(?:import[ \t]+mp|from[ \t]+mp[ \t]+import)\b")


@dataclass(slots=True)
class _LineInfo:
    kind: str
    summary: tuple[str, dict[str, str]] | None = None
    parts: list[tuple[object, str, dict[str, str]]] = field(default_factory=list)
    notes: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    contract: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    limits: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    example: list[tuple[str, dict[str, str]]] = field(default_factory=list)

    def covers(self, piece) -> bool:
        return any(item is piece for item, _, _ in self.parts)


def _check_language(language: str) -> None:
    if not isinstance(language, str) or language not in _POSITION:
        raise KeyError("help_language")


def _t(key: str, language: str, **values: str) -> str:
    table = _TEXT if key in _TEXT else OPTION_TEXT
    text = table[key][_POSITION[language]]
    for name, value in values.items():
        text = text.replace("{" + name + "}", str(value))
    return text


def _code_text(line: str) -> str:
    return " ".join(
        piece.raw for piece in _scan(line, 0, len(line))
        if piece.kind not in ("comment", "newline")
    )


def _is_soil_context(block: str, line: str) -> bool:
    for raw in f"{block or ''}\n{line or ''}".splitlines():
        lowered = raw.casefold()
        if ("predict" not in lowered and "预测" not in raw
                and "def" not in lowered):
            continue
        code = _code_text(raw).replace("\\", "/")
        for path in _SOIL_PREDICT.findall(code):
            if path.replace("\\", "/").rsplit("/", 1)[-1].casefold() == "soil.py":
                return True
        if _SOIL_SIG.search(code):
            return True
    return False


def _declared_in_block(block: str) -> tuple[frozenset[str], frozenset[str]]:
    if not isinstance(block, str) or not block:
        return frozenset(), frozenset()
    predictions, losses = set(), set()
    for raw in block.splitlines():
        folded = raw.casefold()
        if "predict" not in folded and "预测" not in raw and "loss" not in folded and "误差" not in raw and "损失" not in raw:
            continue
        code = _code_text(raw)
        predictions.update(_PREDICT_LINES.findall(code))
        losses.update(_LOSS_LINES.findall(code))
    return frozenset(predictions), frozenset(losses)


def _question_block(lines: list[str], line_number: int) -> str:
    if not lines or not 1 <= line_number <= len(lines):
        return ""
    head = re.compile(r"^[ \t]*(?:question|model|问题|模型)(?=[ \t\"`]|$)", re.I)
    start = line_number - 1
    while start > 0 and not head.match(lines[start]):
        start -= 1
    if not head.match(lines[start]):
        start = 0
    end = line_number
    while end < len(lines) and not head.match(lines[end]):
        end += 1
    block = "".join(lines[start:end])
    return block if len(block) <= 250_000 else ""


def _first_line(value: str) -> str:
    if not isinstance(value, str):
        return ""
    return value.splitlines()[0] if value.splitlines() else ""


def _keyword(piece) -> str:
    if piece.kind != "id":
        return ""
    raw = piece.raw
    if raw in _ALIASES:
        return _ALIASES[raw]
    folded = raw.casefold()
    if folded in _ALIASES:
        return _ALIASES[folded]
    word = getattr(piece, "word", "") or folded
    return _ALIASES.get(word, word)


def _clean_term(term) -> str:
    if not isinstance(term, str):
        return ""
    value = term.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'`":
        value = value[1:-1]
    if len(value) > 2 and value.endswith("()"):
        value = value[:-2]
    return value.strip()


def _matches(piece, wanted: str) -> bool:
    if not wanted or piece.kind in ("newline",):
        return False
    raw = piece.raw
    clean = raw
    if piece.kind in ("string", "quoted") and len(raw) >= 2 and raw[0] == raw[-1]:
        clean = raw[1:-1]
    if wanted in (raw, clean) or wanted.casefold() in (raw.casefold(), clean.casefold()):
        return True
    if piece.kind in ("string", "quoted", "comment") and wanted.casefold() in clean.casefold():
        return True
    return False


def _search_term(pieces, wanted: str):
    for piece in pieces:
        if piece.kind not in ("newline", "comment") and _matches(piece, wanted):
            return piece
    for piece in pieces:
        if piece.kind == "comment" and _matches(piece, wanted):
            return piece
    return None


def _find_focus(pieces, term, column):
    wanted = _clean_term(term)
    raw_term = term.strip() if isinstance(term, str) else ""
    phrase = bool(wanted and any(char.isspace() for char in wanted))
    if column is not None:
        hit = None
        for piece in pieces:
            if piece.kind == "newline":
                continue
            if piece.start <= column < piece.end:
                hit = piece
                break
        if hit is None:
            for piece in pieces:
                if piece.kind != "newline" and piece.start < column <= piece.end:
                    hit = piece
                    break
        if hit is not None:
            if not wanted or hit.kind == "comment" or _matches(hit, wanted):
                return hit, (raw_term or hit.raw)
            alternate = _search_term(pieces, wanted)
            if alternate is not None:
                return alternate, raw_term
            if phrase:
                return None, raw_term
            return hit, raw_term or hit.raw
        if not wanted:
            left = next((p for p in reversed(pieces) if p.end == column), None)
            if left is not None:
                return left, left.raw
        if wanted:
            for piece in pieces:
                if piece.kind != "newline" and piece.start < column <= piece.end and _matches(piece, wanted):
                    return piece, raw_term
    if wanted:
        piece = _search_term(pieces, wanted)
        if piece is not None:
            return piece, raw_term
    return None, raw_term


def _numeric_text(code, index: int) -> str:
    piece = code[index]
    if piece.kind == "number":
        if (index > 0 and code[index - 1].raw in ("+", "-")
                and code[index - 1].end == piece.start):
            return code[index - 1].raw + piece.raw
        return piece.raw
    if piece.raw in ("+", "-") and index + 1 < len(code) and code[index + 1].kind == "number":
        return piece.raw + code[index + 1].raw
    return piece.raw


def _id_piece(code, index: int):
    return code[index] if 0 <= index < len(code) and code[index].kind == "id" else None


def _is_word(piece, word: str) -> bool:
    return piece is not None and piece.kind == "id" and _keyword(piece) == word


def _parse_predict(code, language: str) -> _LineInfo:
    first = code[0]
    entry_tok = _id_piece(code, 2)
    from_index = next((i for i, p in enumerate(code) if i >= 3 and _is_word(p, "from")), None)
    path_tok = None
    if from_index is not None and from_index + 1 < len(code) and code[from_index + 1].kind == "string":
        path_tok = code[from_index + 1]
    entry = entry_tok.raw if entry_tok is not None else "entry"
    path = path_tok.raw if path_tok is not None else ""
    info = _LineInfo(kind="predict", summary=("predict_summary", {}))
    for index, piece in enumerate(code):
        if piece.kind not in ("id", "string", "quoted", "number"):
            continue
        if piece is first:
            role = ("predict_kw", {})
        elif index == 1:
            role = ("predict_python", {}) if _is_word(piece, "python") else ("generic_term", {"term": piece.raw})
        elif piece is entry_tok:
            role = ("predict_entry", {"entry": entry})
        elif from_index is not None and piece is code[from_index]:
            role = ("predict_from", {})
        elif piece is path_tok:
            role = ("predict_path", {"path": path})
        else:
            role = ("generic_term", {"term": piece.raw})
        info.parts.append((piece, role[0], role[1]))
    if path_tok is None:
        info.notes.append(("predict_inline", {"entry": entry}))
    soil_example = False
    if path_tok is not None and entry == "simulate":
        basename = path.strip("\"'`").replace("\\", "/").rsplit("/", 1)[-1].casefold()
        if basename == "soil.py":
            soil_example = True
            info.example.append(("soil_simulate_note", {}))
    if not soil_example:
        info.contract.append(("predict_signature", {"entry": entry}))
    info.contract.append(("predict_passing", {"entry": entry}))
    info.contract.append(("predict_timing", {}))
    info.limits.append(("predict_limits", {}))
    return info


def _parse_definition(code, language: str, *, soil_context: bool = False) -> _LineInfo:
    first = code[0]
    is_given = _keyword(first) == "given"
    name_tok = _id_piece(code, 1)
    name = name_tok.raw if name_tok is not None else "name"
    bind_index = next(
        (i for i, p in enumerate(code) if i >= 2 and (p.raw == "=" or _is_word(p, "as"))),
        None,
    )
    value_start = bind_index + 1 if bind_index is not None else 2
    info = _LineInfo(
        kind="given" if is_given else "let",
        summary=("given_summary", {}) if is_given else ("let_summary", {}),
    )
    array_depth = 0
    for index, piece in enumerate(code):
        if piece is first:
            info.parts.append((piece, "given_kw" if is_given else "let_kw", {}))
            continue
        if piece is name_tok:
            key = "given_name" if is_given else "let_name"
            info.parts.append((piece, key, {"name": name}))
            continue
        if bind_index is not None and index == bind_index:
            info.parts.append((piece, "given_bind", {}))
            continue
        if index < value_start:
            continue
        if piece.raw == "[":
            array_depth += 1
            continue
        if piece.raw == "]":
            array_depth = max(0, array_depth - 1)
            continue
        if not is_given:
            if piece.kind in ("id", "number", "string", "quoted"):
                info.parts.append((piece, "given_derived_value", {"name": name}))
            continue
        if array_depth > 0:
            if piece.kind in ("id", "number"):
                info.parts.append((piece, "given_array", {"name": name}))
            continue
        if piece.kind == "string":
            info.parts.append((piece, "given_string", {"name": name, "value": piece.raw}))
        elif piece.kind == "number" or piece.raw in ("+", "-"):
            info.parts.append((piece, "given_number", {
                "name": name,
                "value": _numeric_text(code, index),
            }))
        elif piece.kind in ("id", "quoted"):
            info.parts.append((piece, "generic_term", {"term": piece.raw}))
    if is_given:
        info.contract.append(("given_timing", {}))
        info.limits.append(("given_limits", {}))
        if name == "nodes" and soil_context:
            info.example.append(("soil_nodes_note", {}))
    return info


def _parse_loss(code, language: str, *, soil_context: bool = False) -> _LineInfo:
    first = code[0]
    info = _LineInfo(kind="loss", summary=("loss_summary", {}))
    start = 2 if len(code) > 1 and code[1].raw == "=" else 1
    second = _id_piece(code, start)
    custom = _is_word(second, "python")
    if custom:
        entry_tok = _id_piece(code, start + 1)
        loss_name = entry_tok.raw if entry_tok is not None else "score"
        for index, piece in enumerate(code):
            if piece.kind not in ("id", "string", "quoted", "number"):
                continue
            if piece is first:
                role = ("loss_kw", {})
            elif piece is second:
                role = ("loss_python", {})
            elif piece is entry_tok:
                role = ("loss_entry", {"loss": loss_name})
            else:
                role = ("generic_term", {"term": piece.raw})
            info.parts.append((piece, role[0], role[1]))
        info.contract.extend((
            ("loss_passing", {}),
            ("loss_timing", {"loss": loss_name}),
            ("builtin_formulas", {}),
        ))
        info.limits.append(("loss_limits", {}))
        if entry_tok and loss_name == "score" and soil_context:
            info.example.append(("soil_score_note", {}))
        return info
    for index, piece in enumerate(code):
        if piece.kind not in ("id", "string", "quoted", "number"):
            continue
        if piece is first:
            info.parts.append((piece, "loss_kw", {}))
        else:
            info.parts.append((piece, "generic_term", {"term": piece.raw}))
    info.contract.append(("builtin_formulas", {}))
    return info


def _fit_entry_token(code, language: str):
    eq = next((i for i, p in enumerate(code) if p.raw == "="), None)
    if eq is None:
        return None, None
    for index in range(eq + 1, len(code) - 1):
        piece = code[index]
        if piece.kind != "id" or code[index + 1].raw != "(":
            continue
        entry = lookup(piece.raw, language)
        if entry is not None and entry.category == "function":
            continue
        return piece, eq
    return None, eq


def _parse_fit(code, language: str, *, soil_context: bool = False) -> _LineInfo:
    first = code[0]
    info = _LineInfo(kind="fit", summary=("fit_summary", {}))
    entry_tok, eq = _fit_entry_token(code, language)
    responses = []
    for index in range(1, eq if eq is not None else len(code)):
        piece = code[index]
        if _is_word(piece, "weight"):
            break
        if piece.kind in ("id", "quoted", "number"):
            responses.append(piece.raw)
    info.parts.append((first, "fit_kw", {}))
    if entry_tok is not None:
        info.parts.append((entry_tok, "predict_entry", {"entry": entry_tok.raw}))
        info.contract.append(("fit_binding", {
            "responses": ", ".join(responses) or "response",
            "entry": entry_tok.raw,
        }))
        if entry_tok.raw == "simulate" and soil_context:
            info.example.append(("soil_simulate_note", {}))
    return info


def _parse_trajectory(code, language: str) -> _LineInfo | None:
    for index in range(len(code) - 2):
        piece = code[index]
        if piece.kind != "id" or piece.raw.casefold() != "trajectory":
            continue
        if code[index + 1].raw != "=" or code[index + 2].kind != "id":
            continue
        entry = code[index + 2].raw
        info = _LineInfo(kind="trajectory")
        info.parts.append((code[index + 2], "trajectory_binding", {"entry": entry}))
        return info
    return None


def _parse_python(code, raw_line: str, language: str, *, block: str = "",
                  soil_context: bool = False) -> _LineInfo | None:
    head = _DEF_HEAD.match(raw_line)
    if head:
        name = head.group(1)
        params = head.group(2) or ""
        args = [part.strip() for part in params.split(",") if part.strip()]
        prediction_entries, loss_entries = _declared_in_block(block)
        info = _LineInfo(kind="python_def", summary=("python_def", {}))
        name_tok = next((p for p in code if p.kind == "id" and p.raw == name), None)
        if name in prediction_entries:
            if name_tok is not None:
                info.parts.append((name_tok, "predict_entry", {"entry": name}))
            if soil_context and name == "simulate" and "detail" in params and "step_scale" in params:
                info.example.append(("soil_simulate_note", {}))
            else:
                info.contract.append(("predict_signature", {"entry": name}))
            info.contract.extend((
                ("predict_passing", {"entry": name}),
                ("predict_timing", {}),
            ))
            info.limits.append(("predict_limits", {}))
        elif name in loss_entries:
            if name_tok is not None:
                info.parts.append((name_tok, "loss_entry", {"loss": name}))
            info.contract.extend((
                ("loss_passing", {}),
                ("loss_timing", {"loss": name}),
                ("builtin_formulas", {}),
            ))
            info.limits.append(("loss_limits", {}))
            if soil_context and name == "score":
                info.example.append(("soil_score_note", {}))
        elif name_tok is not None:
            # No declaration references this function, so keep it a plain Python function.
            info.parts.append((name_tok, "python_function_name", {"name": name}))
        return info
    if "mp.given" in raw_line and not raw_line.lstrip().startswith("#"):
        info = _LineInfo(kind="python_mp", summary=("python_mp_given", {}))
        for piece in code:
            if piece.kind == "string" and _clean_term(piece.raw) == "nodes":
                info.parts.append((piece, "given_name", {"name": "nodes"}))
        if soil_context and "nodes" in raw_line:
            info.example.append(("soil_nodes_note", {}))
        return info
    if _MP_ATTR.search(raw_line) or _MP_IMPORT.match(raw_line):
        return _LineInfo(kind="python_mp", summary=("python_mp_context", {}))
    return None


def _is_result_context(block: str, line: str) -> bool:
    if isinstance(block, str) and block and _RESULT_HEAD.search(block):
        return True
    return bool(_RESULT_HEAD.search(line or ""))


def _parse_option(code, raw_line: str, *, block: str = "", in_python=None) -> _LineInfo | None:
    if in_python is True or not code or code[0].kind != "id":
        return None
    name = code[0].raw.casefold()
    key = OPTION_ALIASES.get(name)
    if key is None:
        return None
    has_equal = len(code) > 1 and code[1].raw == "="
    if not has_equal:
        if name not in _BOOLEAN_OPTIONS:
            return None
        if len(code) > 1 and not (
            code[1].kind == "id" and code[1].raw.casefold() in ("on", "off", "true", "false", "yes", "no")
        ):
            return None
    if name in _AMBIGUOUS_OPTIONS and not _is_result_context(block, raw_line):
        return None
    info = _LineInfo(kind="option")
    info.parts.append((code[0], key, {}))
    values = code[2:] if has_equal else code[1:]
    for piece in values:
        if piece.kind not in ("newline", "comment") and piece.raw not in ("[", "]", ",", "(", ")"):
            info.parts.append((piece, key, {}))
    return info


def _parse_line(code, raw_line: str, language: str, *, in_python=None,
                block: str = "") -> _LineInfo | None:
    if not code:
        return None
    soil_context = _is_soil_context(block, raw_line)
    if in_python is True:
        python = _parse_python(code, raw_line, language, block=block, soil_context=soil_context)
        if python is not None:
            return python
        return _LineInfo(kind="python_line", summary=("python_line_note", {}))
    first = code[0]
    word = _keyword(first) if first.kind == "id" else ""
    if word == "predict":
        return _parse_predict(code, language)
    if word in ("given", "let"):
        return _parse_definition(code, language, soil_context=soil_context)
    if word in ("loss", "error"):
        return _parse_loss(code, language, soil_context=soil_context)
    if word == "fit":
        return _parse_fit(code, language, soil_context=soil_context)
    trajectory = _parse_trajectory(code, language)
    if trajectory is not None:
        return trajectory
    if in_python is not False:
        python = _parse_python(code, raw_line, language, block=block, soil_context=soil_context)
        if python is not None:
            return python
    option = _parse_option(code, raw_line, block=block, in_python=in_python)
    if option is not None:
        return option
    return _LineInfo(kind="generic")


def _render(info, language: str, line_text: str, focus, display: str) -> str:
    header = [_t("heading", language)]
    header.append(f"{_t('line_label', language)}: {line_text.strip()}")
    if display:
        shown = display if len(display) <= 120 else display[:117] + "..."
        header.append(f"{_t('focus_label', language)}: {shown}")
    if focus is not None and focus.kind == "comment":
        header.append(_t("comment_note", language))
    sections = ["\n".join(header)]
    grouped = {}
    order = []
    if info is not None and info.parts:
        for piece, key, values in info.parts:
            signature = (key, tuple(sorted(values.items())))
            if signature not in grouped:
                grouped[signature] = (key, values, [piece])
                order.append(signature)
            else:
                grouped[signature][2].append(piece)
    focus_signature = None
    if focus is not None:
        for signature in order:
            if any(piece is focus for piece in grouped[signature][2]):
                focus_signature = signature
                break
    if focus_signature is not None:
        key, values, _ = grouped[focus_signature]
        sections.append(
            _t("focus_heading", language) + "\n• " + _t(key, language, **values)
        )
    if info is not None and info.example and info.kind != "option":
        sections.append(
            _t("example_heading", language) + "\n" +
            "\n".join("• " + _t(key, language, **values) for key, values in info.example)
        )
        if any(key in ("soil_nodes_note", "soil_simulate_note", "soil_score_note")
               for key, _ in info.example):
            from .i18n import tr
            sections.append(tr(language, "curve_help")+"\n"+tr(language, "curve_fe_help"))
    if info is not None and info.summary is not None:
        key, values = info.summary
        sections.append(
            _t("summary_heading", language) + "\n• " + _t(key, language, **values)
        )
    other_lines = []
    for signature in order:
        if signature == focus_signature:
            continue
        key, values, _ = grouped[signature]
        other_lines.append("• " + _t(key, language, **values))
    if other_lines:
        sections.append(_t("parts_heading", language) + "\n" + "\n".join(other_lines))
    if info is not None and info.notes:
        sections.append("\n".join("• " + _t(key, language, **values)
                                  for key, values in info.notes))
    if info is not None and info.contract:
        sections.append(
            _t("contract_heading", language) + "\n" +
            "\n".join("• " + _t(key, language, **values) for key, values in info.contract)
        )
    if info is not None and info.limits:
        sections.append(
            _t("limits_heading", language) + "\n" +
            "\n".join("• " + _t(key, language, **values) for key, values in info.limits)
        )
    return "\n\n".join(sections)


def _needs_keyword_detail(info: _LineInfo, selection: str, term: str, focus, language: str) -> bool:
    if info.kind in ("option", "trajectory", "python_line"):
        return False
    if selection.strip():
        entries = selected_entries(selection, language)
        return any(entry.key not in _COVERED_KEYWORDS for entry in entries)
    if term.strip():
        entries = selected_entries(term, language)
        return any(entry.key not in _COVERED_KEYWORDS for entry in entries)
    if focus is not None and focus.kind == "id":
        entries = selected_entries(focus.raw, language)
        return any(entry.key not in _COVERED_KEYWORDS for entry in entries)
    return False


def _base_help(selection: str, term: str, block: str, language: str) -> str:
    target = selection.strip() if isinstance(selection, str) else ""
    term_text = term.strip() if isinstance(term, str) else ""
    if not target and term_text and selected_entries(term_text, language):
        target = term_text
    context = block if isinstance(block, str) and block.strip() else ""
    if not context:
        return ""
    return _context_help(target, context, language)


def line_context_help(
    line: str,
    term: str = "",
    language: str = "zh_CN",
    *,
    column: int | None = None,
    block: str = "",
    selection: str = "",
    in_python: bool | None = None,
) -> str:
    """Explain the current line and focused token without executing user code.

    ``line`` is the current source line, ``term`` the editor-extracted word or
    selection, and ``column`` the optional zero-based position inside ``line``.
    ``block`` is the optional current question block used only for related
    keyword summaries; the current line always takes precedence over it.
    """
    started = perf_counter()
    _check_language(language)
    line_text = _first_line(line) if isinstance(line, str) else ""
    term_text = term if isinstance(term, str) else ""
    selection_text = selection if isinstance(selection, str) else ""
    column_value = column if isinstance(column, int) and not isinstance(column, bool) else None
    log.debug("line context help started language=%s line_chars=%d focus_chars=%d selection=%s",
              language, len(line_text), len(term_text), bool(selection_text.strip()))
    try:
        if not line_text.strip():
            result = _base_help(selection_text, term_text, block, language) if (
                selection_text.strip() or term_text.strip()
            ) else ""
            log.debug("line context help blank language=%s elapsed=%.6f",
                      language, perf_counter() - started)
            return result
        pieces = list(_scan(line_text, 0, len(line_text)))
        code = [p for p in pieces if p.kind not in ("newline", "comment")]
        focus_query = term_text if term_text.strip() else selection_text.strip()
        focus, display = _find_focus(pieces, focus_query, column_value)
        context_block = block if isinstance(block, str) and block.strip() else line_text
        info = _parse_line(
            code, line_text, language, in_python=in_python, block=context_block,
        )
        if info is None:
            info = _LineInfo(kind="comment" if not code else "generic")
        if info.kind == "generic" and focus is not None and focus.kind != "comment":
            if not info.covers(focus) and focus.kind in ("id", "number", "string", "quoted"):
                known = lookup(focus.raw, language)
                if known is None and not selected_entries(focus.raw, language):
                    info.summary = ("generic_term", {"term": display or focus.raw})
        elif info.kind != "generic" and focus is not None and focus.kind != "comment":
            if not info.covers(focus) and focus.kind in ("id", "number", "string", "quoted"):
                known = lookup(focus.raw, language)
                if known is None and not selected_entries(focus.raw, language):
                    info.parts.append((focus, "generic_term", {"term": display or focus.raw}))
        rendered = _render(info, language, line_text, focus, display)
        comment_focus = focus is not None and focus.kind == "comment"
        if comment_focus or info.kind in ("option", "trajectory"):
            base = _base_help("", "", context_block, language)
        elif info.kind == "generic":
            target = term_text or (focus.raw if focus and focus.kind not in ("comment", "string") else "")
            if code and not selection_text and not lookup(target, language):
                target = code[0].raw
            base = _base_help(
                "" if comment_focus else selection_text,
                "" if comment_focus else target,
                context_block,
                language,
            )
        elif _needs_keyword_detail(info, selection_text, term_text, focus, language):
            selection_for_base = selection_text.strip()
            term_for_base = "" if selection_for_base else (
                term_text.strip() or (focus.raw if focus is not None and focus.kind == "id" else "")
            )
            base = _base_help(selection_for_base, term_for_base, context_block, language)
        else:
            base = _base_help("", "", context_block, language)
        if info.kind == "generic" and not info.summary and base:
            result = base
        else:
            result = rendered + ("\n\n" + base if base else "")
        log.debug("line context help completed language=%s kind=%s elapsed=%.6f",
                  language, info.kind, perf_counter() - started)
        return result
    except KeyError:
        log.debug("line context help rejected language=%s elapsed=%.6f",
                  language, perf_counter() - started)
        raise
    except Exception:
        log.exception("line context help failed language=%s elapsed=%.6f",
                      language, perf_counter() - started)
        raise


def cursor_context_help(
    source: str,
    line_number: int,
    column: int = 0,
    language: str = "zh_CN",
    *,
    selection: str = "",
    block: str = "",
) -> str:
    """Explain the line at a one-based line number and zero-based column."""
    started = perf_counter()
    _check_language(language)
    if not isinstance(source, str):
        source = ""
    try:
        line_number = int(line_number)
        column = max(0, int(column))
    except (TypeError, ValueError):
        log.debug("cursor context help rejected position language=%s", language)
        raise KeyError("help_position") from None
    lines = source.splitlines(keepends=True)
    if not 1 <= line_number <= len(lines):
        result = _base_help(selection, "", block, language) if block.strip() else ""
        log.debug("cursor context help out of range language=%s line=%d elapsed=%.6f",
                  language, line_number, perf_counter() - started)
        return result
    line_text = lines[line_number - 1].rstrip("\r\n")
    offset = sum(len(item) for item in lines[:line_number - 1]) + min(column, len(line_text))
    from .prediction_editor import fence_at
    in_python = fence_at(source, offset) is not None
    context_block = block if isinstance(block, str) and block.strip() else _question_block(lines, line_number)
    result = line_context_help(
        line_text, "", language, column=column, block=context_block or line_text,
        selection=selection, in_python=in_python,
    )
    log.debug("cursor context help completed language=%s line=%d python=%s elapsed=%.6f",
              language, line_number, in_python, perf_counter() - started)
    return result
