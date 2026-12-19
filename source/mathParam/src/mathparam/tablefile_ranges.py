"""Parse local table rectangles and detect data rows in absolute file coordinates."""
from dataclasses import dataclass
import re

from . import documents as docs
from .model import Diagnostic
from .xlsx_values import _column_number

CELL = r"([A-Z]{1,3})([1-9][0-9]{0,6})"
_COL = r"\$?([A-Za-z]{1,3})"
_ROW = r"\$?([1-9][0-9]{0,6})"
_RECT = re.compile(_COL + _ROW + ":" + _COL + _ROW)
_OPEN = re.compile(_COL + "(?:" + _ROW + ")?:(?:" + _COL + r")?\??")
_NAME = re.compile(r"[^\W\d][\w.]{0,254}")


def column_name(number):
    chars = ""
    while number:
        number, digit = divmod(number - 1, 26)
        chars = chr(65 + digit) + chars
    return chars


def column_number(letters):
    if not re.fullmatch(r"[a-zA-Z]{1,3}", letters):
        raise Diagnostic("E030", detail="file_range")
    n = _column_number(letters.upper())
    if n > 16384:
        raise Diagnostic("E030", detail="file_range")
    return n


@dataclass(frozen=True)
class Area:
    top: int = 1
    left: int = 1
    bottom: int | None = None
    right: int | None = None

    def __post_init__(self):
        right = self.left if self.right is None else self.right
        bottom = self.top if self.bottom is None else self.bottom
        if not (1 <= self.left <= right <= 16384 and 1 <= self.top <= bottom <= 1048576):
            raise Diagnostic("E030", detail="file_range")
        height, width = bottom - self.top + 1, right - self.left + 1
        if width > docs.MAX_COLUMNS or height > docs.MAX_ROWS + 1 or width * height > docs.MAX_CELLS:
            raise Diagnostic("E053", detail="cells")

    def address(self):
        return f"{column_name(self.left)}{self.top}:{column_name(self.right)}{self.bottom}"


def bounds(text):
    if not text:
        return None
    if match := _RECT.fullmatch(text):
        left, top, right, bottom = match.groups()
        return Area(int(top), column_number(left), int(bottom), column_number(right))
    if match := _OPEN.fullmatch(text):
        left, top, right = match.groups()
        if top or right:
            return Area(int(top or 1), column_number(left), None, column_number(right) if right else None)
    if _NAME.fullmatch(text) and not re.fullmatch(CELL, text.upper()):
        return text
    raise Diagnostic("E030", detail="file_range")


def detect_column(mode):
    """Return the absolute index encoded in a validated column directive, if any."""
    if mode and mode.startswith('column "'):
        return column_number(mode.removeprefix('column "').removesuffix('"'))
    return None


def detect_rows(records, area, mode, width):
    """Consume sparse rows in file order without iterating over gaps or worksheet dimensions."""
    anchor = detect_column(mode)
    top, left, right = area.top, area.left, area.right
    rows = []
    for number, cells in records:
        if number < top:
            continue
        if area.bottom is not None and number > area.bottom:
            break
        if not rows and number != top and not width:
            raise Diagnostic("E030", detail="file_range")
        if mode != "last" and number != top + len(rows):
            break
        if right is None:
            if width:
                right = left + width - 1
            else:
                # The first gap in the header separates side-by-side data blocks.
                right = left - 1
                while cells.get(right + 1, "").strip():
                    right += 1
            Area(top, left, top, right)
        if width or number != top:
            if anchor is not None:
                if not cells.get(anchor, "").strip():
                    break
            elif not any(left <= col <= right and value.strip() for col, value in cells.items()):
                if mode == "last":
                    continue
                break
        resolved = Area(top, left, number, right)
        rows.append((number, [cells.get(col, "") for col in range(left, right + 1)]))
    if not rows:
        raise Diagnostic("E031", detail="rows")
    return rows, resolved
