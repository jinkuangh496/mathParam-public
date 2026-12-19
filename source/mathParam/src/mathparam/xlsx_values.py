"""Read the strictly passive, rectangular numeric subset of transitional SpreadsheetML.

No Office automation, formula evaluator, package extraction, path resolution of
external targets, or implicit choice of a worksheet.
"""
import csv
from io import BytesIO, StringIO
from itertools import chain
import re
import stat
import struct
from time import perf_counter
from unicodedata import normalize
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
import zlib

from . import documents
from .logging_api import get_logger
from .model import Diagnostic, Span

log = get_logger(__name__)
_MAX_PARTS = 80
_MAX_EXPANDED = 24 * 1024 * 1024
_MAX_XML = 8 * 1024 * 1024
_MAX_NODES = 250_000
_MAX_DEPTH = 32
_MAX_RATIO = 100
_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
_MIME = "application/vnd.openxmlformats-officedocument."
_SHEET_TYPE = _MIME + "spreadsheetml."
_TYPES = "[Content_Types].xml"
_ROOT_RELS = "_rels/.rels"
_BOOK = "xl/workbook.xml"
_BOOK_RELS = "xl/_rels/workbook.xml.rels"
_STRINGS = "xl/sharedStrings.xml"
_STYLES = "xl/styles.xml"
_RID = "{" + _REL.rstrip("/") + "}id"
_SHEET_PATH = re.compile(r"xl/worksheets/sheet(?:[1-9][0-9]{0,5})?\.xml")
_SHEET_RELS = re.compile(r"xl/worksheets/_rels/(sheet(?:[1-9][0-9]{0,5})?\.xml)\.rels")
_TABLE_PATH = re.compile(r"xl/tables/table[1-9][0-9]{0,5}\.xml")
_ACTIVE = {"f", "formula", "hyperlink", "ddeLink", "ddeItem", "oleObject", "oleLink",
           "externalReference", "externalBook", "connection", "script", "include"}
_DECL = re.compile(r"""<\?xml\s+version=["']1\.0["'](?:\s+encoding=["']UTF-8["'])?"""
                   r"""(?:\s+standalone=["'](?:yes|no)["'])?\s*\?>""", re.ASCII | re.I)
# Each permitted part has one relationship type, one content type and one root element.
_PARTS = {
    _BOOK: (_REL + "officeDocument", _SHEET_TYPE + "sheet.main+xml", "workbook"),
    _STRINGS: (_REL + "sharedStrings", _SHEET_TYPE + "sharedStrings+xml", "sst"),
    _STYLES: (_REL + "styles", _SHEET_TYPE + "styles+xml", "styleSheet"),
    "xl/theme/theme1.xml": (_REL + "theme", _MIME + "theme+xml",
                            "{http://schemas.openxmlformats.org/drawingml/2006/main}theme"),
    "docProps/core.xml": (_PACKAGE + "/metadata/core-properties",
                          "application/vnd.openxmlformats-package.core-properties+xml",
                          "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}coreProperties"),
    "docProps/app.xml": (_REL + "extended-properties", _MIME + "extended-properties+xml",
                         "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}Properties"),
    "docProps/custom.xml": (_REL + "custom-properties", _MIME + "custom-properties+xml",
                            "{http://schemas.openxmlformats.org/officeDocument/2006/custom-properties}Properties"),
}
_SHEET = (_REL + "worksheet", _SHEET_TYPE + "worksheet+xml", "worksheet")
_TABLE = (_REL + "table", _SHEET_TYPE + "table+xml", "table")


def _require(ok, detail, code="E035"):
    if not ok:
        raise Diagnostic(code, detail=detail)


def _q(tag, namespace=_MAIN):
    return f"{{{namespace}}}{tag}"


def _check_zip(raw):
    # Bound central-directory allocation before constructing ZipInfo instances.
    _require(len(raw) >= 22 and raw.startswith(b"PK\x03\x04"), "xlsx_zip")
    end = struct.unpack_from("<4s4H2IH", raw, len(raw) - 22)
    signature, disk, first_disk, count, total, size, offset, comment = end
    _require(signature == b"PK\x05\x06" and disk == first_disk == comment == 0
             and count == total and offset + size == len(raw) - 22, "xlsx_directory")
    _require(total <= _MAX_PARTS and size <= 65536, "xlsx_parts", "E053")
    return total


