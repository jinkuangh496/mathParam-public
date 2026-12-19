"""Write a complete session history to one passive DOCX.

Public API: ``save_session(path, records, *, language="zh_CN",
family="Microsoft YaHei UI", overwrite=False) -> Path``.

Only frozen records are read. No model, solver, user Python code or Tk object is
started. Standard and custom figure payloads are replayed off-screen with the
existing plotting functions and embedded as PNG images.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields, is_dataclass
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PureWindowsPath
import posixpath
import re
from time import perf_counter
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from . import (
    documents,
    figure_builder,
    figure_render,
    i18n,
    plot_data,
    plot_geometry,
    plot_render,
    plot_surface,
    prediction_views,
    report,
    result_archive,
    result_archive_office as office,
    tables,
)
from .logging_api import get_logger
from .model import Diagnostic

__all__ = ["save_session", "save_session_documents"]

log = get_logger(__name__)

_PANEL_WIDTH = 1280
_PANEL_HEIGHT = 800
_CODE_CHUNK = 30_000
_FIELDS = frozenset((
    "time", "title", "kind", "source", "files", "result", "text", "sheets", "images", "panels",
))
_PATH_SPLIT = re.compile(r"[\\/]+")
_PALETTE = SimpleNamespace(
    bg="#ffffff", fg="#172033", primary="#265bd1", success="#0c866f",
    secondary="#536175", border="#dce2eb", warning="#905916",
)
_W = office._W


def _require(condition, code, detail):
    if not condition:
        raise Diagnostic(code, detail=detail)


def _text(value, limit, detail, *, allow_empty=True):
    _require(isinstance(value, str), "E052", detail)
    _require(not office._INVALID.search(value), "E001", "archive_xml")
    _require(len(value) <= limit, "E053", detail)
    _require(allow_empty or bool(value.strip()), "E052", detail)
    return value


def _relative_name(value):
    value = _text(value, 512, "session_file", allow_empty=False)
    windows = PureWindowsPath(value)
    _require(
        not value.startswith(("/", "\\"))
        and not windows.drive
        and not windows.is_absolute(),
        "E052",
        "session_file",
    )
    parts = _PATH_SPLIT.split(value)
    _require(
        all(part and part not in (".", "..") for part in parts),
        "E052",
        "session_file",
    )
    return value


def _one_line(value):
    return " ".join(office._value(value).split())


def _canonical(value):
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _canonical(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {
            str(key): _canonical(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (tuple, list)):
        return [_canonical(item) for item in value]
    if hasattr(value, "tolist"):
        return _canonical(value.tolist())
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return repr(value)


def _signature(value):
    payload = json.dumps(
        _canonical(value), ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=True,
    )
    return sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class _Bookmark:
    id: int
    name: str


class _Bookmarks:
    def __init__(self):
        self._next_id = 1
        self._next_name = {}
        self.names = set()

    def create(self, prefix):
        number = self._next_name.get(prefix, 0) + 1
        self._next_name[prefix] = number
        name = f"session_{prefix}_{number:05d}"
        _require(name not in self.names and len(name) <= 40, "E053", "session_bookmark")
        self.names.add(name)
        item = _Bookmark(self._next_id, name)
        self._next_id += 1
        return item


@dataclass(slots=True)
class _Sheet:
    caption: str
    sheet: tables.Sheet
    signature: str


@dataclass(frozen=True, slots=True)
class _Picture:
    title: str
    data: bytes
    width: int
    height: int
    media: int = 0


@dataclass(slots=True)
class _Entry:
    time: str
    title: str
    kind: str
    source: str
    text: str
    files: tuple
    result: Mapping | None
    sheets: tuple
    pictures: tuple


class _Canvas:
    """Minimal geometry source accepted by Scene; deliberately has no Tk attribute."""
    tk = None

    def __init__(self, width=_PANEL_WIDTH, height=_PANEL_HEIGHT, dpi=155.0):
        self.width = width
        self.height = height
        self.dpi = dpi

    def winfo_width(self):
        return self.width

    def winfo_height(self):
        return self.height

    def winfo_fpixels(self, _unit):
        return self.dpi


class _StandardView:
    """Headless counterpart of the chart controller's default recorded view."""

    def __init__(self, panel):
        self.panel = panel
        self.mode = "point_line"
        self.x_column = panel.initial_x
        self.y_column = 0
        self.x_scale = self.y_scale = "auto"
        self.legend_offset = None
        self.legend_start = 0
        self.grid = self.legend = True
        self.history = plot_geometry.History()
        self.preview = None
        self.selection = {}
        self._projection = None

    @property
    def window(self):
        return self.preview or self.history.current

    @property
    def selected_count(self):
        return 0

    @property
    def projection(self):
        if self._projection is None:
            self._projection = plot_geometry.Projection.build(
                self.panel, self.mode, self.x_column, self.y_column,
                self.x_scale, self.y_scale,
            )
        return self._projection

    @property
    def curves(self):
        if self._projection is not None:
            return self._projection.curves
        return plot_data.build_curves(self.panel, self.mode, self.x_column, self.y_column)


