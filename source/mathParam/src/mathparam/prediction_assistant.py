"""Build an editable inline prediction for one question, without running code or opening files."""
from __future__ import annotations

import ast
from dataclasses import dataclass
import json
import keyword
import re
from time import perf_counter
from unicodedata import normalize

from .language import book_blocks
from .language._expression import Names
from .language._lex import (
    FUNCTIONS, MAX_CHARS, PARAM_METADATA, SCIENCE_FUNCTIONS, SYSTEM_WORDS,
    Token, _physical_lines, fence_regions, statements,
)
from .language._prediction import (
    PredictionState, ScannedPredictions, _FORBIDDEN_ENTRY, is_context_word,
)
from .language._syntax import Block, KINDS, Statement, TableDraft
from .logging_api import get_logger
from .model import Diagnostic

log = get_logger(__name__)

# Source comments are inserted once, in the editor language at the time of the action.
_HINTS = {
    "zh_CN": (
        "每张拟合表调用一次。用模型计算替换下面的异常，按示例返回预测值。",
        "输入是按表、行、响应排列的只读一维数组，已对齐并筛除缺测。返回有限非负标量，越小越好。",
    ),
    "zh_TW": (
        "每張擬合表呼叫一次。請用模型計算取代下方例外，依範例回傳預測值。",
        "輸入為依表、列、響應排列的唯讀一維陣列，已對齊並排除缺測。回傳有限非負純量，越小越好。",
    ),
    "en_US": (
        "Called once per fitted table. Replace the exception with your model and return predictions as shown.",
        "Aligned, masked, read-only 1-D arrays in table, row, response order. Return a finite nonnegative scalar to minimize.",
    ),
    "ja_JP": (
        "各表につき1回呼び出します。例外をモデル計算に置き換え、例のように予測値を返してください。",
        "入力は整列・マスク済みの読み取り専用1次元配列で、表、行、応答の順です。最小化する有限の非負スカラーを返します。",
    ),
    "es_ES": (
        "Una llamada por tabla ajustada. Sustituya la excepción por el cálculo y devuelva las predicciones como se indica.",
        "Vectores alineados y filtrados de solo lectura en orden de tabla, fila y respuesta. Devuelva un escalar finito no negativo que se minimizará.",
    ),
    "de_DE": (
        "Ein Aufruf je angepasster Tabelle. Ersetzen Sie die Ausnahme durch Ihr Modell und geben Sie die Vorhersagen wie gezeigt zurück.",
        "Abgeglichene, gefilterte 1D-Arrays mit Lesezugriff in der Reihenfolge Tabelle, Zeile, Zielgröße. Geben Sie einen endlichen, nichtnegativen Skalar zur Minimierung zurück.",
    ),
    "fr_FR": (
        "Un appel par table ajustée. Remplacez l’exception par le calcul et renvoyez les prédictions comme indiqué.",
        "Vecteurs alignés et filtrés en lecture seule, par table, ligne et réponse. Renvoyez un scalaire fini positif ou nul à minimiser.",
    ),
    "pt_BR": (
        "Uma chamada por tabela ajustada. Substitua a exceção pelo cálculo e retorne as previsões conforme o exemplo.",
        "Vetores alinhados e filtrados somente para leitura, por tabela, linha e resposta. Retorne um escalar finito não negativo a minimizar.",
    ),
    "ko_KR": (
        "적합할 표마다 한 번 호출합니다. 예외를 모델 계산으로 바꾸고 예시처럼 예측값을 반환하세요.",
        "정렬 및 마스킹된 읽기 전용 1차원 배열이며 표, 행, 응답 순입니다. 최소화할 유한한 음이 아닌 스칼라를 반환하세요.",
    ),
    "ru_RU": (
        "Один вызов для каждой таблицы подгонки. Замените исключение расчётом модели и верните прогноз, как в примере.",
        "Выровненные и отфильтрованные векторы доступны только для чтения в порядке таблица, строка, отклик. Верните конечный неотрицательный скаляр для минимизации.",
    ),
}
_OTHER_TASKS = {"minimize", "maximize", "solve", "show", "显示", "note", "说明",
                "input", "待补", *SYSTEM_WORDS, *SYSTEM_WORDS.values()}
_MP_ATTRIBUTES = {"current", "table", "params", "given", "derived", "meta", "obs", "names",
                  "question", "curve", "grid"}
