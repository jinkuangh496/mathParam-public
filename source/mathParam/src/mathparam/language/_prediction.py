"""Non-executing prediction declarations, table binding and source freezing."""
from collections.abc import MutableMapping
from dataclasses import dataclass, fields, replace
import ast
import hashlib
import io
import keyword
import math
import os
from pathlib import Path
import tokenize
from time import perf_counter
from unicodedata import normalize

from .. import documents as docs
from ..logging_api import get_logger
from ..model import Diagnostic, Expr, Span
from ..prediction_dependencies import explicit_sibling_imports
from ..prediction_schema import PredictionArg, PredictionCall, PredictionSource, PredictionSpec, PredictionTable
from ._expression import indexed
from ._lex import (CONSTANTS, HEADS, MAX_CHARS, PREDICTION_ALIASES, PREDICT_HEAD, RESERVED,
                   _physical_lines, _tokens, fence_regions)

log = get_logger(__name__)
MAX_PREDICTIONS = 256
MAX_PREDICTION_ARGS = 256
_FORBIDDEN_ENTRY = HEADS | RESERVED | CONSTANTS | {"question", "问题"}
ALIGN_METHODS = ("linear", "pchip", "nearest", "previous", "exact")
_ALIGN_ALIASES = {
    "linear": "linear", "线性": "linear",
    "pchip": "pchip", "保形": "pchip",
    "nearest": "nearest", "最近": "nearest",
    "previous": "previous", "前值": "previous",
    "exact": "exact", "精确": "exact",
}
_MATH_FUNCTIONS = {
    "abs": abs, "sin": math.sin, "cos": math.cos, "exp": math.exp, "log": math.log,
    "sqrt": math.sqrt, "tan": math.tan, "asin": math.asin, "acos": math.acos,
    "atan": math.atan, "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh,
    "log10": math.log10, "floor": math.floor, "ceil": math.ceil,
}


def is_context_word(token, *words: str) -> bool:
    if token.kind != "id":
        return False
    word = token.keyword
    return PREDICTION_ALIASES.get(word, word) in words


def align_method(word: str) -> str | None:
    key = word.casefold() if word.isascii() else word
    return _ALIGN_ALIASES.get(key)


def span_key(span: Span) -> tuple[int, int, int, int]:
    return span.line, span.column, span.end_line, span.end_column


def _joined_span(first: Span, last: Span) -> Span:
    return Span(first.line, first.column, last.end_line, last.end_column)


@dataclass(frozen=True, slots=True)
class FunctionSignature:
    minimum: int
    maximum: int | None

    def check(self, count: int, span: Span) -> None:
        if count < self.minimum or (self.maximum is not None and count > self.maximum):
            raise Diagnostic("E022", span, "prediction_arity")


@dataclass(frozen=True, slots=True)
class PythonInspection:
    signature: FunctionSignature
    imports_mp: bool
    # Per-module candidates for 'loss python'. No AST or callable escapes the scan.
    losses: dict[str, str]


@dataclass(frozen=True, slots=True)
class PredictionEntry:
    name: str
    source: PredictionSource
    inspection: PythonInspection


@dataclass(frozen=True, slots=True)
class ScannedPredictions:
    sources: tuple[PredictionSource, ...]
    entries: tuple[PredictionEntry, ...]
    masked: str


@dataclass(slots=True)
class ConditionDraft:
    name: str
    kind: str
    value: object
    span: Span


@dataclass(slots=True)
class TableRefDraft:
    kind: str  # "tables", "table" or "slice"
    table_id: int | None = None
    table_name: str | None = None
    start: int = 1
    stop: int | None = None
    column: str = ""
    span: Span = Span()


@dataclass(slots=True)
class ArgDraft:
    kind: str  # "number", "vector", "name", "tables" or "table_ref"
    span: Span
    value: object = None
    name: str = ""
    ref: TableRefDraft | None = None


@dataclass(slots=True)
class CallDraft:
    name: str
    args: tuple[ArgDraft, ...]
    outputs: tuple[str, ...]
    expr_span: Span
    span: Span
    on_ref: TableRefDraft | None = None
    axis: str = ""
    axis_span: Span = Span()
    method: str = ""
    scope: frozenset[int] | None = None
    table_ids: tuple[int, ...] = ()