def _sheet_signature(sheet):
    result_archive._checked(sheet)
    digest = sha256()
    for row in (sheet.headers, *sheet.rows):
        digest.update(len(row).to_bytes(4, "big"))
        for value in row:
            text = office._value(value)
            _require(
                len(text.encode("utf-16-le")) <= 65_534,
                "E053",
                "archive_cell_size",
            )
            tag = type(value).__name__.encode("ascii", "replace")
            data = text.encode("utf-8")
            digest.update(len(tag).to_bytes(2, "big"))
            digest.update(tag)
            digest.update(len(data).to_bytes(8, "big"))
            digest.update(data)
    return digest.hexdigest()


def _valid_result(value):
    if value is None:
        return None
    _require(isinstance(value, Mapping), "E055", "archive_no_result")
    _require(value.get("action") == "run", "E055", "archive_no_result")
    blocks = value.get("blocks")
    _require(isinstance(blocks, (tuple, list)) and blocks, "E055", "archive_no_result")
    _require(all(isinstance(block, Mapping) for block in blocks), "E052", "session_result")
    return value


def _picture_from_scene(scene, title=""):
    if scene is None:
        return None
    data = plot_surface.encoded(scene)
    width, height = office._png(data)
    return _Picture(title, data, width, height)


def _render_custom(block, language, family):
    raw = block.get("figures")
    if isinstance(block.get("presentation"), (tuple, list)) and block["presentation"]:
        try:
            rebuilt = figure_builder.build(block, language)
        except (Diagnostic, AttributeError, KeyError, TypeError, ValueError, IndexError, OverflowError):
            log.warning("session figure rebuild fallback", exc_info=True)
            rebuilt = ()
        recorded_count = len(raw) if isinstance(raw, (tuple, list)) else 0
        if rebuilt and len(rebuilt) >= recorded_count:
            raw = rebuilt
    if not isinstance(raw, (tuple, list)) or not raw:
        return None
    views = figure_render.normalize_figures(raw)
    t = lambda key: prediction_views.text(language, key)
    images = []
    if not views:
        scene, _frames = figure_render.render(
            _Canvas(), [], 0, family, _PALETTE, t, "plot_no_data",
        )
        picture = _picture_from_scene(scene)
        return [picture] if picture is not None else []
    for view in views:
        title = _one_line(view.figure.title) if view.figure.title else ""
        try:
            scene, _frames = figure_render.render(
                _Canvas(), [view], 0, family, _PALETTE, t,
            )
            picture = _picture_from_scene(scene, title)
        except (plot_data.PlotIssue, ValueError, TypeError, OverflowError):
            log.warning("session figure skipped kind=custom", exc_info=True)
            scene, _frames = figure_render.render(
                _Canvas(), [], 0, family, _PALETTE, t, "plot_no_data",
            )
            picture = _picture_from_scene(scene, title)
        if picture is not None:
            images.append(picture)
    return images


def _render_standard(block, language, family):
    t = lambda key: prediction_views.text(language, key)
    try:
        panels = plot_data.make_panels(block)
    except plot_data.PlotIssue as issue:
        log.warning("session standard figure rejected key=%s", issue.key)
        scene, _frames = plot_render.render(
            _Canvas(), [], 0, block, family, _PALETTE, t, issue.key,
        )
        picture = _picture_from_scene(scene)
        return [picture] if picture is not None else []
    images = []
    for panel in panels:
        view = _StandardView(panel)
        title = ""
        try:
            scene, _frames = plot_render.render(
                _Canvas(), [view], 0, block, family, _PALETTE, t,
            )
            title = _one_line(plot_render._heading(view, t, False))
            picture = _picture_from_scene(scene, title)
        except (plot_data.PlotIssue, ValueError, TypeError, OverflowError):
            log.warning("session figure skipped kind=standard", exc_info=True)
            scene, _frames = plot_render.render(
                _Canvas(), [], 0, block, family, _PALETTE, t, "plot_no_data",
            )
            picture = _picture_from_scene(scene, title)
        if picture is not None:
            images.append(picture)
    return images


