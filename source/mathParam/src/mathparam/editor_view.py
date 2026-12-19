"""Viewport-bound syntax colors and line numbers for the designer's editor canvas."""
from tkinter import TclError, font

from .language.editor import highlight
from .logging_api import get_logger

log = get_logger(__name__)


def _mix(widget, fg, bg, part):
    a, b = widget.winfo_rgb(fg), widget.winfo_rgb(bg)
    return "#" + "".join(f"{round((x*part+y*(1-part))/257):02x}" for x, y in zip(a, b))


class ScriptView:
    def __init__(self, work):
        self.work = work
        self.text = t = work.editor.text
        self.gutter = g = work.ui["行号画布"]
        self.pos = work.ui["编辑位置"]
        self._pending = None
        self._window = None
        self._cursor = None
        self._closed = False
        self.size = 11
        self._old_scroll = t.cget("yscrollcommand")
        self._old_horizontal = t.cget("xscrollcommand")
        t.configure(exportselection=False, yscrollcommand=self._scroll, xscrollcommand=self._horizontal,
                    padx=10, pady=10)
        g.configure(highlightthickness=0, borderwidth=0, takefocus=False)
        g.bind("<Button-1>", self._select_line, add="+")
        g.bind("<MouseWheel>", self._wheel, add="+")
        for widget in (t, g):
            widget.bind("<Control-MouseWheel>", self._zoom, add="+")
            if t.tk.call("tk", "windowingsystem") == "x11":
                for key in ("<Control-Button-4>", "<Control-Button-5>"):
                    widget.bind(key, self._zoom, add="+")
        t.bind("<Control-Key-0>", lambda e: self._set_size(11), add="+")
        for event in ("<Configure>", "<KeyRelease>", "<ButtonRelease-1>", "<FocusIn>", "<<Selection>>"):
            t.bind(event, self.schedule, add="+")
        g.bind("<Configure>", self.schedule, add="+")
        self.style()

    def style(self):
        w, t = self.work, self.text
        face = next((f for f in ("Cascadia Mono", "Consolas", "DejaVu Sans Mono") if f in w._fonts), w.family)
        self.face = face
        self._apply_font()
        self.pos.configure(font=(face, 9))
        background = t.cget("background")
        dark = sum(t.winfo_rgb(background))/3 < 32768
        colors = (("#8fbdff", "#f3bd73", "#87dbd2", "#eda3cf", "#81c598") if dark else
                  ("#1655aa", "#9b4b09", "#6b39ae", "#a72d57", "#197044"))
        for k, fg in zip(("keyword","number","function","string","comment"), colors, strict=True):
            t.tag_configure(k, foreground=fg)
        self.shade = _mix(t, colors[0], background, .18 if dark else .12)
        # Include the terminating newline to colour the unused width as well as
        # glyphs, including on an empty last line. Headings own their stronger tint.
        self.current_shade = _mix(t, colors[0], background, .115 if dark else .065)
        t.tag_configure("current_line", background=self.current_shade)
        t.tag_lower("current_line")
        self.muted = _mix(t, t.cget("foreground"), background, .62)
        self.ink = colors[0]
        self.gutter.configure(background=_mix(t,t.cget("foreground"),background,.055))
        t.tag_configure("block_heading", background=self.shade, foreground=colors[0])
        t.tag_raise("block_heading")
        t.tag_configure("search_match", background=_mix(t, colors[1], background, .3))
        t.tag_raise("search_match")
        t.tag_configure("issue", background=_mix(t, w.colors.danger, background, .18))
        t.tag_raise("issue")
        t.tag_raise("sel")
        self.refresh()

    def _apply_font(self):
        face, size = self.face, self.size
        self.text.configure(font=(face, size), tabs=(font.Font(root=self.text, font=(face,size)).measure("    "),))
        self.text.tag_configure("block_heading", font=(face, size, "bold"))
        self.font = (face, min(12, max(7, size-2)))

    def _set_size(self, size):
        size = max(7, min(36, size))
        if size != self.size:
            top = self.text.index("@0,0 linestart")
            self.size = size
            self._apply_font()
            self.text.yview(top)
            self.refresh()
            log.debug("model text zoom points=%d", size)
        return "break"

    def _zoom(self, event):
        delta = {4:120, 5:-120}.get(event.num, event.delta)
        if not delta:
            return "break"
        return self._set_size(self.size + (1 if delta>0 else -1)*max(1, abs(delta)//120))

    def _horizontal(self, first, last):
        if self._old_horizontal:
            self.text.tk.call(*self.text.tk.splitlist(self._old_horizontal), first, last)
        self.schedule()

    def _scroll(self, first, last):
        if self._old_scroll:
            self.text.tk.call(*self.text.tk.splitlist(self._old_scroll), first, last)
        self.schedule()

    def _wheel(self, event):
        self.text.yview_scroll(-int(event.delta/120)*3, "units")
        return "break"

    def _select_line(self, event):
        t = self.text
        self.work.columns.clear()
        a = t.index(f"@0,{event.y} linestart")
        nav = getattr(getattr(self.work, "commands", None), "navigation", None)
        number = int(a.split(".")[0])
        if event.x < 17 and nav and nav.marker(number):
            self.work._call(nav.toggle,number)
            return "break"
        t.tag_remove("sel","1.0","end")
        t.tag_add("sel",a,f"{a} lineend +1c")
        t.mark_set("insert",a)
        t.focus_set()
        self.schedule()
        return "break"

    def schedule(self, event=None):
        if not self._closed and self._pending is None:
            self._pending = self.text.after_idle(self.paint)

    def refresh(self):
        self._window = self._cursor = None
        self.schedule()

    def refresh_search(self):
        self._cursor = None
        self.schedule()

    def headings(self):
        t = self.text
        t.tag_remove("block_heading", "1.0", "end")
        for head in self.work.navigator.items:
            line = f"{head.line}.0"
            if t.get(line, line+" lineend").strip().split('"',1)[0].strip().casefold() in (
                    "question","问题","model","模型"):
                t.tag_add("block_heading", line, line+" lineend +1c")
        self.refresh()

    def _styles(self, first, last):
        t = self.text
        start = f"{max(1,first-6)}.0"
        end = t.index(f"{last+8}.end")
        if t.compare(end, ">", start+"+32768c"):
            end = t.index(start+"+32768c")
        for k in ("keyword","number","function","string","comment"):
            t.tag_remove(k,start,end)
        chunk = t.get(start, end)
        # No whole-book read or Python scan during a scroll or a search.
        first_line = max(1, first-6)
        last_line = int(end.partition(".")[0])
        regions = self.work.editor.python_folds()
        if any(r.open_line <= last_line and first_line <= r.close_line for r in regions):
            lines = chunk.split("\n")
            for r in regions:
                for n in range(max(r.open_line, first_line), min(r.close_line, last_line)+1):
                    lines[n-first_line] = " " * len(lines[n-first_line])
            chunk = "\n".join(lines)
        groups = {}
        for name,a,b in highlight(chunk,phase="P10"):
            groups.setdefault(name,[]).extend((f"{start}+{a}c",f"{start}+{b}c"))
        for kind,spans in groups.items():
            t.tag_add(kind,*spans)
        t.tag_raise("sel")

    def paint(self):
        self._pending = None
        if self._closed:
            return
        t, g = self.text, self.gutter
        try:
            if not t.winfo_ismapped():
                return
            line, col = map(int,t.index("insert").split("."))
            start = int(t.index("@0,0").partition(".")[0])
            stop = int(t.index(f"@0,{t.winfo_height()}").partition(".")[0])
            # This editor never wraps. Moving the vertical divider changes
            # the width, not the visible line range or the syntax colours.
            view = (start, stop)
            columns = getattr(self.work, "columns", None)
            if columns and columns.active:
                columns.refresh()
            self.pos.configure(text=self.work.t("cursor_line")+" "+str(line)+"  ·  "+
                               self.work.t("cursor_col")+" "+str(col+1))
            if self._window is None or self._window[:2] != view:
                self._window = view
                self._styles(start,stop)
            first = t.dlineinfo(f"{start}.0")
            marker = (view, line, first[1] if first else 0, g.winfo_width())
            if marker == self._cursor:
                return
            self._cursor = marker
            t.tag_remove("current_line", "1.0", "end")
            t.tag_add("current_line", f"{line}.0", f"{line}.end +1c")
            search = getattr(self.work, "search", None)
            if search is not None and search.text is t:
                search.paint(start, stop)
            g.delete("all")
            nav = getattr(getattr(self.work, "commands", None), "navigation", None)
            # Advance by display lines so a collapsed 10,000-row table costs one iteration.
            n = start-1
            for _ in range(500):
                nxt = start if n < start else int(t.index(f"{n}.0 +1 display lines").split(".")[0])
                if nxt <= n or nxt > stop+1:
                    break
                n = nxt
                box = t.dlineinfo(f"{n}.0")
                if not box:
                    continue
                y, height = box[1],box[3]
                active = n == line or "block_heading" in t.tag_names(f"{n}.0")
                if active:
                    fill = self.shade if "block_heading" in t.tag_names(f"{n}.0") else self.current_shade
                    g.create_rectangle(0,y,g.winfo_width(),y+height,fill=fill,outline="")
                if nav and (symbol := nav.marker(n)):
                    g.create_text(8,y+height/2,text=symbol,font=self.font,fill=self.ink)
                g.create_text(g.winfo_width()-6,y+height/2,text=str(n),anchor="e",font=self.font,
                              fill=self.ink if active else self.muted)
        except TclError:
            if not self._closed:
                log.exception("editor redraw failed")

    def close(self):
        self._closed = True
        if self._pending:
            self.text.after_cancel(self._pending)
            self._pending = None