def _parts(archive, count, *, tables=False):
    infos = archive.infolist()
    _require(len(infos) == count, "xlsx_directory")
    names = set()
    size = 0
    parts = {}
    for item in infos:
        name = item.filename
        _require(name == item.orig_filename and name not in names, "xlsx_duplicate")
        names.add(name)
        _require(stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG)
                 and not item.external_attr & 0x410, "xlsx_link")
        _require(item.compress_type in (ZIP_STORED, ZIP_DEFLATED) and not item.flag_bits & ~0x80E,
                 "xlsx_compression")
        size += item.file_size
        _require(item.file_size <= _MAX_XML and size <= _MAX_EXPANDED
                 and item.file_size <= _MAX_RATIO * max(1, item.compress_size), "xlsx_size", "E053")
        if name in (_TYPES, _ROOT_RELS, _BOOK_RELS):
            continue
        if _SHEET_PATH.fullmatch(name):
            parts[name] = _SHEET
        elif tables and _TABLE_PATH.fullmatch(name):
            parts[name] = _TABLE
        elif tables and _SHEET_RELS.fullmatch(name):
            # The tablefile reader validates every sheet relationship against its tableParts.
            continue
        else:
            _require(name in _PARTS, "xlsx_part")
            parts[name] = _PARTS[name]
    _require({_TYPES, _ROOT_RELS, _BOOK, _BOOK_RELS} <= names, "xlsx_required")
    return parts


class _BoundedTree(ET.TreeBuilder):
    depth = count = 0
    tables = False

    def start(self, tag, attrs):
        self.depth += 1
        self.count += 1
        _require(self.depth <= _MAX_DEPTH and self.count <= _MAX_NODES and len(attrs) <= 64
                 and len(tag) <= 512 and all(len(k) <= 512 and len(v) <= 8192 for k, v in attrs.items()),
                 "xlsx_complexity", "E053")
        _require(tag.rsplit("}", 1)[-1] not in _ACTIVE
                 and not any(k.rsplit("}", 1)[-1] == "href" for k in attrs), "xlsx_active")
        reference = tag == _q("sheet") or (self.tables and tag == _q("tablePart"))
        _require(not any(k.startswith("{" + _REL.rstrip("/") + "}") and
                         (not reference or k != _RID) for k in attrs), "xlsx_resource")
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def _xml(archive, name, root, *, tables=False):
    item = archive.getinfo(name)
    with archive.open(item) as stream:
        content = stream.read(item.file_size + 1)
    _require(len(content) == item.file_size, "xlsx_size")
    text = content.decode("utf-8-sig")
    # Only UTF-8. Reject DTDs, entities, CDATA and processing instructions before parsing.
    start = _DECL.match(text)
    _require("\0" not in text and "<!" not in text and "<?" not in text[start.end() if start else 0:],
             "xlsx_xml_declaration")
    tree = _BoundedTree()
    tree.tables = tables
    node = ET.fromstring(text, parser=ET.XMLParser(target=tree))
    _require(node.tag == (root if root.startswith("{") else _q(root)), "xlsx_root")
    return node


def _validate_types(archive, parts):
    types = _xml(archive, _TYPES, _q("Types", _CT))
    defaults, overrides = {}, {}
    for element in types:
        _require(not len(element), "xlsx_type")
        if element.tag == _q("Default", _CT):
            key = element.get("Extension")
            _require(key not in defaults, "xlsx_type")
            defaults[key] = element.get("ContentType")
        else:
            key = element.get("PartName")
            _require(element.tag == _q("Override", _CT) and key not in overrides, "xlsx_type")
            overrides[key] = element.get("ContentType")
    _require(defaults.get("rels") == "application/vnd.openxmlformats-package.relationships+xml"
             and defaults.get("xml", "application/xml") == "application/xml"
             and defaults.keys() <= {"rels", "xml"}
             and overrides == {"/"+part: spec[1] for part, spec in parts.items()}, "xlsx_types")


def _relationships(archive, parts, *, root):
    source = _ROOT_RELS if root else _BOOK_RELS
    expected = {p for p in parts if parts[p] != _TABLE and (p == _BOOK or p.startswith("docProps/")) == root}
    refs = _relationship_targets(archive, parts, source, expected)
    _require(not expected, "xlsx_orphan")
    return refs


def _relationship_targets(archive, parts, source, expected):
    """Consume only exact internal targets from the caller's set of unclaimed parts."""
    node = _xml(archive, source, _q("Relationships", _PACKAGE))
    refs = {}
    for rel in node:
        rid, target = rel.get("Id"), rel.get("Target", "")
        _require(rel.tag == _q("Relationship", _PACKAGE) and not len(rel)
                 and rel.attrib.keys() <= {"Id", "Type", "Target", "TargetMode"}
                 and rel.get("TargetMode", "Internal") == "Internal"
                 and rid and rid not in refs, "xlsx_relationship")
        if target.startswith("/"):
            path = target[1:]
        elif source == _ROOT_RELS:
            path = target
        elif source == _BOOK_RELS:
            path = "xl/" + target
        else:
            _require(_SHEET_RELS.fullmatch(source) and target.startswith("../tables/"), "xlsx_target")
            path = "xl/" + target.removeprefix("../")
        _require(path in expected and rel.get("Type") == parts[path][0], "xlsx_target")
        expected.remove(path)
        refs[rid] = path
    return refs