def _result_pictures(result, language, family):
    if result is None:
        return []
    images = []
    for block in result["blocks"]:
        if block.get("diagnostic"):
            continue
        custom = _render_custom(block, language, family)
        images.extend(custom if custom is not None else _render_standard(block, language, family))
    return images


def _prepare(records, language, family):
    if language not in i18n.LANGUAGES:
        raise Diagnostic("E052", detail="archive_language")
    _text(family, 128, "session_font", allow_empty=False)
    _require(
        isinstance(records, Sequence)
        and not isinstance(records, (str, bytes, bytearray)),
        "E052",
        "session_records",
    )
    _require(bool(records), "E052", "session_records")
    prepared = []
    image_bytes = 0
    media = {}
    rendered = {}
    for raw in records:
        _require(isinstance(raw, Mapping), "E052", "session_record")
        _require(set(raw) <= _FIELDS, "E052", "session_record")
        _require(
            {"time", "title", "kind", "source"} <= set(raw),
            "E052",
            "session_record",
        )
        time = _text(raw["time"], 128, "session_time", allow_empty=False).strip()
        _require(bool(time), "E052", "session_time")
        title = _text(raw["title"], 16_384, "session_title")
        kind = _text(raw["kind"], 256, "session_kind", allow_empty=False).strip()
        _require(bool(kind), "E052", "session_kind")
        source = _text(raw["source"], documents.MAX_CHARS, "session_source")
        text = raw.get("text")
        text = "" if text is None else _text(text, documents.MAX_CHARS, "session_text")
        result = _valid_result(raw.get("result"))

        raw_files = raw.get("files")
        raw_files = () if raw_files is None else raw_files
        _require(
            isinstance(raw_files, (tuple, list)), "E052",
            "session_files",
        )
        files = []
        for pair in raw_files:
            _require(
                isinstance(pair, (tuple, list)) and len(pair) == 2,
                "E052",
                "session_files",
            )
            name = _relative_name(pair[0])
            code = _text(pair[1], documents.MAX_CHARS, "session_python")
            files.append((name, code))

        raw_sheets = raw.get("sheets")
        raw_sheets = () if raw_sheets is None else raw_sheets
        _require(
            isinstance(raw_sheets, (tuple, list)), "E052",
            "session_sheets",
        )
        sheets = []
        for pair in raw_sheets:
            _require(
                isinstance(pair, (tuple, list)) and len(pair) == 2,
                "E052",
                "session_sheets",
            )
            caption = _text(pair[0], 1024, "session_sheets")
            sheet = pair[1]
            signature = _sheet_signature(sheet)
            sheets.append(_Sheet(caption, sheet, signature))

        raw_images = raw.get("images")
        raw_images = () if raw_images is None else raw_images
        _require(isinstance(raw_images, (tuple, list)), "E052", "archive_images")
        # A new F9 calculation often shares an unchanged plot with its solve.
        # Cache by frozen inputs to the renderer and embed identical media only once.
        panels = raw.get("panels", ())
        _require(isinstance(panels,(tuple,list)) and all(isinstance(item,Mapping) for item in panels),
                 "E052","session_panels")
        drawing = result or ({"blocks":panels} if panels else None)
        signature = _signature([{k:v for k,v in block.items() if not k.startswith("session_")}
                                for block in drawing["blocks"]]) if drawing else None
        if signature not in rendered:
            rendered[signature] = _result_pictures(drawing, language, family)
        pictures = list(rendered[signature])
        for data in raw_images:
            _require(type(data) is bytes, "E035", "archive_png")
            width, height = office._png(data)
            pictures.append(_Picture("", data, width, height))
        for position, picture in enumerate(pictures):
            digest = sha256(picture.data).digest()
            if digest not in media:
                image_bytes += len(picture.data)
                _require(image_bytes <= documents.MAX_BYTES, "E053", "archive_images")
                media[digest] = (len(media)+1, picture.data)
            index, data = media[digest]
            pictures[position] = _Picture(picture.title, data, picture.width, picture.height, index)

        prepared.append(_Entry(
            time, title, kind, source, text, tuple(files), result,
            tuple(sheets), tuple(pictures),
        ))
    return prepared


def _attr(value):
    return escape(value, {'"': "&quot;"})