def _cache_bag(context):
    if isinstance(context, MutableMapping):
        return context
    cache = getattr(context, "cache", None)
    return cache if isinstance(cache, MutableMapping) else None


def _decode_python(raw: bytes, span: Span) -> str:
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        return raw.decode(encoding)
    except (SyntaxError, LookupError, UnicodeDecodeError):
        raise Diagnostic("E001", span, "python_encoding") from None


def _read_source_file(path_text: str, base_dir, span: Span, cache: dict):
    if not path_text or "\0" in path_text:
        raise Diagnostic("E035", span, "path")
    try:
        candidate = Path(path_text)
    except (TypeError, ValueError, OSError):
        raise Diagnostic("E035", span, "path") from None
    if not candidate.is_absolute():
        if base_dir is None:
            raise Diagnostic("E052", span, "base_dir")
        try:
            root = Path(base_dir).absolute()
        except (TypeError, ValueError, OSError):
            raise Diagnostic("E052", span, "base_dir") from None
        candidate = root / candidate
    try:
        target = docs._local(candidate, {".py"})
    except Diagnostic as issue:
        raise Diagnostic(issue.code, span, issue.detail) from None
    if "__compiled__" not in globals():
        review = Path(__file__).resolve().parents[4] / "review"
        try:
            if target.resolve().is_relative_to(review):
                raise Diagnostic("E035", span, "path")
        except OSError:
            raise Diagnostic("E035", span, "path") from None
    if target not in cache:
        try:
            raw = docs._read(target)
        except Diagnostic as issue:
            raise Diagnostic(issue.code, span, issue.detail) from None
        except OSError:
            raise Diagnostic("E054", span, "file_data") from None
        if len(raw) > MAX_CHARS:
            raise Diagnostic("E053", span, "bytes")
        cache[target] = raw
    raw = cache[target]
    code = _decode_python(raw, span)
    filename = str(target)
    return target, raw, code, filename, hashlib.sha256(raw).hexdigest()


def _python_signature(function: ast.FunctionDef) -> FunctionSignature:
    args = function.args
    positional = [*args.posonlyargs, *args.args]
    if any(arg.arg == "context" for arg in args.posonlyargs):
        raise Diagnostic("E052", Span(), "python_context_positional_only")
    has_context = any(arg.arg == "context" for arg in positional)
    trailing_context = bool(args.args and args.args[-1].arg == "context")
    if has_context and not trailing_context:
        raise Diagnostic("E052", Span(), "python_context_position")
    call_positional = positional[:-1] if trailing_context else positional
    default_from = len(positional) - len(args.defaults)
    minimum = sum(index < default_from for index in range(len(call_positional)))
    maximum = None if args.vararg is not None else len(call_positional)
    required_keywords = [
        arg.arg for arg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True)
        if default is None and arg.arg not in ("context", "step_scale")
    ]
    if required_keywords:
        raise Diagnostic("E052", Span(), "python_keyword_only")
    return FunctionSignature(minimum, maximum)


def _imports_mp(node: ast.AST) -> bool:
    if isinstance(node, ast.Import):
        return any(alias.name == "mp" for alias in node.names)
    return isinstance(node, ast.ImportFrom) and not node.level and node.module == "mp"


def _loss_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    if isinstance(node, ast.AsyncFunctionDef):
        return "python_async_entry"
    args = node.args
    positional = args.posonlyargs + args.args
    if (len(positional) != 3 or len({arg.arg for arg in positional}) != 3 or args.vararg is not None
            or args.kwarg is not None or args.kwonlyargs):
        return "python_loss_arity"
    return ""