_BOOK_TREE = {
    "workbook": "fileVersion workbookPr workbookProtection bookViews sheets definedNames calcPr",
    "bookViews": "workbookView", "sheets": "sheet",
}
_GRID_TREE = {
    "worksheet": "sheetPr dimension sheetViews sheetFormatPr cols sheetData printOptions pageMargins pageSetup",
    "sheetPr": "tabColor outlinePr pageSetUpPr", "sheetViews": "sheetView", "sheetView": "pane selection",
    "cols": "col", "sheetData": "row", "row": "c", "c": "v is", "is": "t",
}


def _structure(node, rules):
    allowed = {_q(k): {_q(t) for t in v.split()} for k, v in rules.items()}
    for parent in node.iter():
        if parent.tag not in (_q("t"), _q("v")):
            _require(not (parent.text or "").strip(), "xlsx_text")
        children = allowed.get(parent.tag, ())
        for child in parent:
            _require(child.tag in children and not (child.tail or "").strip(), "xlsx_element")


def _sheet_index(workbook, refs):
    _structure(workbook, _BOOK_TREE)
    _require(all(not lock.attrib for lock in workbook.findall(_q("workbookProtection"))), "xlsx_protected")
    groups = workbook.findall(_q("sheets"))
    _require(len(groups) == 1 and len(groups[0]), "xlsx_sheets")
    _require(len(groups[0]) <= documents.MAX_SHEETS, "xlsx_sheets", "E053")
    index, normalized, ids = {}, set(), set()
    targets = {p for p in refs.values() if _SHEET_PATH.fullmatch(p)}
    for sheet in groups[0]:
        name, sid = sheet.get("name", ""), sheet.get("sheetId", "")
        key = normalize("NFC", name).casefold()
        path = refs.get(sheet.get(_RID))
        _require(sheet.get("state", "visible") == "visible" and 0 < len(name) <= 31
                 and name.strip() and not re.search(r"[\[\]:*?/\\\r\n\t]", name)
                 and not name.startswith("'") and not name.endswith("'"), "xlsx_name")
        _require(re.fullmatch("[1-9][0-9]{0,9}", sid) and sid not in ids and key not in normalized
                 and path in targets, "xlsx_identity")
        ids.add(sid)
        normalized.add(key)
        targets.remove(path)
        index[name] = path
    _require(not targets, "xlsx_orphan_sheet")
    return index


def _literal(node):
    _require(len(node) == 1 and node[0].tag == _q("t") and not len(node[0]), "xlsx_string")
    text = node[0].text or ""
    _require(len(text) <= 128, "xlsx_header", "E053")
    _require(text and text.strip() == text and "\ufeff" not in text
             and not re.search(r"_x[0-9a-fA-F]{4}_", text),
             "xlsx_header", "E033")
    return text


def _metadata(archive, parts):
    strings, styles = [], 1
    for path, (_, _, root) in parts.items():
        if path == _BOOK or root in ("worksheet", "table"):
            continue
        node = _xml(archive, path, root)
        if path == _STRINGS:
            _structure(node, {"sst": "si", "si": "t"})
            _require(len(node) <= documents.MAX_COLUMNS * documents.MAX_SHEETS, "xlsx_strings", "E053")
            _require(node.get("uniqueCount", str(len(node))) == str(len(node)), "xlsx_strings")
            strings = [_literal(item) for item in node]
        elif path == _STYLES:
            # No date/time, percentage, custom number formats or quoted numeric text.
            _require(not node.findall(".//" + _q("numFmt")), "xlsx_number_format")
            for xf in node.iter(_q("xf")):
                _require(xf.get("numFmtId", "0") in {"0", "1", "2", "3", "4", "11", "48"}
                         and xf.get("quotePrefix", "0") in {"0", "false"}, "xlsx_number_format")
            groups = node.findall(_q("cellXfs"))
            _require(len(groups) == 1 and len(groups[0]) and all(x.tag == _q("xf") for x in groups[0]),
                     "xlsx_styles")
            styles = len(groups[0])
            _require(groups[0].get("count", str(styles)) == str(styles), "xlsx_styles")
        # Ancillary properties/themes have no data role. Never follow relationships or import their text.
    return strings, styles


def _header(cell, strings):
    kind = cell.get("t")
    if kind == "inlineStr" and cell[0].tag == _q("is"):
        return _literal(cell[0])
    idx = cell[0].text or ""
    _require(kind == "s" and cell[0].tag == _q("v") and re.fullmatch("[0-9]{1,6}", idx)
             and int(idx) < len(strings), "xlsx_header", "E033")
    return strings[int(idx)]