def _text_xml(value):
    return escape(value).replace("\t", '</w:t><w:tab/><w:t xml:space="preserve">')


def _run_xml(value, *, hyperlink=False):
    if not value:
        return ""
    prop = '<w:rPr><w:rStyle w:val="Hyperlink"/></w:rPr>' if hyperlink else ""
    return (
        f'<w:r>{prop}<w:t xml:space="preserve">{_text_xml(value)}</w:t></w:r>'
    )


def _paragraph(value, style="Normal", *, bookmark=None, page_break=False, indent=False):
    text = office._value(value)
    ppr = [f'<w:pPr><w:pStyle w:val="{style}"/>']
    if page_break:
        ppr.append("<w:pageBreakBefore/>")
    if indent:
        ppr.append('<w:ind w:left="360" w:hanging="360"/>')
    ppr.append("</w:pPr>")
    content = _run_xml(text)
    if bookmark is not None:
        content = (
            f'<w:bookmarkStart w:id="{bookmark.id}" w:name="{_attr(bookmark.name)}"/>'
            f"{content}<w:bookmarkEnd w:id=\"{bookmark.id}\"/>"
        )
    return f'<w:p>{"".join(ppr)}{content}</w:p>'


def _hyperlink_paragraph(anchor, value, *, indent=False):
    text = office._value(value)
    ppr = (
        '<w:pPr><w:pStyle w:val="Normal"/>'
        + ('<w:ind w:left="360" w:hanging="360"/>' if indent else "")
        + "</w:pPr>"
    )
    link = (
        f'<w:hyperlink w:anchor="{_attr(anchor)}">'
        f"{_run_xml(text, hyperlink=True)}</w:hyperlink>"
    )
    return f"<w:p>{ppr}{link}</w:p>"


def _chunks(value, size):
    if not value:
        return ("",)
    return tuple(value[i:i + size] for i in range(0, len(value), size))


def _code_paragraphs(value, bookmark=None):
    text = office._value(value).replace("\r\n", "\n").replace("\r", "\n")
    first = True
    for line in text.split("\n"):
        for chunk in _chunks(line, _CODE_CHUNK):
            yield _paragraph(
                chunk, "CodeBlock", bookmark=bookmark if first else None,
            )
            first = False


def _body_paragraphs(value, style="Normal"):
    text = office._value(value).replace("\r\n", "\n").replace("\r", "\n")
    for line in text.split("\n"):
        for chunk in _chunks(line, 32_000):
            yield _paragraph(chunk, style)


def _word_widths(sheet, indices):
    """Assign spare space to the values that otherwise split across lines in Word."""
    from unicodedata import east_asian_width
    widths = [5] * len(indices)
    for row in (sheet.headers, *sheet.rows[:160]):
        for i, j in enumerate(indices):
            value = office._value(row[j])
            measured = sum(2 if east_asian_width(c) in ("W","F") else 1 for c in value[:50])
            widths[i] = min(42, max(widths[i], measured+2))
    result = [int(14760*w/sum(widths)) for w in widths]
    result[-1] += 14760-sum(result)
    return result


def _table_blocks(caption, sheet, bookmark=None):
    from itertools import chain
    count = len(sheet.headers)
    for start in range(1,max(2,count),7):
        picked = [0,*range(start,min(start+7,count))]
        widths = _word_widths(sheet,picked)
        title = caption if start==1 else f"{caption}   {(start-1)//7+1}/{(count+5)//7}"
        yield _paragraph(title, "Heading2", bookmark=bookmark if start==1 else None)
        yield ('<w:tbl><w:tblPr><w:tblW w:w="14760" w:type="dxa"/>'
               '<w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="14" w:type="dxa"/>'
               '<w:left w:w="64" w:type="dxa"/><w:bottom w:w="14" w:type="dxa"/>'
               '<w:right w:w="64" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>'
               + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + '</w:tblGrid>')
        for i,row in enumerate(chain((sheet.headers,),sheet.rows)):
            bg = "185276" if not i else ("EAF3F8" if i%2 else "F6FAFC")
            style = "cell" if i else "head"
            repeat = '<w:tblHeader/>' if i==0 else ''
            yield '<w:tr><w:trPr><w:cantSplit/>'+repeat+'</w:trPr>'
            for j,width in zip(picked,widths,strict=True):
                value = row[j]
                cell = office._paragraph(value,style).replace('w:after="42"', 'w:after="0" w:line="240" w:lineRule="auto"')
                align = '<w:jc w:val="right"/>' if i and type(value) in (int,float,bool) else ""
                keep = "<w:keepNext/>" if not i or (len(sheet.rows)<=4 and i<len(sheet.rows)) else ""
                cell = cell.replace("<w:pPr>","<w:pPr>"+keep).replace("</w:pPr>",align+"</w:pPr>")
                yield (f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>'
                       f'<w:shd w:val="clear" w:fill="{bg}"/></w:tcPr>'+cell+"</w:tc>")
            yield "</w:tr>"
        yield "</w:tbl>"