_DECLARATIONS = KINDS | {"row", "group", "permutation", "paramnames", "given", "let"}


@dataclass
class _Target:
    outputs: tuple[str, ...]
    weights: tuple[str, ...] = ()
    entry: str = ""
    axis: str = ""


def _read_table(tokens: list[Token], block: Block) -> None:
    """Keep recognized headers while the user is still entering a table's rows."""
    reader = Statement(tokens, block)
    prior = len(block.tables)
    try:
        reader.read(first=False)
    except Diagnostic as exc:
        # An explicit header may end at ')' or have an empty '[ ]'. Never
        # invent observations or discard a syntax error inside a real row.
        if (len(block.tables) != prior + 1 or not block.tables[-1].columns
                or reader.token.kind != "end" or block.tables[-1].rows
                or not ((exc.code == "E011" and tokens[-2].kind == ")")
                        or (exc.code == "E031" and tokens[-3].kind == "["))):
            raise


def _default_response(tables: list[TableDraft]) -> str:
    responses = set()
    for table in tables:
        columns = set(table.columns)
        if {"x", "y"} <= columns:
            responses.add("z" if "z" in columns else "y")
        elif not {"time", "disp"} <= columns:
            return ""
        if {"time", "disp"} <= columns:
            responses.add("disp")
    return responses.pop() if len(responses) == 1 else ""


def _target(fit: list[Token] | None, block: Block) -> _Target | None:
    if not fit:
        response = _default_response(block.tables)
        return _Target((response,)) if response else None

    reader = Statement(fit, block)
    head = reader.take()
    outputs = []
    while True:
        name, span = reader.fit_column()
        weight, location = reader.fit_column() if reader.word("weight") else (None, None)
        outputs.append((name, weight, span, location))
        if not reader.eat(","):
            break
    reader.need("=")
    if reader.token.kind == "end":
        return _Target(tuple(x[0] for x in outputs), tuple(x[1] for x in outputs if x[1]))

    # Only an entire zero-argument call is eligible. Let the DSL validate all
    # suffixes, including a selected table, a weight or a non-default method.
    rhs = fit[reader.pos:reader.pos + 3]
    if ([t.kind for t in rhs] != ["id", "(", ")"]
            or rhs[0].keyword in FUNCTIONS | SCIENCE_FUNCTIONS):
        return None
    reader.prediction_fit(head, outputs)
    call = block.prediction.calls[0]
    ref = call.on_ref
    if ref:
        block.tables = [t for i, t in enumerate(block.tables, 1)
                        if i == ref.table_id or (ref.table_name and t.name == ref.table_name)]
    return _Target(call.outputs, tuple(f.weight for f in block.fits if f.weight), call.name, call.axis)


def _identifier(name: str) -> bool:
    # Python normalizes identifiers to NFKC. Use a mapping key instead whenever
    # a DSL spelling would change or would not be a valid Python identifier.
    return (name.isidentifier() and not keyword.iskeyword(name) and name != "__debug__"
            and normalize("NFKC", name) == name)


def _quote(name: str) -> str:
    return json.dumps(name, ensure_ascii=False)


def _python(entry, target, tables, categories, hint):
    used = {"mp", "t", "NotImplementedError", "axis", "start", "step", entry}

    def local(name, fallback):
        candidate = name if _identifier(name) and name not in used else fallback
        while candidate in used:
            candidate += "_"
        used.add(candidate)
        return candidate

    lines = ["import mp", "", "", f"def {entry}():", "    t = mp.current"]
    for namespace, names in categories.items():
        for i, name in enumerate(names, 1):
            alias = local(name, f"{namespace}_{i}")
            access = "t" if namespace == "column" else f"mp.{namespace}"
            lines.append(f"    {alias} = {access}[{_quote(name)}]")

    # Illustrate the alternate accessors without reading observations as input.
    if tables:
        named = f"    mp.table[{_quote(tables[0].name)}]" if tables[0].name else ""
        lines.append(f"    # t.id    t.meta    mp.table[1]{named}")
    example = next((n for names in categories.values() for n in names
                    if _identifier(n) and n not in _MP_ATTRIBUTES and not n.startswith("_")), "")
    if example:
        lines.append(f"    # mp.{example}    mp.names[{_quote(example)}]")
    lines.append(f"    # observed = mp.obs[{_quote(target.outputs[0])}]")
    lines.extend(["", f"    # {hint}", "    raise NotImplementedError"])

    values = [(name, local(name, f"prediction_{i}")) for i, name in enumerate(target.outputs, 1)]
    mapping = "{" + ", ".join(f"{_quote(name)}: {alias}" for name, alias in values) + "}"
    if target.axis:
        if all(_identifier(name) for name, _ in values):
            args = ", ".join(f"{name}={alias}" for name, alias in values)
        else:
            args = "**" + mapping
        # These positional arguments cannot also be passed as output keywords.
        curve = ('{"axis": axis, "values": ' + mapping + "}" if "axis" in target.outputs
                 else f"mp.curve(axis, {args})")
        grid = ('{"start": start, "step": step, "values": ' + mapping + "}"
                if {"start", "step"}.intersection(target.outputs) else f"mp.grid(start, step, {args})")
        lines.extend([f"    # return {curve}", f"    # return {grid}"])
    else:
        lines.append("    # return " + (values[0][1] if len(values) == 1 else mapping))
    return lines