def _inspect_python(name: str, code: str, filename: str, first_line: int, inline: bool,
                    directive: Span, digest: str, context=None) -> PythonInspection:
    cache = _cache_bag(context)
    key = ("mathparam.prediction.python", digest, name)
    if cache is not None and key in cache:
        return cache[key]
    try:
        tree = ast.parse(code, filename=filename, mode="exec")
    except SyntaxError as exc:
        lineno = int(exc.lineno or 1)
        offset = int(exc.offset or 1)
        end_line = int(exc.end_lineno or lineno)
        end_offset = int(exc.end_offset or (offset + 1))
        message = (exc.msg or "invalid syntax").splitlines()[0]
        if inline:
            span = Span(first_line + lineno - 1, offset, first_line + end_line - 1, end_offset)
            raise Diagnostic("E057", span, f"python_syntax:{message}", related=directive) from None
        span = Span(lineno, offset, end_line, end_offset)
        detail = f"python_syntax:{filename}:{lineno}:{offset}:{message}"
        raise Diagnostic("E057", span, detail, related=directive) from None
    except (ValueError, OverflowError):
        raise Diagnostic("E057", directive, "python_invalid_source") from None
    chosen = None
    losses = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            losses[node.name] = "duplicate" if node.name in losses else _loss_signature(node)
            if node.name == name:
                chosen = node
    if chosen is None:
        raise Diagnostic("E021", directive, name)
    if isinstance(chosen, ast.AsyncFunctionDef):
        raise Diagnostic("E052", directive, "python_async_entry")
    try:
        signature = _python_signature(chosen)
    except Diagnostic as issue:
        raise Diagnostic(issue.code, directive, issue.detail) from None
    inspection = PythonInspection(signature, any(map(_imports_mp, ast.walk(tree))), losses)
    if cache is not None:
        cache[key] = inspection
    return inspection


def _source_directory(item: PredictionSource, base_dir) -> Path | None:
    if item.filename != "<inline>":
        return Path(item.filename).parent
    if base_dir is None:
        return None
    try:
        return Path(base_dir).absolute()
    except (TypeError, ValueError, OSError):
        raise Diagnostic("E052", item.span, "base_dir") from None


def _import_error_span(item: PredictionSource, request, inline: bool) -> Span:
    if inline:
        return Span(
            item.first_line + request.line - 1, request.column,
            item.first_line + request.end_line - 1, request.end_column,
        )
    return item.span


def _source_file_key(path) -> str:
    return os.path.normcase(str(Path(path).absolute()))


def _read_sibling_module(directory: Path | None, request, span: Span, file_cache: dict):
    if directory is None:
        return None
    candidate = directory / f"{request.module}.py"
    try:
        present = os.path.lexists(candidate)
    except OSError:
        present = False
    if not present:
        return None
    target, raw, code, filename, digest = _read_source_file(
        str(candidate), None, span, file_cache,
    )
    if _source_file_key(target.parent) != _source_file_key(directory):
        raise Diagnostic("E035", span, "path")
    return target, raw, code, filename, digest


def _parse_source_tree(item: PredictionSource) -> ast.AST:
    try:
        return ast.parse(item.code, filename=item.filename, mode="exec")
    except SyntaxError as exc:
        lineno = int(exc.lineno or 1)
        offset = int(exc.offset or 1)
        message = (exc.msg or "invalid syntax").splitlines()[0]
        detail = f"python_syntax:{item.filename}:{lineno}:{offset}:{message}"
        raise Diagnostic("E057", item.span, detail) from None
    except (ValueError, OverflowError):
        raise Diagnostic("E057", item.span, "python_invalid_source") from None


def _expand_dependencies(sources: list[PredictionSource], entries: list[PredictionEntry],
                         base_dir, file_cache: dict) -> None:
    module_paths: dict[str, str] = {}
    paths: dict[str, list[int]] = {}
    for index, item in enumerate(sources):
        if item.filename != "<inline>":
            paths.setdefault(_source_file_key(item.filename), []).append(index)
    cursor = 0
    while cursor < len(sources):
        item = sources[cursor]
        tree = _parse_source_tree(item)
        directory = _source_directory(item, base_dir)
        inline = item.filename == "<inline>"
        for request in explicit_sibling_imports(tree):
            span = _import_error_span(item, request, inline)
            resolved = _read_sibling_module(directory, request, span, file_cache)
            if resolved is None:
                continue
            target, raw, code, filename, digest = resolved
            key = _source_file_key(target)
            prior = module_paths.get(request.module)
            if prior is not None and prior != key:
                raise Diagnostic("E052", span, "python_import_conflict")
            indices = paths.get(key)
            if indices:
                if any(sources[index].module and sources[index].module != request.module
                       for index in indices):
                    raise Diagnostic("E052", span, "python_import_conflict")
                for index in indices:
                    if not sources[index].module:
                        sources[index] = replace(sources[index], module=request.module)
                module_paths[request.module] = key
                continue
            if len(sources) >= MAX_PREDICTIONS:
                raise Diagnostic("E053", span, "python_dependencies")
            index = len(sources)
            sources.append(PredictionSource(
                request.module, code, filename, digest, span, 1,
                role="dependency", module=request.module,
            ))
            paths[key] = [index]
            module_paths[request.module] = key
        cursor += 1
    if not entries:
        return
    by_identity = {
        (item.name, item.filename, item.digest): item
        for item in sources if item.role == "entry"
    }
    for index, entry in enumerate(entries):
        updated = by_identity.get((entry.source.name, entry.source.filename, entry.source.digest))
        if updated is not None and updated != entry.source:
            entries[index] = replace(entry, source=updated)