def _results(result,language):
    """Retain every measurement once, together with its prediction, error, weight and mask."""
    blocks = result["blocks"]
    t = lambda key: i18n.tr(language,key)
    for key in tables.views(blocks):
        if key in {"summary","model_text"}:
            # The report heading, plan and formula already identify the input.
            continue
        if key in {"table_data","stats_metrics","output_fit_rows"}:
            continue
        if key=="residuals" and all(row.get("plot_tables") for row in blocks):
            continue
        yield t(key), tables.snapshot(blocks,(),key,language)
    for row in blocks:
        for tab in row.get("plot_tables",()):
            label = tab.get("name") or f'{t("table")} {tab["index"]}'
            if tab.get("source"):
                label += "    "+tab["source"]
            for response in tab.get("responses",()):
                y=response["column"]
                caption = f'{t("table_data")}    {label}    {t("output_fit_rows")}    {y}'
                nums = tab["row_numbers"]
                columns = list(tab["columns"])
                labels = [t("row"), *columns]
                # The native table already stores the original observation column.
                values = [nums,*zip(*tab["rows"])]
                if y not in columns or tuple(values[1+columns.index(y)]) != tuple(response["observed"]):
                    labels.append(t("observed"))
                    values.append(response["observed"])
                labels.extend([t("predicted"),t("residuals"),t("weights"),t("plot_active")])
                values.extend([response["predictions"],response["residuals"],response["weights"],response["active"]])
                yield caption, tables.Sheet(tuple(labels),tuple(zip(*values,strict=True)))
        if row.get("plot_tables"):
            # Transpose statistics. A wide list of mostly empty columns is unreadable on paper.
            columns = []
            labels = [t("stats_metrics")]
            for index,title,response,metrics in report.score_records(row,t):
                caption = f'{index}  {title}  {response}'.strip() if index else t("all_table_total")
                records = [(t("loss_function"),metrics.get("loss")),(t("loss_value"),metrics.get("objective")),
                           (t("observation_count"),metrics.get("n")),*report.metrics_lines(metrics,t)]
                if not columns:
                    columns.append([label for label,_ in records])
                columns.append([v for _,v in records])
                labels.append(caption)
            if columns:
                rows = tuple(fields for fields in zip(*columns,strict=True) if any(v is not None for v in fields[1:]))
                yield t("stats_metrics"), tables.Sheet(tuple(labels),rows)
        history = row.get("optimization_history") or ()
        if history:
            labels = (t("generation_count"),"FE",t("target"),*row.get("parameter_names",()))
            rows = tuple((r.get("generation"),r.get("fe"),r.get("objective"),*r.get("parameters",()))
                         for r in history)
            if all(len(r)==len(labels) for r in rows):
                yield t("history"),tables.Sheet(labels,rows)
    yield from prediction_views.archive_sheets(blocks,language)


def _styles(family):
    fonts = (
        f'<w:rFonts w:ascii="{_attr(family)}" w:hAnsi="{_attr(family)}" '
        f'w:eastAsia="{_attr(family)}" w:cs="{_attr(family)}"/>'
    )
    code_fonts = (
        '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" '
        f'w:eastAsia="{_attr(family)}" w:cs="Consolas"/>'
    )
    return f"""<w:styles xmlns:w="{_W}">
<w:docDefaults><w:rPrDefault><w:rPr>{fonts}<w:sz w:val="21"/><w:szCs w:val="21"/>
<w:color w:val="183347"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>
<w:spacing w:after="90" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/>
<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:after="180"/></w:pPr>
<w:rPr><w:b/><w:color w:val="123E5A"/><w:sz w:val="36"/><w:szCs w:val="36"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="Heading 1"/><w:basedOn w:val="Normal"/>
<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="260" w:after="110"/>
<w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:color w:val="185276"/><w:sz w:val="28"/>
<w:szCs w:val="28"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="Heading 2"/><w:basedOn w:val="Normal"/>
<w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="180" w:after="70"/>
<w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:color w:val="185276"/><w:sz w:val="22"/>
<w:szCs w:val="22"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="CodeBlock"><w:name w:val="Code Block"/><w:basedOn w:val="Normal"/>
<w:qFormat/><w:pPr><w:shd w:val="clear" w:color="auto" w:fill="F3F6F9"/>
<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>
<w:ind w:left="120" w:right="120"/></w:pPr>
<w:rPr>{code_fonts}<w:color w:val="172033"/><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Caption"><w:name w:val="Caption"/><w:basedOn w:val="Normal"/>
<w:pPr><w:spacing w:before="40" w:after="130"/><w:jc w:val="center"/></w:pPr>
<w:rPr><w:i/><w:color w:val="536175"/><w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Meta"><w:name w:val="Session Meta"/><w:basedOn w:val="Normal"/>
<w:pPr><w:spacing w:after="50"/></w:pPr><w:rPr><w:color w:val="536175"/>
<w:sz w:val="18"/><w:szCs w:val="18"/></w:rPr></w:style>
<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/>
<w:rPr><w:color w:val="0563C1"/><w:u w:val="single"/></w:rPr></w:style>
</w:styles>"""


