"""One effective delimiter per bracketed numeric or table data block."""
from ..model import Diagnostic

COMMA = "comma"
SPACE = "space"
TAB = "tab"


def gap_kind(previous, token):
    """Classify the whitespace between two tokens; commas are handled by callers."""
    if previous.span.end_line != token.span.line:
        raw = "\n" + token.leading
    else:
        raw = token.leading
    if not raw:
        return None
    spaces = " " in raw or "\n" in raw
    tabs = "\t" in raw
    if spaces and tabs:
        return "mixed"
    return TAB if tabs else SPACE


def require_gap(previous, token):
    kind = gap_kind(previous, token)
    if kind == "mixed":
        raise Diagnostic("E030", token.span, "mixed_delimiter")
    if kind is None:
        raise Diagnostic("E030", token.span, "missing_delimiter")
    return kind


def consistent(current, detected, span):
    if detected == "mixed" or (current is not None and detected is not None and current != detected):
        raise Diagnostic("E030", span, "mixed_delimiter")
    return detected or current