def scan_predictions(source: str, *, base_dir=None, phase: str = "P4", context=None) -> ScannedPredictions:
    """Freeze declared Python sources without importing or executing user code."""
    if not isinstance(source, str):
        raise Diagnostic("E001")
    if "```" not in source and "predict" not in source.lower() and "预测" not in source:
        return ScannedPredictions((), (), source)
    started = perf_counter()
    fences = fence_regions(source) if "```" in source else ()
    by_line = {fence.start_line: fence for fence in fences}
    consumed = set()
    sources = []
    entries = []
    masks = []
    file_cache = {}
    in_fence = 0
    for number, line_start, content, visible, _, _ in _physical_lines(source):
        while in_fence < len(fences) and fences[in_fence].end_line < number:
            in_fence += 1
        if in_fence < len(fences) and fences[in_fence].start_line <= number <= fences[in_fence].end_line:
            continue
        if not PREDICT_HEAD.match(visible):
            continue
        tokens = list(_tokens(visible, number, True))
        if not tokens or not is_context_word(tokens[0], "predict"):
            continue
        if len(tokens) < 2 or tokens[1].kind != "id":
            raise Diagnostic("E011", tokens[0].span, "prediction_language")
        if not is_context_word(tokens[1], "python"):
            raise Diagnostic("E052", tokens[1].span, "prediction_language")
        if phase == "P3":
            raise Diagnostic("E013", tokens[0].span, "prediction")
        if len(tokens) < 3 or tokens[2].kind != "id":
            raise Diagnostic("E011", tokens[1].span, "prediction_entry")
        if len(sources) >= MAX_PREDICTIONS:
            raise Diagnostic("E053", tokens[0].span, "predictions")
        entry_token = tokens[2]
        entry = normalize("NFC", entry_token.text)
        if (not entry.isidentifier() or keyword.iskeyword(entry)
                or entry in _FORBIDDEN_ENTRY or entry.casefold() in _FORBIDDEN_ENTRY):
            raise Diagnostic("E020", entry_token.span, entry_token.text)
        prior = next((item for item in entries if item.name == entry), None)
        if prior is not None:
            raise Diagnostic("E020", entry_token.span, entry, related=prior.source.span)
        cursor = 3
        path_token = None
        if cursor < len(tokens) and is_context_word(tokens[cursor], "from"):
            cursor += 1
            if cursor >= len(tokens) or tokens[cursor].kind != "string":
                raise Diagnostic("E011", tokens[cursor - 1].span, "prediction_source")
            path_token = tokens[cursor]
            cursor += 1
        if cursor != len(tokens):
            raise Diagnostic("E011", tokens[cursor].span, tokens[cursor].text)
        directive = _joined_span(tokens[0].span, tokens[-1].span)
        masks.append((line_start, line_start + len(content)))
        if path_token is not None:
            target, raw, code, filename, digest = _read_source_file(
                path_token.text, base_dir, path_token.span, file_cache,
            )
            first_line = 1
            inline = False
        else:
            fence = by_line.get(number + 1)
            if fence is None or fence.start_line in consumed:
                raise Diagnostic("E002", directive, "fence")
            consumed.add(fence.start_line)
            code = source[fence.code_start:fence.code_end]
            digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
            filename = "<inline>"
            first_line = fence.start_line + 1
            inline = True
            masks.append((fence.start_offset, fence.content_end_offset))
        inspection = _inspect_python(entry, code, filename, first_line, inline, directive, digest, context)
        item = PredictionSource(entry, code, filename, digest, directive, first_line)
        sources.append(item)
        entries.append(PredictionEntry(entry, item, inspection))
    _expand_dependencies(sources, entries, base_dir, file_cache)
    for fence in fences:
        if fence.start_line not in consumed:
            raise Diagnostic("E010", fence.span, "prediction_fence")
    if not sources:
        return ScannedPredictions((), (), source)
    masked = list(source)
    for start, stop in sorted(masks):
        for index in range(max(0, start), min(len(masked), stop)):
            if masked[index] not in "\r\n":
                masked[index] = " "
    log.debug("prediction sources=%d elapsed=%.6f", len(sources), perf_counter() - started)
    return ScannedPredictions(tuple(sources), tuple(entries), "".join(masked))