def _document(entries, language):
    t = lambda key: i18n.tr(language, key)
    bookmarks = _Bookmarks()
    # Allocate entry bookmarks before the table of contents so links lead forward
    # to stable anchors in the body.
    entry_bookmarks = [bookmarks.create("entry") for _ in entries]
    yield (
        f'<w:document xmlns:w="{_W}" xmlns:r="{office._REL}" '
        f'xmlns:a="{office._A}main" xmlns:pic="{office._A}picture" '
        f'xmlns:wp="{office._A}wordprocessingDrawing"><w:body>'
    )
    yield _paragraph(
        f'{t("session_history")} · {t("archive_title")}', "Title",
    )
    yield _paragraph(t("history"), "Heading1")
    for number, (entry, mark) in enumerate(zip(entries, entry_bookmarks, strict=True), 1):
        label = (
            f'{number}. {_one_line(entry.title or entry.kind)} · '
            f'{_one_line(entry.time)} · {_one_line(entry.kind)}'
        )
        yield _hyperlink_paragraph(mark.name, label, indent=True)

    code_seen = {}
    table_seen = {}
    image_index = 0
    for number, (entry, mark) in enumerate(zip(entries, entry_bookmarks, strict=True), 1):
        heading = (
            f'{number}. {_one_line(entry.title or entry.kind)} · '
            f'{_one_line(entry.time)} · {_one_line(entry.kind)}'
        )
        yield _paragraph(heading, "Heading1", bookmark=mark, page_break=number>1 or len(entries)>5)

        if entry.text:
            label = t("statement_result") if entry.result is None else t("details")
            yield _paragraph(label, "Heading2")
            yield from _body_paragraphs(entry.text)

        for name, code in entry.files:
            caption = f'{t("python_source")} · {name}'
            digest = sha256(code.encode("utf-8")).hexdigest()
            prior = code_seen.get(digest)
            if prior is not None:
                yield _paragraph(caption, "Heading2")
                yield _hyperlink_paragraph(
                    prior[0].name, f'{t("python_source")} · #{prior[1]}',
                )
            else:
                bookmark = bookmarks.create("code")
                code_seen[digest] = (bookmark, number)
                yield _paragraph(caption, "Heading2", bookmark=bookmark)
                yield from _code_paragraphs(code)

        if entry.source:
            digest = sha256(entry.source.encode("utf-8")).hexdigest()
            prior = code_seen.get(digest)
            if prior is not None:
                yield _paragraph(t("model_source"), "Heading2")
                yield _hyperlink_paragraph(
                    prior[0].name, f'{t("source")} · #{prior[1]}',
                )
            else:
                bookmark = bookmarks.create("code")
                code_seen[digest] = (bookmark, number)
                yield _paragraph(
                    t("model_source"), "Heading2", bookmark=bookmark,
                )
                yield from _code_paragraphs(entry.source)

        if entry.result is not None:
            try:
                # Keep the narrative concise here. Full rows, residuals, traces
                # and trajectories are preserved once in the result views below.
                printable = dict(entry.result,blocks=[dict(row,session_notice=None)
                                                    for row in entry.result["blocks"]])
                summary = report.as_text(printable, language, details=False)
                result_tables = [_Sheet(label,sheet,"") for label,sheet in _results(entry.result,language)]
            except Diagnostic:
                raise
            except (AttributeError, KeyError, TypeError, ValueError, IndexError, OverflowError) as exc:
                raise Diagnostic("E052", detail="session_result") from exc
            yield _paragraph(t("results")+("" if language in {"zh_CN","zh_TW","ja_JP"} else " ")+t("summary"), "Heading2")
            yield from _body_paragraphs(summary)
            for table in result_tables:
                table.signature = _sheet_signature(table.sheet)
                yield from _emit_sheet(
                    table, number, language, bookmarks, table_seen,
                )

        for table in entry.sheets:
            yield from _emit_sheet(
                table, number, language, bookmarks, table_seen,
            )

        if entry.pictures:
            yield _paragraph(t("plot"), "Heading2")
            total = len(entry.pictures)
            for index, picture in enumerate(entry.pictures, 1):
                image_index += 1
                xml = office._picture(image_index, picture.width, picture.height, word=True)
                xml = xml.replace("<w:p>", '<w:p><w:pPr><w:keepNext/><w:jc w:val="center"/></w:pPr>')
                yield xml.replace(f'r:embed="rId{image_index}"', f'r:embed="rId{picture.media}"')
                caption = f'{t("plot_panel")} {index}/{total}'
                if picture.title:
                    caption += f' · {picture.title}'
                yield _paragraph(caption, "Caption")

    yield (
        '<w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/>'
        '<w:pgMar w:top="920" w:right="980" w:bottom="920" w:left="980" '
        'w:header="500" w:footer="500" w:gutter="0"/></w:sectPr></w:body></w:document>'
    )