def _score(name, hint):
    return [f"def {name}(observed, predicted, weights):", f"    # {hint}", "    raise NotImplementedError"]


def _has_entry(code, entry, loss):
    """Never append a second definition over a user's binding, including an import."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, OverflowError):
        return False
    if loss and any(
        (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == loss)
        or (isinstance(node, ast.Name) and node.id == loss and isinstance(node.ctx, ast.Store))
        or (isinstance(node, ast.alias) and (node.asname or node.name.split(".")[0]) in {loss, "*"})
        for node in ast.walk(tree)
    ):
        return False
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == entry]
    if len(functions) != 1:
        return False
    args = functions[0].args
    return (len(args.posonlyargs) + len(args.args) <= len(args.defaults)
            and all(v is not None for v in args.kw_defaults))


def _build(text: str, language: str) -> str:
    block = Block(Names("P7"), allow_plan=True, prediction=PredictionState(ScannedPredictions((), (), "")))
    predict = fit = first_table = None
    given, derived = [], []
    for tokens in statements(text, phase="P7"):
        head = tokens[0]
        word = head.keyword
        if word in _OTHER_TASKS:
            return text
        if is_context_word(head, "predict"):
            if (predict or len(tokens) > 4 or (len(tokens) > 2 and not is_context_word(tokens[1], "python"))
                    or (len(tokens) == 4 and tokens[2].kind != "id")):
                return text  # Multiple entries, another language or an external source.
            predict = tokens
        elif word == "fit":
            if fit:
                return text
            fit = tokens
        elif word == "table":
            _read_table(tokens, block)
            first_table = first_table or head
        elif word in _DECLARATIONS or is_context_word(head, "loss", "error"):
            Statement(tokens, block).read(first=False)
            if word == "given":
                given.append(normalize("NFC", tokens[1].text))
            elif word == "let" and tokens[1].keyword not in PARAM_METADATA:
                derived.append(normalize("NFC", tokens[1].text))

    fences = fence_regions(text)
    if fences and (len(fences) != 1 or not predict or fences[0].start_line != predict[0].span.line + 1):
        return text
    target = _target(fit, block)
    if target is None or (first_table and not block.tables):
        return text
    outputs = set(target.outputs)
    required = outputs | set(target.weights)
    if target.axis:
        required.add(target.axis)
    if (len(outputs) != len(target.outputs) or outputs.intersection(target.weights)
            or (target.axis and target.axis in outputs.union(target.weights))
            or any(not required.issubset(t.columns) for t in block.tables)):
        return text

    params = [p.name for p in block.parameters] + [name for name, _ in block.param_data.get("names", ())]
    loss = block.prediction.loss_entry
    header = normalize("NFC", predict[2].text) if predict and len(predict) == 4 else ""
    entry = header or target.entry
    if not entry:
        entry = "creep" if "disp" in outputs else "response"
        while entry in block.declarations or entry in params or entry == loss:
            entry += "_"
    if ((target.entry and target.entry != entry) or not _identifier(entry)
            or entry.casefold() in _FORBIDDEN_ENTRY or entry in {"mp", "NotImplementedError", *params}
            or (loss and (not _identifier(loss) or loss in {entry, "mp", "NotImplementedError"}))):
        return text

    tables = block.tables
    columns, meta = [], []
    if tables:
        # A zero-argument entry is reused across fitted tables. Only access
        # fields that exist for every call and exclude observed/weight columns.
        common = set.intersection(*(set(t.columns) for t in tables)) - outputs - set(target.weights)
        shared = set.intersection(*({c.name for c in t.conditions} for t in tables))
        columns = [c for c in tables[0].columns if c in common]
        meta = [c.name for c in tables[0].conditions if c.name in shared]
    if not target.entry and "disp" in outputs and "time" in columns:
        target.axis = "time"
    hints = _HINTS.get(language, _HINTS["en_US"])
    fence = fences[0] if fences else None
    existing = text[fence.code_start:fence.code_end] if fence else ""
    has_code = any(line.strip() and not line.lstrip().startswith("#") for line in existing.splitlines())
    module = []
    if has_code:
        if not header or (target.entry and not loss) or not _has_entry(existing, entry, loss):
            return text
    else:
        categories = dict(params=params, given=given, derived=derived, meta=meta, column=columns)
        module = _python(entry, target, tables, categories, hints[0])
    if loss:
        module.extend(["", "", *_score(loss, hints[1])])

    return _insert(text, fit, first_table, predict, header, entry, target, fence, module)


def _insert(text, fit, first_table, predict, header, entry, target, fence, module):
    """Splice only new tokens or whole lines using the lexer's original coordinates."""
    call = entry + "()" + (" align time linear" if target.axis and not target.entry else "")
    nl = next((m.group() for m in re.finditer(r"\r\n?|\n", text)), "\n")
    lines = [text[start:end] for _, start, _, _, end, _ in _physical_lines(text)]
    lines[0] = lines[0].removeprefix("\ufeff")
    anchor = (fit[0] if fit else first_table).span.line - 1
    indent = lines[anchor][:len(lines[anchor]) - len(lines[anchor].lstrip(" \t"))]
    if fit and not target.entry:
        line = fit[-1].span.line - 1
        pos = fit[-1].span.column - 1
        lines[line] = lines[line][:pos] + " " + call + lines[line][pos:]
    if predict:
        line = predict[0].span.line - 1
        if not header:
            pos = predict[-1].span.column - 1
            suffix = " " + entry if len(predict) == 3 else " python " + entry
            lines[line] = lines[line][:pos] + suffix + lines[line][pos:]
        if fence:
            if module:
                lines[fence.end_line - 1] = nl.join(module) + nl + lines[fence.end_line - 1]
        else:
            content = lines[line].rstrip("\r\n")
            ending = lines[line][len(content):]
            lines[line] = content + (ending or nl) + nl.join(["```", *module, "```"]) + ending
    before = []
    if not predict:
        before.extend([indent + "predict python " + entry, "```", *module, "```"])
    if not fit:
        before.append(f"{indent}fit {target.outputs[0]} = {call}")
    if before:
        lines[anchor] = nl.join(before) + nl + lines[anchor]
    return ("\ufeff" if text.startswith("\ufeff") else "") + "".join(lines)


