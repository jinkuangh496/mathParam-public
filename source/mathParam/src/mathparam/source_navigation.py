"""Pure Python source indexing for definition jumps and fold ranges.

Public interface: ``index_source``, ``resolve_definition``, ``identifier_at``,
``fold_blocks`` and the immutable ``DefinitionTarget`` / ``FoldBlock`` records.
"""
from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
import io
from pathlib import PurePosixPath
import tokenize

from .logging_api import get_logger

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Identifier:
    name: str
    line: int
    column: int
    end_column: int


@dataclass(frozen=True, slots=True)
class DefinitionTarget:
    source_index: int
    name: str
    qualname: str
    kind: str
    line: int
    column: int
    end_column: int


@dataclass(frozen=True, slots=True)
class FoldBlock:
    name: str
    qualname: str
    kind: str
    header_line: int
    start_line: int
    end_line: int

    @property
    def key(self) -> tuple[int, int]:
        return self.start_line, self.end_line

    def contains(self, line: int) -> bool:
        return self.start_line <= line <= self.end_line


@dataclass(frozen=True, slots=True)
class _Definition:
    node: ast.AST
    name: str
    qualname: str
    kind: str
    parent: int | None
    parent_class: int | None
    target: DefinitionTarget
    body_start: tuple[int, int] | None


@dataclass(frozen=True, slots=True)
class _Import:
    module: str
    symbol: str
    level: int


def _field(source, name: str, default=None):
    if isinstance(source, Mapping):
        return source.get(name, default)
    return getattr(source, name, default)


def _line_texts(code: str) -> list[str]:
    return code.splitlines()


def _char_column(line: str, byte_column: int) -> int:
    prefix = line.encode("utf-8")[:max(0, int(byte_column))]
    return len(prefix.decode("utf-8", errors="ignore"))


def _iter_tokens(code: str):
    try:
        yield from tokenize.generate_tokens(io.StringIO(code).readline)
    except (IndentationError, SyntaxError, tokenize.TokenError):
        return


def identifier_at(code: str, line: int, column: int) -> Identifier | None:
    """Return the Python name containing a 0-based character position."""
    if not isinstance(code, str) or type(line) is not int or line < 1:
        return None
    if type(column) is not int or column < 0:
        return None
    names = []
    for token in _iter_tokens(code):
        if token.type != tokenize.NAME or token.start[0] != line:
            continue
        start, end = token.start[1], token.end[1]
        names.append(Identifier(token.string, line, start, end))
        if start <= column < end:
            return names[-1]
    for item in names:
        if item.end_column == column:
            return item
    return None


def _line_tokens(code: str, line: int):
    result = []
    for token in _iter_tokens(code):
        if token.start[0] > line:
            break
        if token.start[0] != line:
            continue
        if token.type == tokenize.NAME or (
            token.type == tokenize.OP and token.string == "."
        ):
            result.append(token)
    return result


def _dotted_chain(code: str, line: int, column: int):
    tokens = _line_tokens(code, line)
    selected = None
    for index, token in enumerate(tokens):
        if token.type != tokenize.NAME:
            continue
        if token.start[1] <= column < token.end[1]:
            selected = index
            break
    if selected is None:
        for index, token in enumerate(tokens):
            if token.type == tokenize.NAME and token.end[1] == column:
                selected = index
                break
    if selected is None or tokens[selected].type != tokenize.NAME:
        return ()
    left = selected
    while left >= 2 and tokens[left - 1].string == "." and tokens[left - 2].type == tokenize.NAME:
        left -= 2
    right = selected
    while right + 2 < len(tokens) and tokens[right + 1].string == "." \
            and tokens[right + 2].type == tokenize.NAME:
        right += 2
    return tuple(
        Identifier(token.string, line, token.start[1], token.end[1])
        for token in tokens[left:right + 1]
        if token.type == tokenize.NAME
    )