def _emit_sheet(table, entry_number, language, bookmarks, seen):
    t = lambda key: i18n.tr(language, key)
    caption = _one_line(table.caption) or t("table")
    prior = seen.get(table.signature)
    if prior is not None:
        yield _paragraph(caption, "Heading2")
        yield _hyperlink_paragraph(
            prior[0].name, f'{t("table")} · #{prior[1]}',
        )
        return
    bookmark = bookmarks.create("table")
    seen[table.signature] = (bookmark, entry_number)
    yield from _table_blocks(caption, table.sheet, bookmark)


def _package(entries, language, family):
    # Drawing instances have unique ids. Relationships point to distinct image bytes.
    all_images = {p.media: p.data for entry in entries for p in entry.pictures}
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED, compresslevel=5) as archive:
        package = office._Package(archive)
        for index, data in all_images.items():
            archive.writestr(f"word/media/image{index}.png", data)
        package.xml(
            "word/document.xml",
            _document(entries, language),
            "wordprocessingml.document.main+xml",
        )
        package.xml(
            "word/styles.xml", _styles(family),
            "wordprocessingml.styles+xml",
        )
        refs = [
            ("image", f"media/image{index}.png")
            for index in range(1, len(all_images) + 1)
        ]
        refs.append(("styles", "styles.xml"))
        package.xml("word/_rels/document.xml.rels", office._relationships(refs))
        package.finish("word/document.xml")
    return stream.getvalue()


def _verify_package(data, image_count):
    _require(len(data) <= documents.MAX_BYTES, "E053", "bytes")
    try:
        with ZipFile(BytesIO(data)) as archive:
            _require(archive.testzip() is None, "E054", "archive_integrity")
            names = archive.namelist()
            _require(len(names) == len(set(names)), "E054", "archive_integrity")
            _require(
                {"[Content_Types].xml", "_rels/.rels", "word/document.xml",
                 "word/styles.xml", "word/_rels/document.xml.rels"} <= set(names),
                "E054",
                "archive_integrity",
            )
            media = [name for name in names if name.startswith("word/media/")]
            _require(len(media) == image_count, "E054", "archive_integrity")
            resolved = set()
            for name in names:
                if not name.endswith(".rels"):
                    continue
                root = ET.fromstring(archive.read(name))
                base = posixpath.dirname(posixpath.dirname(name))
                for child in root:
                    _require("TargetMode" not in child.attrib, "E054", "archive_integrity")
                    target = posixpath.normpath(
                        posixpath.join(base, child.attrib.get("Target", "")),
                    )
                    _require(target in names, "E054", "archive_integrity")
                    resolved.add(target)
            _require(set(media) <= resolved, "E054", "archive_integrity")
            document = ET.fromstring(archive.read("word/document.xml"))
            ns = {"w": _W}
            starts = document.findall(".//w:bookmarkStart", ns)
            ends = document.findall(".//w:bookmarkEnd", ns)
            start_ids = [node.attrib.get(f"{{{_W}}}id") for node in starts]
            end_ids = [node.attrib.get(f"{{{_W}}}id") for node in ends]
            _require(
                len(start_ids) == len(set(start_ids))
                and sorted(start_ids) == sorted(end_ids),
                "E054",
                "archive_integrity",
            )
            names_marked = {
                node.attrib.get(f"{{{_W}}}name") for node in starts
                if node.attrib.get(f"{{{_W}}}name")
            }
            _require(len(names_marked) == len(starts), "E054", "archive_integrity")
            hyperlinks = document.findall(".//w:hyperlink", ns)
            anchors = {
                node.attrib.get(f"{{{_W}}}anchor") for node in hyperlinks
            }
            _require(
                all(anchor in names_marked for anchor in anchors),
                "E054",
                "archive_integrity",
            )
    except Diagnostic:
        raise
    except (ET.ParseError, OSError, RuntimeError, ValueError) as exc:
        raise Diagnostic("E054", detail="archive_integrity") from exc


