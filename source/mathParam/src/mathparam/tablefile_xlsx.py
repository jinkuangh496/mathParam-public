"""Resolve passive Excel table references and read bounded worksheet scalars for tablefile."""
from io import BytesIO
import re
from zipfile import ZipFile

from . import documents as docs, xlsx_values as xlsx
from .model import Diagnostic
from .tablefile_ranges import Area, CELL, bounds, detect_column, detect_rows
from .xlsx_values import _q, _require

_TABLE_TREE = {
    "table": "autoFilter tableColumns tableStyleInfo",
    "tableColumns": "tableColumn",
}
_REFERENCE = re.compile(r"(?:(?:'((?:[^']|'')+)'|([^\s'!\[\]]+))!)?([A-Za-z0-9$:]+)")


def _registry(book, refs):
    _require(all(not lock.attrib and not len(lock) for lock in book.findall(_q("workbookProtection"))),
             "xlsx_protected")
    groups = book.findall(_q("sheets"))
    _require(len(groups) == 1 and 0 < len(groups[0]) <= docs.MAX_SHEETS, "xlsx_sheets")
    targets = {p for p in refs.values() if xlsx._SHEET_PATH.fullmatch(p)}
    titles, pages, visible = [], {}, {}
    for item in groups[0]:
        title, page = item.get("name", ""), refs.get(item.get(xlsx._RID))
        _require(item.tag == _q("sheet") and 0 < len(title) <= 31 and title.strip()
                 and not re.search(r"[\[\]:*?/\\\r\n\t]", title)
                 and title.casefold() not in titles and page in targets, "xlsx_sheet")
        targets.remove(page)
        titles.append(title.casefold())
        pages[page] = title
        if item.get("state", "visible") == "visible":
            visible[title.casefold()] = page
    _require(not targets, "xlsx_orphan_sheet")
    return titles, pages, visible


def _tables(archive, parts, pages):
    """Bind table parts through their actual owning sheets. Never follow arbitrary paths."""
    pending = {p for p in parts if xlsx._TABLE_PATH.fullmatch(p)}
    tables = {}
    for source in archive.namelist():
        match = xlsx._SHEET_RELS.fullmatch(source)
        if not match:
            continue
        owner = "xl/worksheets/" + match[1]
        _require(owner in pages, "xlsx_orphan_sheet")
        refs = xlsx._relationship_targets(archive, parts, source, pending)
        page = xlsx._xml(archive, owner, "worksheet", tables=True)
        groups = page.findall(_q("tableParts"))
        _require(len(groups) == 1 and refs and len(groups[0]) == len(refs)
                 and groups[0].get("count", str(len(refs))) == str(len(refs)), "xlsx_relationship")
        for link in groups[0]:
            rid = link.get(xlsx._RID)
            _require(link.tag == _q("tablePart") and not len(link) and rid in refs, "xlsx_relationship")
            node = xlsx._xml(archive, refs.pop(rid), "table")
            xlsx._structure(node, _TABLE_TREE)
            _require(node.get("tableType", "worksheet") == "worksheet"
                     and "connectionId" not in node.attrib, "xlsx_active")
            names = {node.get(key, "").casefold() for key in ("name", "displayName")} - {""}
            _require(names and not names.intersection(tables), "xlsx_name")
            for name in names:
                tables[name] = (pages[owner].casefold(), node)
    _require(not pending, "xlsx_orphan")
    return tables


def _rectangle(text):
    area = bounds(text)
    _require(isinstance(area, Area) and area.bottom is not None, "file_range", "E030")
    return area


def _structured(node):
    area = _rectangle(node.get("ref"))
    header = node.get("headerRowCount", "1")
    totals = node.get("totalsRowCount", "1" if node.get("totalsRowShown") in ("true", "1") else "0")
    _require(header in ("0", "1") and totals in ("0", "1"), "file_range", "E030")
    bottom = area.bottom - int(totals)
    _require(bottom >= area.top + int(header), "rows", "E031")
    columns = node.findall(_q("tableColumns"))
    width = area.right - area.left + 1
    _require(len(columns) == 1 and len(columns[0]) == width
             and columns[0].get("count", str(width)) == str(width), "xlsx_columns")
    names = [col.get("name", "") for col in columns[0]] if header == "0" else None
    return Area(area.top, area.left, bottom, area.right), names


