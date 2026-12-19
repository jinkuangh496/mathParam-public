"""Write passive Open XML documents from named, already materialized tables."""
from io import BytesIO
from itertools import chain
import re
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZipFile, ZIP_DEFLATED

from . import documents, tables
from .model import Diagnostic

_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
_MIME = "application/vnd.openxmlformats-officedocument."
_SS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_A = "http://schemas.openxmlformats.org/drawingml/2006/"
_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_BAD_TAB = re.compile(r"[\[\]:/\\?*]")
_LITERAL = re.compile(r"_(?=[xX][0-9a-fA-F]{4}_)")
_MAX_XML = 192 * 1024 * 1024


def _value(value):
    text = tables.display(value)
    if _INVALID.search(text):
        raise Diagnostic("E001", detail="archive_xml")
    return text


def _png(data):
    if type(data) is not bytes or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise Diagnostic("E035", detail="archive_png")
    if len(data) > documents.MAX_BYTES:
        raise Diagnostic("E053", detail="archive_image")
    # Only the application's existing plot dependency is needed. Do not load a file or URL.
    from PIL import Image
    try:
        with Image.open(BytesIO(data), formats=("PNG",)) as png:
            w,h = png.size
            if not w or not h or w*h > 32_000_000:
                raise Diagnostic("E053", detail="archive_image")
            png.verify()
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise Diagnostic("E035", detail="archive_png") from exc
    scale = min(1, 880/w, 570/h)
    return max(1,round(w*scale)), max(1,round(h*scale))


def _relationships(entries):
    items = "".join(f'<Relationship Id="rId{i}" Type="{_REL}/{kind}" Target="{target}"/>'
                    for i,(kind,target) in enumerate(entries,1))
    return f'<Relationships xmlns="{_PKG}">{items}</Relationships>'


class _Package:
    def __init__(self, z):
        self.z = z
        self.raw_size = 0
        self.types = {}

    def xml(self, path, content, mime=None):
        if mime:
            self.types[path] = _MIME + mime
        if isinstance(content,str):
            content = (content,)
        with self.z.open(path, "w") as part:
            part.write(_XML.encode())
            for chunk in content:
                data = chunk.encode()
                self.raw_size += len(data)
                if self.raw_size > _MAX_XML:
                    raise Diagnostic("E053",detail="archive_xml_size")
                part.write(data)

    def finish(self, root):
        self.xml("_rels/.rels", _relationships([("officeDocument",root)]))
        types = "".join(f'<Override PartName="/{path}" ContentType="{value}"/>'
                        for path,value in self.types.items())
        self.xml("[Content_Types].xml",
                 f'<Types xmlns="{_CT}"><Default Extension="rels" ContentType="application/'
                 'vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" '
                 'ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
                 + types + "</Types>")


