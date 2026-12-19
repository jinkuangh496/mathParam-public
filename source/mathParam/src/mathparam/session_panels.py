"""Publish completed subwindow calculations to the owning workbench without replaying user code."""
from io import BytesIO
from pathlib import Path
from time import perf_counter
from tkinter import TclError

from . import plot_surface, tables
from .i18n import tr
from .logging_api import get_logger
from .model import Diagnostic
from .navigation import outline
from .prediction_editor import safe_book_blocks
from .postprocess import decorated

log = get_logger(__name__)


def _question(payload):
    source = payload.get("source", "")
    index = payload.get("block") or 1
    if not source:
        return "", ""
    try:
        part = safe_book_blocks(source)[index-1][1]
        return outline(part)[0].title, part
    except (Diagnostic, IndexError):
        return "", source


def _label(panel, key):
    return tr(panel.lang, key)


def _images(panel):
    """Copy drawing primitives from the panel, never pixels from the user's desktop."""
    canvas = panel.canvas
    if not canvas.winfo_exists():
        return ()
    width, height = canvas.winfo_width(), canvas.winfo_height()
    if width < 100 or height < 60:
        return ()
    try:
        def color(text):
            if not text:
                return ""
            r, g, b = canvas.winfo_rgb(text)
            return f"#{r//257:02x}{g//257:02x}{b//257:02x}"

        scene = plot_surface.Scene(canvas, width, height, panel.family, color(canvas.cget("background")), 1.)
        for identity in canvas.find_all():
            shape = canvas.type(identity)
            if shape not in ("line","text","rectangle","oval","polygon"):
                continue
            def value(key):
                return canvas.itemcget(identity, key)
            opts = {"fill": color(value("fill"))}
            if shape == "text":
                font = canvas.tk.splitlist(value("font"))
                pixels = int(font[1]) if len(font) > 1 and str(font[1]).lstrip("-").isdigit() else 10
                if pixels > 0:
                    pixels = -round(canvas.winfo_fpixels(f"{pixels}p"))
                opts.update(font=(panel.family,pixels,"bold" if "bold" in font else "normal"),
                            text=value("text"),anchor=value("anchor"))
            else:
                opts["width"] = float(value("width") or 1)
                if shape != "line":
                    opts["outline"] = color(value("outline"))
            scene.items.append(plot_surface.Mark(shape, tuple(canvas.coords(identity)), opts))
        return (plot_surface.encoded(scene),) if scene.items else ()
    except (OSError, ValueError, TclError, plot_surface.PlotIssue):
        log.exception("secondary plot capture failed")
        return ()


