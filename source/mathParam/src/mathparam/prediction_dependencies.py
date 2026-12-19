"""Static sibling-module discovery for frozen prediction Python sources.

Public interface: ``ImportRequest``, ``is_reserved_module`` and
``explicit_sibling_imports``. This module only parses ASTs and never imports.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass
import keyword
import sys

from .logging_api import get_logger

log = get_logger(__name__)

_PINNED_MODULES = frozenset({
    "mp", "numpy", "scipy", "pip", "packaging", "sitecustomize", "usercustomize",
})
_SYSTEM_MODULES = frozenset(
    getattr(sys, "stdlib_module_names", ()) | set(sys.builtin_module_names) | _PINNED_MODULES
)


@dataclass(frozen=True, slots=True)
class ImportRequest:
    module: str
    line: int
    column: int
    end_line: int
    end_column: int


def is_reserved_module(name: str) -> bool:
    """Return whether a local file must not shadow a stdlib or pinned module."""
    return not isinstance(name, str) or name in _SYSTEM_MODULES


def _simple_name(name) -> bool:
    return (isinstance(name, str) and "." not in name and name.isidentifier()
            and not keyword.iskeyword(name) and not is_reserved_module(name))


def explicit_sibling_imports(tree: ast.AST) -> tuple[ImportRequest, ...]:
    """Return static, simple-name imports in source order, never dynamic imports."""
    if not isinstance(tree, ast.AST):
        return ()
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not _simple_name(alias.name):
                    continue
                line = int(getattr(alias, "lineno", node.lineno) or node.lineno)
                column = int(getattr(alias, "col_offset", node.col_offset) or 0) + 1
                end_line = int(getattr(alias, "end_lineno", line) or line)
                end_offset = getattr(alias, "end_col_offset", None)
                end_column = (int(end_offset) + 1 if end_offset is not None
                              else column + len(alias.name))
                found.append(ImportRequest(alias.name, line, column, end_line, end_column))
        elif isinstance(node, ast.ImportFrom):
            if node.level or not _simple_name(node.module):
                continue
            line = int(node.lineno)
            column = int(node.col_offset) + 1
            end_line = int(getattr(node, "end_lineno", line) or line)
            end_offset = getattr(node, "end_col_offset", None)
            end_column = (int(end_offset) + 1 if end_offset is not None
                          else column + len(node.module))
            found.append(ImportRequest(node.module, line, column, end_line, end_column))
    found.sort(key=lambda item: (item.line, item.column, item.module))
    unique = []
    seen = set()
    for item in found:
        if item.module not in seen:
            seen.add(item.module)
            unique.append(item)
    log.debug("explicit sibling imports count=%d", len(unique))
    return tuple(unique)


__all__ = ["ImportRequest", "explicit_sibling_imports", "is_reserved_module"]
