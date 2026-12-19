"""The closed, built-in arithmetic toolbox registry. No loading or execution of plug-ins."""
from dataclasses import dataclass
from math import isfinite
from time import perf_counter

from .logging_api import get_logger
from .model import Diagnostic, Expr, Span


log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Toolbox:
    name: str
    functions: tuple[str, ...]
    arguments: tuple[str, ...]
    version: int = 1
    protocol: int = 1
    kind: str = "builtin_math"
    precision: str = "binary64"
    shape: str = "pointwise"
    deterministic: bool = True
    dependencies: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()
    budget: str = "host"
    max_nodes: int = 4096
    max_depth: int = 64


_CALIBRATION = Toolbox("calibration", ("drift_reading",), ("x", "dt", "gain", "zero", "drift"))
FUNCTIONS = frozenset(_CALIBRATION.functions)
_UNARY = frozenset({"+", "-", "abs", "sqrt", "log", "exp", "sin", "cos"})
_BINARY = frozenset({"+", "-", "*", "/", "^"})


def _disabled(names, span):
    # The host supplies this per request. Neither the model nor the registry mutates it.
    if type(names) not in (tuple, list, frozenset) or len(names) > 1:
        raise Diagnostic("E052", span, "disabled")
    for name in names:
        if type(name) is not str or name != _CALIBRATION.name:
            raise Diagnostic("E050", span, "unknown_toolbox")
    return bool(names)


def list_toolboxes(*, disabled=()) -> tuple[Toolbox, ...]:
    """List only locally enabled descriptors. No directory or entry point discovery."""
    return () if _disabled(disabled, Span()) else (_CALIBRATION,)


def require_toolbox(name: str, *, version=1, protocol=1, precision="binary64",
                    disabled=(), span: Span = Span()) -> Toolbox:
    """Require an exact ID and version. Never pick a substitute or upgrade silently."""
    if type(span) is not Span:
        raise Diagnostic("E059", detail="toolbox_span")
    if type(name) is not str or name != _CALIBRATION.name:
        raise Diagnostic("E050", span, "unknown_toolbox")
    if _disabled(disabled, span):
        raise Diagnostic("E050", span, "toolbox_disabled")
    if (type(version) is not int or version != _CALIBRATION.version
            or type(protocol) is not int or protocol != _CALIBRATION.protocol):
        raise Diagnostic("E035", span, "toolbox_version")
    if type(precision) is not str or precision != _CALIBRATION.precision:
        raise Diagnostic("E050", span, "toolbox_precision")
    return _CALIBRATION


def _check_tree(root: Expr, spec: Toolbox, span: Span) -> int:
    """Count occurrences, including shared operands. Binding and evaluation stay with the host."""
    stack = [(root, 1)]
    count = 0
    while stack:
        node, depth = stack.pop()
        count += 1
        if depth > spec.max_depth or count > spec.max_nodes:
            raise Diagnostic("E053", span, "toolbox_expression")
        if (type(node) is not Expr or type(node.op) is not str or type(node.args) is not tuple
                or type(node.span) is not Span):
            raise Diagnostic("E022", span, "toolbox_argument")
        value = node.value
        if node.op == "number" and not node.args:
            if not ((type(value) is float and isfinite(value))
                    or (type(value) is int and abs(value) <= 2**53 - 1)):
                raise Diagnostic("E056", node.span, "toolbox_number")
        elif node.op == "name" and not node.args:
            if (type(value) is not str or not 0 < len(value) <= 128
                    or any(ch in value for ch in "\r\n\0`")):
                raise Diagnostic("E022", node.span, "toolbox_name")
        elif value is None and ((len(node.args) == 1 and node.op in _UNARY)
                                or (len(node.args) == 2 and node.op in _BINARY)):
            stack.extend((child, depth+1) for child in node.args)
        else:
            raise Diagnostic("E050", node.span, "toolbox_operand")
    return count


def expand_function(name: str, args: tuple[Expr, ...], span: Span, *,
                    toolbox="calibration", version=1, disabled=()) -> Expr:
    """Expand drift_reading(x, dt, gain, zero, drift), preserving operand identity and order."""
    started = perf_counter()
    log.debug("toolbox expansion start")
    try:
        spec = require_toolbox(toolbox, version=version, disabled=disabled, span=span)
        if (type(name) is not str or name not in spec.functions
                or type(args) is not tuple or len(args) != len(spec.arguments)):
            raise Diagnostic("E022", span, "toolbox_function")
        x, dt, gain, zero, drift = args
        scaled = Expr("*", args=(gain, x), span=span)
        offset = Expr("+", args=(scaled, zero), span=span)
        correction = Expr("*", args=(drift, dt), span=span)
        result = Expr("+", args=(offset, correction), span=span)
        count = _check_tree(result, spec, span)
    except Diagnostic as exc:
        log.debug("toolbox expansion rejected code=%s elapsed=%.6f", exc.code, perf_counter()-started)
        raise
    except Exception:
        log.exception("toolbox expansion failed elapsed=%.6f", perf_counter()-started)
        raise
    log.debug("toolbox expansion complete nodes=%d elapsed=%.6f", count, perf_counter()-started)
    return result