def _statement_blocks(node: ast.AST):
    if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While)):
        yield node.body
        yield node.orelse
    elif isinstance(node, (ast.With, ast.AsyncWith)):
        yield node.body
    elif isinstance(node, (ast.Try, getattr(ast, "TryStar", ast.Try))):
        yield node.body
        for handler in node.handlers:
            yield handler.body
        yield node.orelse
        yield node.finalbody
    elif isinstance(node, ast.Match):
        for case in node.cases:
            yield case.body


class SourceIndex:
    """Immutable-ish syntax index for one Python source string."""

    def __init__(self, code: str, source_index: int = 0):
        self.code = code if isinstance(code, str) else ""
        self.source_index = int(source_index)
        self.lines = _line_texts(self.code)
        self.definitions: tuple[_Definition, ...] = ()
        self._by_parent: dict[int | None, dict[str, _Definition]] = {}
        self._by_qualname: dict[str, _Definition] = {}
        self._imported: dict[str, _Import] = {}
        self._modules: dict[str, str] = {}
        self.tree = None
        try:
            self.tree = ast.parse(self.code)
        except (SyntaxError, ValueError, RecursionError):
            log.debug("source navigation could not parse index=%d", self.source_index)
            return
        collected: list[_Definition] = []

        def walk_body(statements, parent: int | None, parent_class: int | None):
            for statement in statements:
                if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    kind = "class" if isinstance(statement, ast.ClassDef) else "function"
                    qualname = statement.name if parent is None else (
                        f"{collected[parent].qualname}.{statement.name}")
                    line, start, end = self._definition_name_span(statement, kind)
                    target = DefinitionTarget(
                        self.source_index, statement.name, qualname, kind, line,
                        start, end,
                    )
                    definition = _Definition(
                        statement, statement.name, qualname, kind, parent, parent_class,
                        target, self._body_start(statement),
                    )
                    index = len(collected)
                    collected.append(definition)
                    if kind == "class":
                        walk_body(statement.body, index, index)
                    else:
                        walk_body(statement.body, index, None)
                    continue
                for block in _statement_blocks(statement):
                    walk_body(block, parent, parent_class)

        walk_body(self.tree.body, None, None)
        self.definitions = tuple(collected)
        for index, definition in enumerate(self.definitions):
            scope = self._by_parent.setdefault(definition.parent, {})
            prior = scope.get(definition.name)
            if prior is None or definition.target.line >= prior.target.line:
                scope[definition.name] = definition
            self._by_qualname[definition.qualname] = definition
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname:
                        self._modules[alias.asname] = alias.name
                    else:
                        root = alias.name.split(".", 1)[0]
                        self._modules[root] = root
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    binding = alias.asname or alias.name
                    self._imported[binding] = _Import(module, alias.name, int(node.level or 0))

    def _definition_name_span(self, node, kind: str) -> tuple[int, int, int]:
        line_number = int(getattr(node, "lineno", 1))
        line = self.lines[line_number - 1] if 0 < line_number <= len(self.lines) else ""
        keyword = "class" if kind == "class" else "def"
        consumed = False
        for token in _iter_tokens(line):
            if token.type == tokenize.NAME and token.string == keyword:
                consumed = True
                continue
            if consumed and token.type == tokenize.NAME and token.string == node.name:
                return line_number, token.start[1], token.end[1]
        start = _char_column(line, getattr(node, "col_offset", 0))
        return line_number, start, min(len(line), start + len(node.name))

    def _body_start(self, node) -> tuple[int, int] | None:
        if not node.body:
            return None
        first = node.body[0]
        line_number = int(getattr(first, "lineno", 0) or 0)
        if line_number <= 0:
            return None
        line = self.lines[line_number - 1] if line_number <= len(self.lines) else ""
        column = _char_column(line, getattr(first, "col_offset", 0))
        return line_number, column

    def identifier_at(self, line: int, column: int) -> Identifier | None:
        return identifier_at(self.code, line, column)

    def dotted_chain(self, line: int, column: int):
        return _dotted_chain(self.code, line, column)

    def folds(self, *, include_classes: bool = True) -> tuple[FoldBlock, ...]:
        blocks = []
        for definition in self.definitions:
            if definition.kind == "class" and not include_classes:
                continue
            if definition.body_start is None:
                continue
            start_line, start_column = definition.body_start
            header_line = definition.target.line
            end_line = int(getattr(definition.node, "end_lineno", header_line) or header_line)
            if start_line <= header_line or end_line < start_line:
                continue
            line = self.lines[start_line - 1] if 0 < start_line <= len(self.lines) else ""
            # A signature closed on the body line cannot be folded without
            # hiding its closing tokens.
            if line[:start_column].strip():
                continue
            blocks.append(FoldBlock(
                definition.name, definition.qualname, definition.kind,
                header_line, start_line, end_line,
            ))
        blocks.sort(key=lambda item: (item.header_line, -item.end_line, item.name))
        return tuple(blocks)

    def enclosing(self, line: int) -> list[_Definition]:
        candidates = []
        for definition in self.definitions:
            end = int(getattr(definition.node, "end_lineno",
                              definition.target.line) or definition.target.line)
            if definition.target.line <= line <= end:
                candidates.append(definition)
        candidates.sort(key=lambda item: (
            int(getattr(item.node, "end_lineno", item.target.line) or item.target.line)
            - item.target.line,
            -item.target.line,
        ))
        return candidates

    def _local_definition(self, name: str, line: int) -> _Definition | None:
        enclosing = self.enclosing(line)
        inside_function = False
        for item in enclosing:
            if item.kind == "class":
                # Method names are visible in the class body, never as bare
                # names inside a method body.
                if inside_function:
                    continue
                found = self._by_parent.get(self.definitions.index(item), {}).get(name)
                if found is not None:
                    return found
                continue
            inside_function = True
            parent_index = self.definitions.index(item)
            found = self._by_parent.get(parent_index, {}).get(name)
            if found is not None:
                return found
        found = self._by_parent.get(None, {}).get(name)
        if found is not None:
            return found
        return None

    def _find_definition(self, name: str) -> _Definition | None:
        return self._by_parent.get(None, {}).get(name) or self._by_qualname.get(name)

    def _method_for_attribute(self, chain, line: int) -> _Definition | None:
        if len(chain) < 2:
            return None
        enclosing = self.enclosing(line)
        for item in enclosing:
            if item.kind != "function" or item.parent_class is None:
                continue
            node = item.node
            args = [*node.args.posonlyargs, *node.args.args]
            if not args or args[0].arg != chain[0].name:
                continue
            methods = self._by_parent.get(item.parent_class, {})
            found = methods.get(chain[1].name)
            if found is not None:
                return found
        return None

    def module_definition(self, parts: Sequence[str]) -> _Definition | None:
        if not parts:
            return None
        first = self._by_parent.get(None, {}).get(parts[0])
        if first is None:
            first = self._by_qualname.get(parts[0])
        if first is None:
            return None
        if len(parts) == 1:
            return first
        if first.kind == "class" and len(parts) == 2:
            direct = self._by_parent.get(self.definitions.index(first), {}).get(parts[1])
            if direct is not None:
                return direct
        return self._by_qualname.get(".".join(parts))

    def resolve(self, line: int, column: int, sources=()):
        ident = self.identifier_at(line, column)
        if ident is None:
            return None
        chain = self.dotted_chain(line, column) or ()
        if not chain:
            return None
        if len(chain) == 1:
            chain = (ident,)
        # Clicking the defined name in its own header returns that definition.
        for definition in self.definitions:
            target = definition.target
            if target.line == line and target.column <= column < target.end_column:
                return target
        sources = tuple(sources)

        def finish(definition: _Definition | None, source_index: int):
            if definition is None:
                return None
            target = definition.target
            if source_index == target.source_index:
                return target
            return DefinitionTarget(source_index, target.name, target.qualname, target.kind,
                                    target.line, target.column, target.end_column)

        if len(chain) == 1:
            definition = self._local_definition(ident.name, line)
            if definition is not None:
                return finish(definition, self.source_index)
            imported = self._imported.get(ident.name)
            if imported is not None:
                module_index = self._module_index(
                    imported.module, imported.level, sources, self.source_index)
                if module_index is not None:
                    module_index_obj = _source_index(sources[module_index], module_index)
                    definition = module_index_obj.module_definition((imported.symbol,))
                    if definition is not None:
                        return finish(definition, module_index)
            return None

        head = chain[0].name
        method = self._method_for_attribute(chain, line)
        if method is not None:
            return finish(method, self.source_index)
        if head in self._modules:
            module_index = self._module_index(
                self._modules[head], 0, sources, self.source_index)
            if module_index is not None:
                module_index_obj = _source_index(sources[module_index], module_index)
                definition = module_index_obj.module_definition([token.name for token in chain[1:]])
                if definition is not None:
                    return finish(definition, module_index)
        imported = self._imported.get(head)
        if imported is not None:
            module_index = self._module_index(
                imported.module, imported.level, sources, self.source_index)
            if module_index is not None:
                module_index_obj = _source_index(sources[module_index], module_index)
                definition = module_index_obj.module_definition(
                    [imported.symbol, *(token.name for token in chain[1:])])
                if definition is not None:
                    return finish(definition, module_index)
        local = self._find_definition(head)
        if local is not None and local.kind == "class" and len(chain) >= 2:
            found = self.module_definition([token.name for token in chain])
            if found is not None:
                return finish(found, self.source_index)
        return None

    def _module_index(self, module: str, level: int, sources, current: int) -> int | None:
        module = (module or "").strip(".")
        if not module or not sources:
            return None
        parts = [part for part in module.split(".") if part]
        current_source = sources[current] if 0 <= current < len(sources) else None
        current_name = _field(current_source, "filename", "") if current_source is not None else ""
        current_path = PurePosixPath(str(current_name).replace("\\", "/"))
        for index, source in enumerate(sources):
            filename = _field(source, "filename", "")
            if not filename or filename == "<inline>":
                continue
            path = PurePosixPath(str(filename).replace("\\", "/"))
            stem_path = path.with_suffix("")
            if level:
                if path.parent != current_path.parent:
                    continue
            expected = PurePosixPath(*parts)
            if stem_path == expected or stem_path.as_posix().endswith("/" + expected.as_posix()):
                return index
            if path.name == "__init__.py" and path.parent.name == parts[-1]:
                return index
        return None


@lru_cache(maxsize=64)
def index_source(code: str, source_index: int = 0) -> SourceIndex:
    return SourceIndex(code, source_index)


def _source_index(source, source_index: int) -> SourceIndex:
    code = _field(source, "code", "")
    return index_source(code if isinstance(code, str) else "", source_index)


def fold_blocks(code: str, *, include_classes: bool = True) -> tuple[FoldBlock, ...]:
    """Return foldable function/class body ranges using one-based line numbers."""
    if not isinstance(code, str):
        return ()
    blocks = index_source(code).folds(include_classes=include_classes)
    log.debug("source folds count=%d", len(blocks))
    return blocks


def resolve_definition(sources, source_index: int, line: int, column: int):
    """Resolve a name at a 0-based character position to a function/class target."""
    sources = tuple(sources)
    if type(source_index) is not int or not 0 <= source_index < len(sources):
        return None
    result = _source_index(sources[source_index], source_index).resolve(line, column, sources)
    log.debug("source definition lookup source=%d line=%d column=%d found=%s",
              source_index, line, column, result is not None)
    return result


__all__ = [
    "DefinitionTarget", "FoldBlock", "Identifier", "SourceIndex",
    "identifier_at", "index_source", "fold_blocks", "resolve_definition",
]