def _picture(index, width, height, *, word):
    cx, cy = width*9525, height*9525
    tag = "pic" if word else "xdr"
    drawing = (f'<{tag}:pic><{tag}:nvPicPr><{tag}:cNvPr id="{index}" name="mathParam {index}"/>'
               f'<{tag}:cNvPicPr/></{tag}:nvPicPr><{tag}:blipFill><a:blip r:embed="rId{index}"/>'
               f'<a:stretch><a:fillRect/></a:stretch></{tag}:blipFill><{tag}:spPr><a:xfrm>'
               f'<a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
               f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></{tag}:spPr></{tag}:pic>')
    if not word:
        return f'<xdr:ext cx="{cx}" cy="{cy}"/>'+drawing
    return (f'<w:p><w:r><w:drawing><wp:inline><wp:extent cx="{cx}" cy="{cy}"/>'
            f'<wp:docPr id="{index}" name="mathParam {index}"/><a:graphic>'
            f'<a:graphicData uri="{_A}picture">{drawing}</a:graphicData></a:graphic>'
            '</wp:inline></w:drawing></w:r></w:p>')


def _column(index):
    name = ""
    while index:
        index,n = divmod(index-1,26)
        name = chr(65+n)+name
    return name


def _sheet_name(title, names):
    label = _BAD_TAB.sub("_",_value(title)).strip(" '") or "mathParam"
    for n in range(1,len(names)+2):
        tail = "" if n==1 else f" ({n})"
        stem = label.encode("utf-16-le")[:2*(31-len(tail))].decode("utf-16-le","ignore").rstrip(" '")
        candidate = (stem or "mathParam") + tail
        if candidate.casefold() not in names:
            names.add(candidate.casefold())
            return candidate
    raise Diagnostic("E035",detail="archive_sheet_name")


def _cell(value,ref,style):
    # An empty string is a data point in some chart types. A missing observation stays blank.
    if value is None:
        return f'<c r="{ref}" s="{style}"/>'
    text = _value(value)
    if type(value) in (int,float) and not (type(value) is int and abs(value)>999_999_999_999_999):
        return f'<c r="{ref}" s="{style}"><v>{text}</v></c>'
    if type(value) is bool:
        return f'<c r="{ref}" s="{style}" t="b"><v>{int(value)}</v></c>'
    if len(text.encode("utf-16-le"))>65534:
        raise Diagnostic("E053", detail="archive_cell_size")
    # Explicit inline strings make titles and edited cells inert, even when they start with "=".
    text = escape(_LITERAL.sub("_x005F_",text)).replace("\r","&#13;")
    return (f'<c r="{ref}" s="{style}" t="inlineStr"><is>'
            f'<t xml:space="preserve">{text}</t></is></c>')


def _sheet(sheet, *, figures=False):
    yield (f'<worksheet xmlns="{_SS}" xmlns:r="{_REL}"><sheetViews><sheetView workbookViewId="0">'
           '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
           '</sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/><cols>')
    for col,header in enumerate(sheet.headers,1):
        width = min(82,max(13,len(_value(header))*1.5+4,
                           *(min(82,len(_value(row[col-1]))+3) for row in sheet.rows[:24])))
        yield f'<col min="{col}" max="{col}" width="{width:g}" customWidth="1"/>'
    yield '</cols><sheetData>'
    for i,row in enumerate(chain((sheet.headers,),sheet.rows),1):
        cells = "".join(_cell(value,_column(j)+str(i),1 if i==1 else (2 if i%2==0 else 0))
                        for j,value in enumerate(row,1))
        attr = ' ht="27" customHeight="1"' if i==1 else ""
        yield f'<row r="{i}"{attr}>{cells}</row>'
    yield '</sheetData>'
    if sheet.rows and len(sheet.headers)>1:
        yield f'<autoFilter ref="A1:{_column(len(sheet.headers))}{1+len(sheet.rows)}"/>'
    if figures:
        yield '<drawing r:id="rId1"/>'
    yield '</worksheet>'


_STYLES = f"""<styleSheet xmlns="{_SS}">
<fonts count="2">
<font><sz val="11"/><color rgb="FF183347"/><name val="Calibri"/></font>
<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>
</fonts>
<fills count="4">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FF185276"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFEAF3F8"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="3">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="3" borderId="0" xfId="0" applyFill="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _drawings(pkg, number, dims):
    pkg.xml(f"xl/worksheets/_rels/sheet{number}.xml.rels",
            _relationships([("drawing","../drawings/drawing1.xml")]))
    items = []
    references = []
    position = 2
    for i,(w,h) in enumerate(dims,1):
        items.append('<xdr:oneCellAnchor><xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff>'
                     f'<xdr:row>{position}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>'
                     + _picture(i,w,h,word=False) + '<xdr:clientData/></xdr:oneCellAnchor>')
        position += (h+19)//20+2
        references.append(("image",f"../media/plot{i}.png"))
    pkg.xml("xl/drawings/drawing1.xml",f'<xdr:wsDr xmlns:xdr="{_A}spreadsheetDrawing" '
            f'xmlns:a="{_A}main" xmlns:r="{_REL}">'+"".join(items)+'</xdr:wsDr>',"drawing+xml")
    pkg.xml("xl/drawings/_rels/drawing1.xml.rels", _relationships(references))


def _excel(pkg, title, paragraphs, content, additions, chart_title, dims):
    sections = list(content)
    for label,text in paragraphs:
        lines = tuple((line,) for line in text.splitlines())
        if len(lines)>1_048_575:
            raise Diagnostic("E053",detail="archive_lines")
        sections.append((label,tables.Sheet((title+" · "+label,),lines)))
    plot_at = None
    if dims:
        sections.append((chart_title,tables.Sheet((chart_title,),())))
        plot_at = len(sections)
    sections.extend(additions)
    used = {"history"}
    tabs,refs = [],[]
    for n,(caption,sheet) in enumerate(sections,1):
        name = quoteattr(_sheet_name(caption,used))
        refs.append(("worksheet",f"worksheets/sheet{n}.xml"))
        tabs.append(f'<sheet name={name} sheetId="{n}" r:id="rId{n}"/>')
        pkg.xml(f"xl/worksheets/sheet{n}.xml",_sheet(sheet,figures=n==plot_at),
                "spreadsheetml.worksheet+xml")
    if plot_at:
        _drawings(pkg,plot_at,dims)
    refs.append(("styles","styles.xml"))
    pkg.xml("xl/styles.xml",_STYLES,"spreadsheetml.styles+xml")
    pkg.xml("xl/workbook.xml",f'<workbook xmlns="{_SS}" xmlns:r="{_REL}"><bookViews>'
            '<workbookView/></bookViews><sheets>'+"".join(tabs)+'</sheets></workbook>',
            "spreadsheetml.sheet.main+xml")
    pkg.xml("xl/_rels/workbook.xml.rels",_relationships(refs))
    pkg.finish("xl/workbook.xml")


def _paragraph(text, kind="body"):
    size,color,bold = {
        "title": (36,"124060",True), "heading": (25,"185276",True),
        "head": (18,"FFFFFF",True), "cell": (18,"183347",False),
        "body": (20,"183347",False),
    }[kind]
    value = escape(_value(text)).replace("\r\n","\n").replace("\r","\n")
    value = value.replace("\n",'</w:t><w:br/><w:t xml:space="preserve">')
    value = value.replace("\t",'</w:t><w:tab/><w:t xml:space="preserve">')
    keep = "<w:keepNext/>" if kind in ("heading","title") else ""
    space = 160 if keep else 42
    return (f'<w:p><w:pPr>{keep}<w:spacing w:after="{space}"/></w:pPr><w:r><w:rPr>'
            + ("<w:b/>" if bold else "")
            + f'<w:color w:val="{color}"/><w:sz w:val="{size}"/></w:rPr>'
              f'<w:t xml:space="preserve">{value}</w:t></w:r></w:p>')


def _word_tables(caption,sheet):
    # Repeat the identifying column when wide result views span multiple tables.
    count = len(sheet.headers)
    for start in range(1,max(2,count),7):
        selected = [0,*range(start,min(start+7,count))]
        width = 14760//len(selected)
        yield _paragraph(caption,"heading")
        yield ('<w:tbl><w:tblPr><w:tblW w:w="14760" w:type="dxa"/>'
               '<w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>'
               + f'<w:gridCol w:w="{width}"/>'*len(selected) + '</w:tblGrid>')
        for i,row in enumerate(chain((sheet.headers,),sheet.rows)):
            bg = "185276" if not i else ("EAF3F8" if i%2 else "F6FAFC")
            cells = [f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>'
                     f'<w:shd w:val="clear" w:fill="{bg}"/></w:tcPr>'
                     + _paragraph(row[j],"head" if not i else "cell") + '</w:tc>' for j in selected]
            repeat = '<w:trPr><w:tblHeader/></w:trPr>' if not i else ""
            yield "<w:tr>"+repeat+"".join(cells)+"</w:tr>"
        yield "</w:tbl>"


def _word_content(title,paragraphs,content,additions,chart_title,dims):
    yield (f'<w:document xmlns:w="{_W}" xmlns:r="{_REL}" xmlns:a="{_A}main" '
           f'xmlns:pic="{_A}picture" xmlns:wp="{_A}wordprocessingDrawing"><w:body>')
    yield _paragraph(title,"title")
    for label,text in paragraphs:
        yield _paragraph(label,"heading")
        for line in text.splitlines():
            yield _paragraph(line)
    if dims:
        yield _paragraph(chart_title,"heading")
        for i,(width,height) in enumerate(dims,1):
            yield _picture(i,width,height,word=True)
    for label,sheet in (*content,*additions):
        yield from _word_tables(label,sheet)
    yield ('<w:sectPr><w:pgSz w:w="16838" w:h="11906" w:orient="landscape"/>'
           '<w:pgMar w:top="920" w:right="980" w:bottom="920" w:left="980" '
           'w:header="500" w:footer="500" w:gutter="0"/></w:sectPr></w:body></w:document>')


def build_office(kind, title, paragraphs, content, additions, *, images, chart_title):
    if kind not in (".docx",".xlsx"):
        raise Diagnostic("E035",detail="archive_format")
    if len(images)>128 or len(additions)>128:
        raise Diagnostic("E053",detail="archive_parts")
    if any(type(data) is not bytes for data in images):
        raise Diagnostic("E035",detail="archive_png")
    if sum(map(len,images)) > documents.MAX_BYTES:
        raise Diagnostic("E053",detail="archive_images")
    dims = tuple(_png(image) for image in images)
    prefix = "word" if kind==".docx" else "xl"
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED, compresslevel=5) as z:
        pkg = _Package(z)
        for index,image in enumerate(images,1):
            z.writestr(f"{prefix}/media/plot{index}.png",image)
        if kind==".xlsx":
            _excel(pkg,title,paragraphs,content,additions,chart_title,dims)
        else:
            pkg.xml("word/document.xml",_word_content(title,paragraphs,content,additions,chart_title,dims),
                    "wordprocessingml.document.main+xml")
            if images:
                refs = [("image",f"media/plot{n}.png") for n in range(1,len(images)+1)]
                pkg.xml("word/_rels/document.xml.rels",_relationships(refs))
            pkg.finish("word/document.xml")
    return stream.getvalue()
