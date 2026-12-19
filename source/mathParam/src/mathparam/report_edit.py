"""Local, undoable report edits, independent of the model and measured result."""
from .column_edit import ColumnEditor
from .logging_api import get_logger

log = get_logger(__name__)


def reserve_scrollbars(widget):
    """ttkbootstrap places both bars over the packed text. Reserve their footprints."""
    t, v, h = widget.text, widget.vbar, widget.hbar
    def resize(event=None):
        if t.winfo_manager() == "pack":
            # The themed frame can inset placed bars a second time.
            gap = max(2, t.winfo_x(), t.winfo_y()) + 2
            t.pack_configure(padx=(0, v.winfo_reqwidth()+gap), pady=(0, h.winfo_reqheight()+gap))
    resize()
    t.bind("<<ThemeChanged>>", resize, add="+")
    t.bind("<Map>", resize, add="+")


class ReportEditor:
    items = ()
    _folded = ()

    def __init__(self, work):
        self.work = work
        self.editor = self.code_view = self
        self.text = t = work.out
        self.size = 10
        t.configure(wrap="none", undo=True, maxundo=100, exportselection=False)
        self.columns = ColumnEditor(self)
        t.bind("<Control-MouseWheel>", self.zoom)
        t.bind("<Control-Key-0>", lambda e: self.set_size(10))
        t.bind("<<Modified>>", self.modified, add="+")
        for axis in ("xscrollcommand", "yscrollcommand"):
            command = t.tk.splitlist(t.cget(axis))
            def scroll(lo, hi, original=command):
                if original:
                    t.tk.call(*original, lo, hi)
                self.schedule()
            t.configure(**{axis: scroll})
        self.pending = None
        log.debug("report editing initialized")

    @property
    def busy(self):
        return self.work.busy or str(self.text.cget("state")) == "disabled"

    def read(self):
        return self.text.get("1.0", "end-1c")

    def offset(self, index="insert"):
        return len(self.text.get("1.0", index))

    def change(self, start, stop, value, *, focus=False):
        t = self.text
        t.edit_separator()
        t.replace(f"1.0+{start}c", f"1.0+{stop}c", value)
        t.edit_separator()
        log.debug("edited report span=%d replacement=%d", stop-start, len(value))

    def modified(self, event):
        if self.text.edit_modified():
            self.text.edit_modified(False)
            self.columns.changed()
            if self.work.search.editor is self:
                self.work.search.changed()

    def reset(self):
        self.columns.clear()
        self.text.edit_reset()
        self.text.edit_modified(False)

    def schedule(self):
        if self.pending is None:
            self.pending = self.text.after_idle(self.refresh)

    def refresh(self):
        self.pending = None
        if self.columns.active:
            self.columns.refresh()
        search = getattr(self.work, "search", None)
        if search and search.text is self.text:
            search._paint_visible()

    def zoom(self, event):
        return self.set_size(self.size + (1 if event.delta > 0 else -1) * max(1, abs(event.delta)//120))

    def set_size(self, size):
        self.size = max(7, min(36, size))
        face = self.work.family
        self.text.configure(font=(face, self.size))
        for tag, extra, weight in (("heading",2,"bold"), ("answer",3,"bold"), ("body",0,"normal"),
                                   ("formula",0,"bold"), ("muted",0,"normal"), ("error",0,"bold")):
            self.text.tag_configure(tag, font=(face, self.size+extra, weight))
        self.schedule()
        log.debug("report zoom points=%d", self.size)
        return "break"