def generate(source: str, block: int, *, language: str = "zh_CN") -> str:
    """Return the entire notebook with a scaffold in the one-based question.

    An ambiguous, already complete or protected draft is returned unchanged.
    The caller owns diff/confirmation and the usual check and trust sequence.
    """
    started = perf_counter()
    log.debug("prediction scaffold started block=%s", block)
    try:
        if not isinstance(source, str):
            raise TypeError("source")
        blocks = book_blocks(source)
        if type(block) is not int or not 1 <= block <= len(blocks):
            raise ValueError("block")
        start = sum(len(text) for _, text in blocks[:block - 1])
        original = blocks[block - 1][1]
        replacement = _build(original, language)
        if len(source) - len(original) + len(replacement) > MAX_CHARS:
            raise Diagnostic("E013")
    except Diagnostic as exc:
        log.debug("prediction scaffold skipped code=%s line=%d elapsed=%.6f",
                  exc.code, exc.span.line, perf_counter() - started)
        return source
    except Exception:
        log.exception("prediction scaffold failed elapsed=%.6f", perf_counter() - started)
        raise
    log.debug("prediction scaffold block=%d changed=%s elapsed=%.6f",
              block, replacement != original, perf_counter() - started)
    if replacement == original:
        return source
    return source[:start] + replacement + source[start + len(original):]