def _column_number(letters):
    number = 0
    for ch in letters:
        number = number * 26 + ord(ch) - ord("A") + 1
    return number


def _table(rows, strings, styles):
    _require(len(rows) >= 2, "xlsx_data", "E031")
    _require(len(rows) <= documents.MAX_ROWS + 1, "xlsx_rows", "E053")
    width = len(rows[0])
    _require(width, "xlsx_header", "E033")
    _require(width <= documents.MAX_COLUMNS and width * (len(rows)-1) <= documents.MAX_CELLS,
             "xlsx_cells", "E053")
    text = StringIO(newline="")
    writer = csv.writer(text, delimiter="\t", lineterminator="\n")
    for n, row in enumerate(rows, 1):
        if row.get("r") != str(n) or len(row) != width:
            raise Diagnostic("E030", Span(n, 1), "xlsx_row")
        values = []
        for k, cell in enumerate(row, 1):
            address = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})", cell.get("r", ""))
            if not address or _column_number(address[1]) != k or address[2] != str(n):
                raise Diagnostic("E030", Span(n, k), "xlsx_cell")
            style = cell.get("s", "0")
            _require(re.fullmatch("[0-9]{1,6}", style) and int(style) < styles, "xlsx_style")
            _require(cell.attrib.keys() <= {"r", "s", "t"}, "xlsx_cell_attribute")
            if not len(cell):
                raise Diagnostic("E031", Span(n, k), "xlsx_missing")
            _require(len(cell) == 1, "xlsx_cell")
            if n == 1:
                values.append(_header(cell, strings))
            else:
                if cell.get("t", "n") != "n" or cell[0].tag != _q("v"):
                    raise Diagnostic("E034", Span(n, k), "xlsx_number")
                number = cell[0].text or ""
                _require(len(number) <= 129, "xlsx_number", "E053")
                values.append(number)
        writer.writerow(values)
        _require(text.tell() <= documents.MAX_CHARS, "xlsx_text", "E053")
    return documents.parse_table(text.getvalue(), delimiter="\t")


def _inspect(archive, parts, selected):
    _validate_types(archive, parts)
    _relationships(archive, parts, root=True)
    refs = _relationships(archive, parts, root=False)
    index = _sheet_index(_xml(archive, _BOOK, "workbook"), refs)
    _require(selected is None or selected in index, "xlsx_sheet", "E021")
    strings, styles = _metadata(archive, parts)
    result = None
    # Reject active markup anywhere in the package. Only extract values from the explicit sheet.
    for name, target in index.items():
        sheet = _xml(archive, target, "worksheet")
        _structure(sheet, _GRID_TREE)
        blocks = sheet.findall(_q("sheetData"))
        _require(len(blocks) == 1, "xlsx_grid")
        for element in chain(sheet.iter(_q("sheetFormatPr")), sheet.iter(_q("col")), blocks[0]):
            _require(element.get("hidden", "0") in {"0", "false"} and "s" not in element.attrib
                     and element.get("zeroHeight", "0") in {"0", "false"}
                     and "style" not in element.attrib, "xlsx_hidden_or_styled")
        if name == selected:
            result = _table(blocks[0], strings, styles)
        del blocks, sheet
    return tuple(index) if selected is None else result


def _load(path, selected):
    started = perf_counter()
    log.info("xlsx read started explicit_sheet=%s", selected is not None)
    try:
        target = documents._local(path, {".xlsx"})
        raw = documents._read(target)
        count = _check_zip(raw)
        with ZipFile(BytesIO(raw), "r", allowZip64=False) as archive:
            result = _inspect(archive, _parts(archive, count), selected)
    except Diagnostic as exc:
        log.debug("xlsx rejected code=%s elapsed=%.4f", exc.code, perf_counter()-started)
        raise
    except (BadZipFile, ET.ParseError, EOFError, ValueError, NotImplementedError,
            RuntimeError, struct.error, zlib.error) as exc:
        log.debug("xlsx package rejected type=%s elapsed=%.4f", type(exc).__name__, perf_counter()-started)
        raise Diagnostic("E035", detail="xlsx_package") from None
    except OSError as exc:
        log.exception("xlsx read failed elapsed=%.4f", perf_counter()-started)
        raise Diagnostic("E054", detail=type(exc).__name__) from None
    log.info("xlsx read completed size=%d elapsed=%.4f", len(result), perf_counter()-started)
    return result


def sheet_names(path) -> tuple[str, ...]:
    """Return visible sheet names in workbook order. Do not choose a sheet."""
    return _load(path, None)


def import_sheet(path, name: str) -> str:
    """Read one explicitly named sheet as an inline numeric table, starting at A1."""
    _require(type(name) is str and name.strip(), "xlsx_sheet", "E021")
    return _load(path, name)
