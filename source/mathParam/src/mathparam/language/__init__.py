"""Public side-effect-free language entry points for independent mathParam models."""
import math
from time import perf_counter

from ..logging_api import get_logger
from ..model import Diagnostic, Expr, Model
from ._bind import bind
from ._expression import Names, Reader, identifiers
from ._lex import EXTENDED_ARITY, FUNCTIONS, MAX_TOKENS, Token, split, statements
from ._syntax import read_block

__all__ = ["parse", "parse_expression", "read_scalar", "split_blocks", "book_blocks"]
log = get_logger(__name__)


def _checked(operation, source, action):
    start = perf_counter()
    log.debug("language %s started chars=%d", operation, len(source) if isinstance(source, str) else 0)
    try:
        result = action()
    except Diagnostic as exc:
        log.debug("language %s rejected code=%s line=%s column=%s elapsed=%.6f",
                  operation, exc.code, exc.span.line, exc.span.column, perf_counter() - start)
        raise
    except RecursionError:
        log.exception("language %s nesting limit elapsed=%.6f", operation, perf_counter() - start)
        raise Diagnostic("E013") from None
    except Exception:
        log.exception("language %s failed elapsed=%.6f", operation, perf_counter() - start)
        raise
    log.debug("language %s completed elapsed=%.6f", operation, perf_counter() - start)
    return result


def parse(source: str, *, phase: str = "P4", missing: str = "error", disabled_toolboxes=(),
          base_dir=None, step_scale: float = 1.0, context=None) -> Model:
    """Bind one model, freezing declared Python sources without importing or running them."""
    def parse_one():
        if phase not in ("P3", "P4", "P7", "P8", "P10"):
            raise Diagnostic("E035")
        if missing not in ("error", "drop_row", "mask_response") or (phase == "P3" and missing != "error"):
            raise Diagnostic("E031")
        if not isinstance(source, str):
            raise Diagnostic("E001")
        if (isinstance(step_scale, bool) or not isinstance(step_scale, (int, float))
                or not math.isfinite(step_scale) or step_scale <= 0):
            raise Diagnostic("E052", detail="step_scale")
        from ._prediction import PredictionState, scan_predictions
        from ..presentation_syntax import extract
        stripped, display = extract(source)
        scan = scan_predictions(stripped, base_dir=base_dir, phase=phase, context=context)
        effective = phase
        state = None
        if scan.sources:
            if phase == "P3":
                raise Diagnostic("E013", scan.sources[0].span, "prediction")
            if phase in ("P4", "P7"):
                effective = "P8"
            state = PredictionState(scan, step_scale=float(step_scale))
        block = read_block(scan.masked, effective, disabled_toolboxes=disabled_toolboxes,
                           prediction=state)
        model = bind(block, missing)
        if display:
            from ..presentation import attach
            model = attach(model, display)
        return model

    return _checked("parse", source, parse_one)


def split_blocks(source: str) -> tuple[tuple[int, str], ...]:
    """Return (one-based first line, original block text) pairs in document order."""
    return _checked("split", source, lambda: split(source))


def book_blocks(source: str) -> tuple[tuple[int, str], ...]:
    """Index a large notebook without authorizing a whole-book calculation."""
    return _checked("index", source, lambda: split(source, index_only=True))


def read_scalar(tokens: list[Token], names: Names | None = None) -> Expr:
    """Consume a tokenized scalar RHS, leaving symbol binding to the owning language."""
    if not tokens or tokens[-1].kind != "end":
        raise Diagnostic("E011")
    if len(tokens) > MAX_TOKENS:
        raise Diagnostic("E013", tokens[0].span)
    for token in tokens[:-1]:
        if token.kind in ("quoted", "end", "@", "[", "]"):
            raise Diagnostic("E013", token.span)
    reader = Reader(tokens, names if names is not None else Names("P3"))
    expr = reader.expression()
    reader.finish()
    allowed = FUNCTIONS | {"number", "name", "+", "-", "*", "/", "^"}
    if reader.names.phase == "P7":
        allowed = allowed | EXTENDED_ARITY.keys()
    stack = [expr]
    while stack:
        node = stack.pop()
        if node.op not in allowed:
            raise Diagnostic("E013", node.span, node.op)
        stack.extend(node.args)
    return expr


def parse_expression(source: str, *, phase: str = "P4") -> Expr:
    """Read one closed expression for the calculator, without variable inference."""
    def closed_expression():
        if phase not in ("P3", "P4", "P7"):
            raise Diagnostic("E035")
        lines = statements(source, phase=phase)
        first = next(lines, None)
        if first is None:
            raise Diagnostic("E011")
        reader = Reader(first, Names("P7" if phase == "P7" else "P3"))
        node = reader.expression()
        reader.finish()
        second = next(lines, None)
        if second is not None:
            raise Diagnostic("E011", second[0].span)
        if phase == "P7":
            from ._science import expand_calculator
            if reader.names.quoted:
                name, span = next(iter(reader.names.quoted.items()))
                raise Diagnostic("E021", span, name)
            node = expand_calculator(node)
        unbound = next(identifiers(node), None)
        if unbound is not None:
            raise Diagnostic("E021", unbound.span, unbound.value)
        return node

    return _checked("expression", source, closed_expression)