def _serialize(records, language, family):
    """Validate the complete package before publishing any part of a session."""
    try:
        entries = _prepare(records,language,family)
        image_count = len({p.media for entry in entries for p in entry.pictures})
        data = _package(entries,language,family)
        _verify_package(data,image_count)
    except Diagnostic:
        raise
    except (AttributeError,KeyError,TypeError,ValueError,IndexError,OverflowError) as exc:
        raise Diagnostic("E052", detail="session_structure") from exc
    log.debug("session DOCX validated records=%d images=%d bytes=%d",len(entries),image_count,len(data))
    return data


def save_session(path, records, *, language="zh_CN", family="Microsoft YaHei UI",
                 overwrite=False) -> Path:
    """Save one file. Keep the same local size and overwrite checks as single-result exports."""
    started = perf_counter()
    log.info("session archive start")
    with documents._operation("session archive"):
        target = documents._local(path, {".docx"})
        _require(type(overwrite) is bool, "E052", "write_options")
        data = _serialize(records,language,family)
        documents._commit(target, data, None, overwrite)
    log.info("session archive saved entries=%d bytes=%d elapsed=%.4f",
             len(records), len(data), perf_counter()-started)
    return target


def _parts(records, language, family):
    try:
        yield _serialize(records,language,family)
    except Diagnostic as issue:
        if (issue.code!="E053" or issue.detail not in {"archive_images","bytes","archive_xml_size"}
                or len(records)<2):
            raise
        # Split only at complete calculation boundaries. Malformed inputs and
        # one oversize result still fail with the original diagnostic.
        middle = len(records)//2
        yield from _parts(records[:middle], language, family)
        yield from _parts(records[middle:], language, family)


def save_session_documents(path, records, *, language="zh_CN", family="Microsoft YaHei UI",
                           overwrite=False):
    """Save all records, splitting a large session into chronological Word volumes if necessary."""
    started = perf_counter()
    log.info("session export start")
    with documents._operation("session documents"):
        target = documents._local(path,{".docx"})
        _require(type(overwrite) is bool, "E052", "write_options")
        original = documents._existing(target)
        if original is not None and not overwrite:
            raise Diagnostic("E041",detail="exists")
        parts = list(_parts(records,language,family))
        additional = []
        if len(parts)>1:
            number = 1
            while True:
                batch = "" if number==1 else f" ({number})"
                additional = [target.with_name(f"{target.stem}{batch}-{i:03d}.docx")
                              for i in range(2,len(parts)+1)]
                if not any(p.exists() or p.is_symlink() or p.is_junction() for p in additional):
                    break
                number += 1
        created = []
        try:
            for other,data in zip(additional,parts[1:],strict=True):
                digest = documents._commit(other,data,None,False)
                created.append((other,digest))
            before = sha256(original).hexdigest() if original is not None else None
            documents._commit(target,parts[0],before,False)
        except Exception:
            # The chosen file is committed last. Remove only untouched extra
            # volumes created by this call, never pre-existing or modified files.
            for other,digest in created:
                try:
                    if (other.parent==target.parent and
                            sha256(documents._read(documents._local(other,{".docx"}))).hexdigest()==digest):
                        other.unlink()
                except (OSError, Diagnostic):
                    log.exception("retaining changed or inaccessible session volume")
            log.exception("session document write failed")
            raise
    log.info("session archive saved entries=%d documents=%d bytes=%d elapsed=%.4f",
             len(records),len(parts),sum(map(len,parts)),perf_counter()-started)
    return (target,*additional)