def _fold_constant(expr: Expr, definitions: dict[str, Expr], seen: set[str]) -> float:
    if expr.op == "number":
        return float(expr.value)
    if expr.op == "name":
        name = expr.value
        if name not in definitions:
            raise Diagnostic("E052", expr.span, "prediction_constant")
        if name in seen:
            raise Diagnostic("E027", expr.span, name)
        seen.add(name)
        try:
            return _fold_constant(definitions[name], definitions, seen)
        finally:
            seen.remove(name)
    values = []
    for item in expr.args:
        values.append(_fold_constant(item, definitions, seen))
    try:
        if expr.op == "+":
            result = values[0] if len(values) == 1 else values[0] + values[1]
        elif expr.op == "-":
            result = -values[0] if len(values) == 1 else values[0] - values[1]
        elif expr.op == "*":
            result = values[0] * values[1]
        elif expr.op == "/":
            result = values[0] / values[1]
        elif expr.op == "^":
            result = math.pow(values[0], values[1])
        elif expr.op in _MATH_FUNCTIONS and len(values) == 1:
            result = _MATH_FUNCTIONS[expr.op](values[0])
        else:
            raise Diagnostic("E052", expr.span, "prediction_constant")
    except Diagnostic:
        raise
    except (ArithmeticError, ValueError, OverflowError):
        raise Diagnostic("E026", expr.span, "prediction_constant") from None
    if not math.isfinite(result):
        raise Diagnostic("E026", expr.span, "prediction_constant")
    return float(result)


def _constant_value(name: str, block, definitions: dict[str, Expr], parameters) -> float | tuple[float, ...]:
    if name in block.arrays:
        if any(p.name.startswith(name + "[") for p in parameters):
            raise Diagnostic("E052", block.declarations.get(name, Span()), "parameter_constant")
        axes = block.arrays[name]
        if len(axes) != 1:
            raise Diagnostic("E028", block.declarations.get(name, Span()), name)
        values = []
        for coordinate in axes[0]:
            key = indexed(name, (coordinate,))
            node = definitions.get(key)
            if node is None:
                raise Diagnostic("E052", block.declarations.get(name, Span()), "prediction_constant")
            values.append(_fold_constant(node, definitions, set()))
        return tuple(values)
    node = definitions.get(name)
    if node is None:
        raise Diagnostic("E052", block.declarations.get(name, Span()), "prediction_constant")
    return _fold_constant(node, definitions, set())