def _named(book, titles, tables, name, sheet):
    """Accept only one literal, internal worksheet rectangle. No expression evaluation."""
    key = name.casefold()
    matches = []
    other_sheet = False
    for node in book.iterfind(_q("definedNames") + "/" + _q("definedName")):
        if node.get("name", "").casefold() != key:
            continue
        scope = node.get("localSheetId")
        local = None
        if scope is not None:
            _require(re.fullmatch(r"[0-9]{1,3}", scope) and int(scope) < len(titles), "xlsx_sheet")
            local = titles[int(scope)]
            if sheet and local != sheet:
                other_sheet = True
                continue
        _require(not len(node) and all(node.get(flag, "0") in ("0", "false")
                                       for flag in ("hidden", "function", "vbProcedure", "xlm")), "xlsx_active")
        match = _REFERENCE.fullmatch((node.text or "").strip())
        _require(match, "file_range", "E030")
        target = (match[1] or match[2] or local or "").replace("''", "'").casefold()
        _require(target and (not local or target == local), "file_sheet", "E021")
        matches.append((target, _rectangle(match[3]), None))
    if key in tables:
        title, node = tables[key]
        matches.append((title, *_structured(node)))
    _require(matches or not other_sheet, "file_sheet", "E021")
    _require(len(matches) == 1, "file_range", "E030")
    target, area, columns = matches[0]
    _require(not sheet or sheet == target, "file_sheet", "E021")
    return target, area, columns


def _cells(page, strings, styles, area, detect):
    for tag in ("sheetProtection", "mergeCells", "hyperlinks", "drawing", "legacyDrawing"):
        _require(not page.findall(_q(tag)), "xlsx_active")
    panel = page.findall(_q("sheetData"))
    _require(len(panel) == 1, "xlsx_grid")
    for col in page.iter(_q("col")):
        _require(col.get("hidden", "0") in ("0", "false"), "xlsx_hidden_or_styled")
    _require(all(e.get("zeroHeight", "0") in ("0", "false") for e in page.iter(_q("sheetFormatPr"))),
             "xlsx_hidden_or_styled")
    anchor = detect_column(detect)
    grid = {}
    last_c = count = 0
    for row in panel[0]:
        _require(row.tag == _q("row") and row.get("hidden", "0") in ("0", "false"), "xlsx_hidden_or_styled")
        n = int(row.get("r", "0"))
        _require(1 <= n <= 1048576 and n not in grid, "xlsx_row")
        values = grid[n] = {}
        for cell in row:
            hit = re.fullmatch(CELL, cell.get("r", ""))
            _require(cell.tag == _q("c") and hit and int(hit[2]) == n, "xlsx_cell")
            m = xlsx._column_number(hit[1])
            _require(1 <= m <= 16384 and m not in values, "xlsx_cell")
            if area and (n < area.top or (area.bottom and n > area.bottom)
                         or (m != anchor and (m < area.left or area.right and m > area.right))):
                continue
            if not len(cell):
                continue
            _require(len(cell) == 1 and 0 <= int(cell.get("s", "0")) < styles and not cell.get("cm"),
                     "xlsx_style")
            if cell.get("t", "n") == "n" and cell[0].tag == _q("v"):
                value = cell[0].text or ""
            else:
                try:
                    value = xlsx._header(cell, strings)
                except Diagnostic as exc:
                    raise Diagnostic(exc.code, detail=f"tablefile_cell:{n},{m}") from None
            values[m] = value
            last_c = max(last_c, m)
            count += 1
            _require(count <= docs.MAX_CELLS, "xlsx_cells", "E053")
    return grid, last_c


def sheet_data(raw, sheet, area, detect, columns):
    count = xlsx._check_zip(raw)
    with ZipFile(BytesIO(raw), "r", allowZip64=False) as archive:
        parts = xlsx._parts(archive, count, tables=True)
        xlsx._validate_types(archive, parts)
        xlsx._relationships(archive, parts, root=True)
        refs = xlsx._relationships(archive, parts, root=False)
        book = xlsx._xml(archive, xlsx._BOOK, "workbook")
        titles, pages, visible = _registry(book, refs)
        tables = _tables(archive, parts, pages)
        key = sheet.casefold() if sheet else None
        if isinstance(area, str):
            key, area, names = _named(book, titles, tables, area, key)
            if names is not None and not columns:
                columns = names
        key = key or next(iter(visible), None)
        _require(key in visible, "file_sheet", "E021")
        target = visible[key]
        strings, styles = xlsx._metadata(archive, parts)
        owns_tables = any(owner == key for owner, _ in tables.values())
        page = xlsx._xml(archive, target, "worksheet", tables=owns_tables)
        _require(owns_tables or not page.findall(_q("tableParts")), "xlsx_active")
        grid, last_c = _cells(page, strings, styles, area, detect)
    if detect:
        rows, area = detect_rows(sorted(grid.items()), area, detect, len(columns))
    else:
        last_r = max((n for n in grid if grid[n]), default=0)
        area = area or Area(1, 1, last_r, last_c)
        _require(area.bottom <= last_r and area.right <= last_c, "file_range", "E030")
        rows = [(n, [grid.get(n, {}).get(m, "") for m in range(area.left, area.right + 1)])
                for n in range(area.top, area.bottom + 1)]
    return pages[target], rows, area, columns