class Preview:
    """Scale a stored subwindow chart in the regular result canvas, retaining the original for export."""
    def __init__(self, data):
        from PIL import Image
        with Image.open(BytesIO(data), formats=("PNG",)) as img:
            self.original = img.convert("RGB")
        self.photo = None

    def image(self):
        return self.original

    def draw(self, canvas):
        from PIL import Image, ImageTk
        w,h = max(1,canvas.winfo_width()), max(1,canvas.winfo_height())
        copy = self.original.copy()
        copy.thumbnail((w,h), Image.Resampling.LANCZOS)
        self.photo = ImageTk.PhotoImage(copy, master=canvas)
        canvas.delete("series")
        canvas.create_image(w//2,h//2,image=self.photo,tags="series")


def _analysis(panel, journal):
    value, row, data = panel.value, panel.row, panel.data
    _, source = _question(dict(data["payload"],block=row["index"]))
    label = panel.t(panel.kind)
    sheets = []
    result = dict(index=row["index"], session_answer=value)
    images = ()
    if panel.kind == "parameter_sensitivity":
        from .figure_render import tsv
        from .profile_panel import _sheet_from_tsv
        result["figures"] = list(panel.profile.figures)
        if panel.profile.views:
            sheets.append((label, _sheet_from_tsv(tsv(panel.profile.views, panel.profile._t))))
    else:
        if panel.kind in ("slice","surface","predict","sensitivity","confidence"):
            sheets.append((label, tables.samples(value,panel.lang)))
        if value.get("candidates"):
            items = value["candidates"]
            headers = tuple(items[0])
            sheets.append((label, tables.Sheet(headers,tuple(tuple(it.get(k) for k in headers) for it in items))))
        images = _images(panel)
    journal.auxiliary(title=row.get("title") or label,kind="analysis",source=source,
                      text=label+"\n"+panel.output.get("1.0","end-1c"),
                      row=result, sheets=sheets, images=images, files=journal.files_for(row))


def _experiments(panel, journal):
    result = panel.result
    for trial in result.get("runs",()):
        response = trial.get("response")
        if response and response.get("action") == "run" and response.get("blocks"):
            payload = trial["payload"]
            times = {r["index"]:panel.timings[trial["index"]] for r in response["blocks"]
                     if trial["index"] in panel.timings}
            journal.add_run(decorated(response,payload,times), payload, kind="trial", refresh=False)
    title, source = _question(dict(source=panel.source,block=panel.request.get("block",1)))
    sheet = tables.trials(result,panel.lang,panel.timings)
    journal.auxiliary(title=title or panel.t("experiments"),kind="experiments",source=source,
                      text=panel.status.cget("text"),sheets=((panel.t("experiments"),sheet),),
                      images=_images(panel),row={"session_answer":list(sheet.rows)})


def _formulas(panel, journal):
    from .formula_search_panel import _RESULT_HEADERS, _result_row
    title, source = _question(dict(source=panel.source,block=panel.block))
    fits = panel.results
    complete = tables.Sheet(tuple(panel.t(key) for key in _RESULT_HEADERS),
                            tuple(_result_row(i,fit,full_precision=True) for i,fit in enumerate(fits,1)))
    data = tables.Sheet(tuple(panel._active_headers),tuple(tuple(row) for row in panel._result_data))
    labels = (panel.t("fs_title"),_label(panel,"data"))
    # Capture the model actually used in this window, even after editing the data grid.
    journal.auxiliary(title=title or panel._result_source_label or labels[0], kind="fs_title",
                      source=source, text=panel.status.cget("text")+"\n"+fits[0].value_formula,
                      sheets=((labels[0],complete),(labels[1],data)), images=_images(panel),
                      row={"session_variables":dict(fits[0].parameters),"session_answer":list(fits[0].predictions)})


def _workbook(panel, journal, result, point):
    book = panel.book
    matrices, values, plots, objective = result
    sheets = []
    for page, raw, matrix in zip(book.pages, matrices, values, strict=True):
        name = f"{page.index}  {page.title or 'table'}"
        for cells, label in ((raw, "model_source"),(matrix, "table_data")):
            width = max(len(r) for r in cells)
            sheet = tables.Sheet(tuple(str(i+1) for i in range(width)),
                                 tuple(tuple(r)+(None,)*(width-len(r)) for r in cells))
            sheets.append((name+" · "+_label(panel,label), sheet))
    for tab in plots:
        for response in tab.get("responses",()):
            sheet = tables.Sheet(tuple(_label(panel,k) for k in ("row","observed","predicted","residual")),
                                tuple(zip(tab["row_numbers"],response["observed"],
                                          response["predictions"],response["residuals"],strict=True)))
            sheets.append((f'{tab["index"]} · {response["column"]}',sheet))
    files = ()
    if book.model and book.model.prediction:
        files = tuple((Path(s.filename).name,s.code) for s in book.model.prediction.sources
                      if s.filename != "<inline>")
    params = dict(zip(book.names,point,strict=True))
    label = panel.t("title")
    title = book.model.title if book.model else ""
    parts = [label, "   ".join(f"{k} = {v}" for k,v in params.items())]
    if objective is not None:
        parts.append(f"{book.model.loss} = {objective:.12g}")
    row = dict(plot_tables=plots,session_variables=params,session_answer=objective)
    journal.auxiliary(title=title or label,kind="table_data",source=book.source,
                      text="\n".join(parts),sheets=sheets,row=row,files=files)


def _python(panel, journal, logs):
    code = panel.read()
    if panel.result and panel.result.get("blocks"):
        journal.add_run(decorated(panel.result,panel.data["payload"],{}), panel.data["payload"],
                        kind="custom_method",files=(("optimizer.py",code),),text=logs)
        journal.work.commands.sync()
        if not journal.work.busy:
            journal.work.set_busy(False)
        return
    journal.auxiliary(title="Python",kind="python_source",source=code,text=logs)


def publish(panel, kind, *args):
    """Handle result events on the Tk thread. Never grant permission or trigger new calculation."""
    journal = panel.data.get("session_log")
    if journal is None:
        return
    start = perf_counter()
    try:
        log.info("session calculation received kind=%s",kind)
        {"workbook":_workbook, "experiments":_experiments, "formulas":_formulas,
         "analysis":_analysis,"python":_python}[kind](panel, journal,*args)
        log.info("session calculation stored kind=%s elapsed=%.4f",kind,perf_counter()-start)
    except Exception:
        log.exception("session capture failed kind=%s",kind)
        journal.work.status("E054")