class PredictionState:
    """Mutable parse state that finalizes into one immutable PredictionSpec."""

    def __init__(self, scan: ScannedPredictions, *, step_scale: float = 1.0):
        self.scan = scan
        self.step_scale = step_scale
        self.entries = {item.name: item for item in scan.entries}
        self.calls: list[CallDraft] = []
        self.strings: dict[str, str] = {}
        self.loss_entry = ""
        self.loss_span = Span()
        self.use_mp = False
        self.meta_by_table_index: dict[int, tuple[tuple[str, float | str | tuple[float, ...]], ...]] = {}
        self.meta_spans: dict[tuple[int, str], Span] = {}
        self.total_by_table: dict[int, int] = {}
        self.selection_by_table: dict[int, tuple[int, int | None]] = {}
        self.fit_scopes: dict[tuple[int, int, int, int], frozenset[int]] = {}
        self.finalized = False

    def is_entry_token(self, token) -> bool:
        return token.kind == "id" and normalize("NFC", token.text) in self.entries

    def entry_name(self, token) -> str:
        return normalize("NFC", token.text)

    def is_entry_name(self, name: str) -> bool:
        return normalize("NFC", name) in self.entries

    def entry_span(self, name: str) -> Span:
        return self.entries[normalize("NFC", name)].source.span

    def add_call(self, call: CallDraft) -> None:
        if len(self.calls) >= MAX_PREDICTIONS:
            raise Diagnostic("E053", call.span, "predictions")
        self.calls.append(call)

    def _bind_module_options(self, block) -> None:
        # The worker loads a file only once even if it exposes several predictors.
        active = {call.name for call in self.calls}
        modules = {(entry.source.filename, entry.source.digest): entry
                   for entry in self.scan.entries if entry.name in active}
        self.use_mp = any(entry.inspection.imports_mp for entry in modules.values())
        if self.calls and not self.use_mp:
            for source in self.scan.sources:
                if source.role != "dependency":
                    continue
                if any(map(_imports_mp, ast.walk(ast.parse(source.code)))):
                    self.use_mp = True
                    break
        if self.strings and not self.calls:
            name = next(iter(self.strings))
            raise Diagnostic("E052", block.declarations[name], "prediction_string")
        if not self.loss_entry:
            return
        name = self.loss_entry
        matches = [entry for entry in modules.values() if name in entry.inspection.losses]
        if not matches:
            raise Diagnostic("E021", self.loss_span, name)
        entry = matches[0]
        issue = entry.inspection.losses[name]
        if len(matches) != 1 or issue == "duplicate" or name in active:
            raise Diagnostic("E020", self.loss_span, name, related=entry.source.span)
        if issue:
            code = "E022" if issue == "python_loss_arity" else "E052"
            raise Diagnostic(code, self.loss_span, issue, related=entry.source.span)

    def _condition_value(self, condition: ConditionDraft, index: int, block) -> float | str | tuple[float, ...]:
        total = len(block.tables)
        if condition.kind == "string":
            return condition.value
        if condition.kind == "number":
            return float(condition.value)
        if condition.kind == "array":
            return tuple(map(float, condition.value))
        if condition.kind == "values":
            values = tuple(float(value) for value in condition.value)
            if len(values) != total or not total:
                raise Diagnostic("E028", condition.span, "condition_length")
            return values[index]
        name = normalize("NFC", condition.value)
        if name in self.strings:
            return self.strings[name]
        if name in block.arrays:
            axes = block.arrays[name]
            if len(axes) != 1 or any(p.name.startswith(name + "[") for p in block.parameters):
                raise Diagnostic("E052", condition.span, "condition_vector")
            values = []
            for coordinate in axes[0]:
                node = block.definitions.get(indexed(name, (coordinate,)))
                if node is None:
                    raise Diagnostic("E052", condition.span, "condition_vector")
                values.append(_fold_constant(node, block.definitions, set()))
            if len(values) != total or not total:
                raise Diagnostic("E028", condition.span, "condition_length")
            return values[index]
        if name in block.definitions:
            return _fold_constant(block.definitions[name], block.definitions, set())
        raise Diagnostic("E021", condition.span, name)

    def _resolve_ref(self, ref: TableRefDraft, block, names_by_key: dict[str, list[int]]) -> int:
        if ref.kind == "tables":
            return 0
        if ref.table_id is None:
            key = normalize("NFC", ref.table_name or "")
            matches = names_by_key.get(key, [])
            if not matches:
                raise Diagnostic("E021", ref.span, key)
            if len(matches) > 1:
                raise Diagnostic("E020", ref.span, key)
            ref.table_id = matches[0]
        if not 1 <= ref.table_id <= len(block.tables):
            raise Diagnostic("E028", ref.span, ref.table_id)
        if ref.kind == "slice":
            total = len(block.tables[ref.table_id - 1].rows)
            if ref.start < 1 or (ref.stop is not None and (ref.stop < ref.start or ref.stop > total)):
                raise Diagnostic("E028", ref.span, "table_slice")
        return ref.table_id

    def finalize(self, block) -> None:
        if self.finalized:
            return
        self._bind_module_options(block)
        names_by_key = {}
        for index, table in enumerate(block.tables, 1):
            self.total_by_table[index] = len(table.rows)
            if table.name:
                names_by_key.setdefault(normalize("NFC", table.name), []).append(index)
        for index, table in enumerate(block.tables):
            meta = []
            seen = {}
            for condition in table.conditions:
                if condition.name in seen:
                    raise Diagnostic("E020", condition.span, condition.name, related=seen[condition.name])
                seen[condition.name] = condition.span
                if condition.name in table.columns:
                    related = table.column_spans[table.columns.index(condition.name)]
                    raise Diagnostic("E020", condition.span, condition.name, related=related)
                for parameter in block.parameters:
                    if parameter.name == condition.name:
                        raise Diagnostic("E020", condition.span, condition.name, related=parameter.span)
                value = self._condition_value(condition, index, block)
                if not isinstance(value, (str, tuple)) and not math.isfinite(value):
                    raise Diagnostic("E026", condition.span, condition.name)
                meta.append((condition.name, value))
                self.meta_spans[(index, condition.name)] = condition.span
            self.meta_by_table_index[index] = tuple(meta)
        if self.calls and not block.tables:
            raise Diagnostic("E031", self.calls[0].span, "prediction_table")
        for call in self.calls:
            explicit = set()
            for arg in call.args:
                if arg.kind == "table_ref" and arg.ref is not None:
                    if arg.ref.kind == "tables":
                        continue
                    explicit.add(self._resolve_ref(arg.ref, block, names_by_key))
            has_directory = any(arg.kind == "tables" for arg in call.args)
            if call.on_ref is not None:
                selected = self._resolve_ref(call.on_ref, block, names_by_key)
                selection = (call.on_ref.start, call.on_ref.stop)
                prior = self.selection_by_table.get(selected)
                if prior is not None and prior != selection:
                    raise Diagnostic("E052", call.span, "table_selection_conflict")
                self.selection_by_table[selected] = selection
                scope = frozenset((selected,))
            elif explicit and not has_directory:
                scope = frozenset(explicit)
            else:
                scope = frozenset(range(1, len(block.tables) + 1))
            call.scope = scope
            self.fit_scopes[span_key(call.expr_span)] = scope
        self.finalized = True

    def row_slice(self, table_index: int) -> tuple[int, int | None] | None:
        """Return the zero-based start and exclusive stop for an on-selected table."""
        selected = self.selection_by_table.get(table_index)
        if selected is None:
            return None
        start, stop = selected
        return start - 1, stop

    def has_row_selection(self) -> bool:
        return bool(self.selection_by_table)

    def allows_fit(self, fit, table_index: int) -> bool:
        if fit.expr.op != "prediction":
            return True
        scope = self.fit_scopes.get(span_key(fit.expr.span))
        return scope is None or table_index in scope

    def argument_names(self) -> list[Expr]:
        result = []
        for call in self.calls:
            for arg in call.args:
                if arg.kind == "name":
                    result.append(Expr("name", arg.name, span=arg.span))
        return result

    def build_spec(self, block, tables, parameters, definitions) -> PredictionSpec | None:
        by_name = {parameter.name: parameter for parameter in parameters}
        for parameter in parameters:
            if parameter.name in self.entries:
                entry = self.entries[parameter.name]
                raise Diagnostic("E020", parameter.span, parameter.name, related=entry.source.span)
        for index, meta in self.meta_by_table_index.items():
            for key, _ in meta:
                if key in by_name:
                    raise Diagnostic("E020", self.meta_spans[(index, key)], key,
                                     related=by_name[key].span)
        if not self.calls:
            return None
        definition_map = dict(definitions)
        all_definitions = {**block.definitions, **definition_map}
        blocks = {table.index: table for table in tables}
        spec_tables = []
        for table in tables:
            selected = self.selection_by_table.get(table.index, (1, None))
            spec_tables.append(PredictionTable(
                id=table.index,
                meta=self.meta_by_table_index.get(table.index - 1, ()),
                start=selected[0],
                stop=selected[1],
                total=self.total_by_table.get(table.index, len(table.rows)),
            ))
        calls = []
        for draft in self.calls:
            key = span_key(draft.expr_span)
            bound = []
            for table in tables:
                if draft.scope is not None and table.index not in draft.scope:
                    continue
                if any(fit.expr.op == "prediction" and span_key(fit.expr.span) == key
                       and fit.column in draft.outputs for fit in table.fits):
                    bound.append(table.index)
            if not bound:
                raise Diagnostic("E031", draft.span, "prediction_table")
            draft.table_ids = tuple(bound)
            entry = self.entries[draft.name]
            entry.inspection.signature.check(len(draft.args), draft.span)
            resolved = []
            for arg in draft.args:
                if arg.kind == "number":
                    resolved.append(PredictionArg("constant", value=float(arg.value), span=arg.span))
                elif arg.kind == "vector":
                    resolved.append(PredictionArg(
                        "constant", value=tuple(float(value) for value in arg.value), span=arg.span,
                    ))
                elif arg.kind == "tables":
                    resolved.append(PredictionArg("tables", span=arg.span))
                elif arg.kind == "table_ref" and arg.ref is not None:
                    ref = arg.ref
                    if ref.table_id is None or not 1 <= ref.table_id <= len(tables):
                        raise Diagnostic("E028", ref.span, "table_slice")
                    if ref.kind == "table":
                        resolved.append(PredictionArg("table", table_id=ref.table_id, span=ref.span))
                    else:
                        resolved.append(PredictionArg(
                            "slice", name=ref.column, table_id=ref.table_id,
                            start=ref.start, stop=ref.stop, span=ref.span,
                        ))
                elif arg.kind == "name":
                    name = arg.name
                    if name in block.columns:
                        resolved.append(PredictionArg("column", name=name, span=arg.span))
                    elif name in by_name:
                        resolved.append(PredictionArg("parameter", name=name, span=arg.span))
                    elif name in self.strings:
                        resolved.append(PredictionArg(
                            "constant", name=name, value=self.strings[name], span=arg.span,
                        ))
                    else:
                        value = _constant_value(name, block, all_definitions, parameters)
                        resolved.append(PredictionArg(
                            "constant", name=name, value=value, span=arg.span,
                        ))
                else:
                    raise Diagnostic("E011", arg.span, "prediction_argument")
            kinds = [arg.kind for arg in resolved]
            if kinds.count("tables") > 1:
                raise Diagnostic("E052", draft.span, "prediction_data_mix")
            explicit = any(kind in ("table", "slice") for kind in kinds)
            columns = "column" in kinds
            directory = "tables" in kinds
            if (directory and (explicit or columns)) or (explicit and columns):
                raise Diagnostic("E052", draft.span, "prediction_data_mix")
            protected = {}
            for table_id in set(bound) | {arg.table_id for arg in resolved if arg.table_id}:
                table = blocks[table_id]
                protected[table_id] = (
                    {fit.column for fit in table.fits},
                    {fit.weight for fit in table.fits if fit.weight},
                )
            for arg in resolved:
                if arg.kind == "column":
                    for table_id in bound:
                        table = blocks[table_id]
                        if arg.name not in table.columns:
                            raise Diagnostic("E021", arg.span, arg.name)
                        if arg.name in protected[table_id][0] | protected[table_id][1]:
                            raise Diagnostic("E023", arg.span, arg.name)
                elif arg.kind == "slice" and arg.name:
                    table = blocks[arg.table_id]
                    if arg.name not in table.columns:
                        raise Diagnostic("E021", arg.span, arg.name)
                    if arg.name in protected[arg.table_id][0] | protected[arg.table_id][1]:
                        raise Diagnostic("E023", arg.span, arg.name)
            if draft.axis:
                for table_id in bound:
                    table = blocks[table_id]
                    if draft.axis not in table.columns:
                        raise Diagnostic("E021", draft.axis_span, draft.axis)
                    if draft.axis in protected[table_id][0] | protected[table_id][1]:
                        raise Diagnostic("E023", draft.axis_span, draft.axis)
                method = draft.method or "linear"
            else:
                method = ""
            calls.append(PredictionCall(
                name=draft.name,
                args=tuple(resolved),
                outputs=draft.outputs,
                table_ids=tuple(bound),
                axis=draft.axis,
                method=method,
                span=draft.span,
            ))
        log.debug("prediction binding calls=%d tables=%d mp=%s strings=%d custom_loss=%s",
                  len(calls), len(spec_tables), self.use_mp, len(self.strings), bool(self.loss_entry))
        kwargs = {"sources": self.scan.sources, "calls": tuple(calls), "tables": tuple(spec_tables),
                  "strings": tuple(self.strings.items()), "loss_entry": self.loss_entry, "use_mp": self.use_mp}
        if "step_scale" in {field.name for field in fields(PredictionSpec)}:
            kwargs["step_scale"] = float(self.step_scale)
        if self.use_mp:
            kwargs["context_derived"] = tuple(name for name, _ in definitions if name in block.derived_names)
        return PredictionSpec(**kwargs)
