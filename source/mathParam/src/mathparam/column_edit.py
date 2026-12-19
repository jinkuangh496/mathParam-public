"""Column selections and additional carets on the existing unwrapped Tk Text."""
from dataclasses import dataclass
from time import perf_counter
import tkinter as tk
from tkinter import font

from .documents import MAX_CHARS
from .logging_api import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class Range:
    start: str
    stop: str
    pad: int = 0  # virtual spaces to the left of a caret past end of line

    @property
    def row(self):
        return int(self.start.split(".", 1)[0])

    def order(self):
        return self.row, int(self.start.split(".", 1)[1]), self.pad


class ColumnEditor:
    """A press is provisional until it becomes either an Alt click or a drag."""

    tag = "column_selection"

    def __init__(self, work):
        self.work = work
        self.text = t = work.editor.text
        self.ranges = ()
        self._anchor = self._drag = self._timer = None
        self._markers = []
        self._own_change = False
        self._font = None
        # A local binding tag precedes existing shortcuts and the native Text
        # class. Ordinary selections and navigation stay entirely native.
        tag = "mp_columns_" + str(t)
        t.bindtags((tag, *t.bindtags()))
        for event, action in (
            ("<Alt-ButtonPress-1>", self._press), ("<ButtonPress-1>", self.clear),
            ("<B1-Motion>", self._motion), ("<ButtonRelease-1>", self._release),
            ("<KeyPress>", self._key), ("<<Copy>>", self.copy),
            ("<<Paste>>", self.paste), ("<<Cut>>", self.cut),
            ("<<Undo>>", self.clear), ("<<Redo>>", self.clear),
            ("<<SelectAll>>", self.clear),
        ):
            t.bind_class(tag, event, action)
        t.tag_configure(self.tag, background=t.cget("selectbackground"),
                        foreground=t.cget("selectforeground"))
        t.tag_raise(self.tag)
        t.tag_raise("sel")

    @property
    def active(self):
        return bool(self.ranges)

    @property
    def selected(self):
        return any(r.start != r.stop for r in self.ranges)

    def clear(self, event=None):
        self._stop_scroll()
        self._anchor = self._drag = None
        if self.ranges:
            self.text.tag_remove(self.tag, "1.0", "end")
            self.ranges = ()
            self._hide(0)

    def changed(self):
        if not self._own_change:
            self.clear()
        self._own_change = False

    def _space(self):
        face = self.text.cget("font")
        if self._font != face:
            self._font = face
            self._cell = max(1, font.Font(root=self.text, font=face).measure(" "))
        return self._cell

    def _coords(self, x, y):
        t = self.text
        row = int(t.index(f"@{x},{y}").partition(".")[0])
        info = t.dlineinfo(f"{row}.0")
        return row, max(0, x - (info[0] if info else int(t.cget("padx"))))

    def _at(self, row, offset):
        """Snap a pixel in document coordinates to the nearest character edge.

        Counting text layout pixels works across tabs, CJK and horizontal
        scrolling. Tk +Nc moves by characters even on a UTF-16 Tk build.
        """
        t = self.text
        first, end = f"{row}.0", f"{row}.end"
        width = (t.count(first, end, "xpixels") or (0,))[0]
        if offset >= width:
            return t.index(end), round((offset-width)/self._space())
        lo, left = 0, 0
        hi, right = len(t.get(first, end)), width
        while hi-lo > 1:
            mid = (lo+hi)//2
            px = (t.count(first, f"{first}+{mid}c", "xpixels") or (0,))[0]
            if px <= offset:
                lo, left = mid, px
            else:
                hi, right = mid, px
        return t.index(f"{first}+{lo if offset-left < right-offset else hi}c"), 0

    def _press(self, event):
        if self.work.busy:
            return "break"
        t = self.text
        t.focus_set()
        if self.work.editor.items:
            self.work.editor._dismiss()
        self._stop_scroll()
        self._anchor = self._coords(event.x, event.y)
        self._drag = None
        return "break"

    def _motion(self, event):
        if self._anchor is None:
            return
        self._stop_scroll()
        self._drag_to(event.x, event.y)
        return "break"

    def _drag_to(self, x, y):
        self._timer = None
        t = self.text
        if self._anchor is None or self.work.busy:
            return
        dx = -1 if x < 0 else int(x >= t.winfo_width())
        dy = -1 if y < 0 else int(y >= t.winfo_height())
        if dx or dy:
            if dx:
                t.xview_scroll(dx, "units")
            if dy:
                t.yview_scroll(dy, "units")
            self._timer = t.after(50, self._drag_to, x, y)
        row, offset = self._coords(x, y)
        start, edge = self._anchor
        if self._drag is None and start == row and abs(offset-edge) < 3:
            return
        if self._drag == (row, offset):
            return
        self._drag = row, offset
        left, right = sorted((edge, offset))
        first, last = sorted((row, start))
        regions = self.work.editor.python_folds() if self.work.editor._folded else ()
        hidden = [r for r in regions if r.index in self.work.editor._folded]
        ranges = []
        for n in range(first, last+1):
            if any(r.open_line <= n <= r.close_line for r in hidden):
                continue
            a, pad = self._at(n, left)
            b, _ = self._at(n, right)
            ranges.append(Range(a, b, pad))
        if ranges:
            # Moving the native insert mark during a drag can change the
            # active question and trigger a menu rebuild for every mouse move.
            self._show(ranges)

    def _stop_scroll(self):
        if self._timer is not None:
            self.text.after_cancel(self._timer)
            self._timer = None

    def _release(self, event):
        if self._anchor is None:
            return
        self._stop_scroll()
        if self.work.busy:
            self.clear()
            return "break"
        self._drag_to(event.x, event.y)
        self._stop_scroll()
        t = self.text
        if self._drag is None:
            position, pad = self._at(*self._anchor)
            new = Range(position, position, pad)
            caret = t.index("insert")
            ranges = [Range(r.stop, r.stop, r.pad) for r in self.ranges] or [Range(caret, caret)]
            if new in ranges:
                if len(ranges) > 1:
                    ranges.remove(new)
            else:
                ranges.append(new)
            t.mark_set("insert", ranges[-1].stop)
            if len(ranges) == 1 and not ranges[0].pad:
                self.clear()
            else:
                self._show(sorted(ranges, key=Range.order))
        elif self.ranges:
            t.mark_set("insert", self._at(*self._drag)[0])
        self._anchor = self._drag = None
        self.work.code_view.schedule()
        log.debug("column selection targets=%d selected=%s", len(self.ranges), self.selected)
        return "break"

    def _show(self, ranges):
        t = self.text
        t.tag_remove("sel", "1.0", "end")
        t.tag_remove(self.tag, "1.0", "end")
        self.ranges = tuple(ranges)
        spans = [idx for r in self.ranges if r.start != r.stop for idx in (r.start, r.stop)]
        if spans:
            t.tag_add(self.tag, *spans)
            t.tag_raise(self.tag)
        self.refresh()

    def _hide(self, first):
        for marker in self._markers[first:]:
            marker.place_forget()

    def _forward(self, event, sequence):
        # A drawn caret occupies two pixels. Treat clicks on it like clicks
        # on the underlying document, including a second Alt click to remove.
        self.text.event_generate(sequence, state=event.state,
                                 x=event.x_root-self.text.winfo_rootx(), y=event.y_root-self.text.winfo_rooty())
        return "break"

    def refresh(self):
        """Draw only visible, transient insertion bars without changing text or undo history."""
        t = self.text
        first = int(t.index("@0,0").partition(".")[0])
        last = int(t.index(f"@0,{t.winfo_height()}").partition(".")[0])
        visible = 0
        for r in self.ranges:
            if r.row > last:
                break
            if r.row < first:
                continue
            box = t.bbox(r.stop)
            if not box:
                continue
            x, y, _, height = box
            x += r.pad*self._space()
            if x < 0 or x >= t.winfo_width():
                continue
            if visible == len(self._markers):
                marker = tk.Frame(t, background=t.cget("insertbackground"), takefocus=False)
                for sequence in ("<ButtonPress-1>", "<B1-Motion>", "<ButtonRelease-1>"):
                    marker.bind(sequence, lambda e, seq=sequence: self._forward(e, seq))
                self._markers.append(marker)
            self._markers[visible].place(x=x, y=y, width=2, height=max(1, height))
            visible += 1
        self._hide(visible)

    def _key(self, event):
        if not self.active:
            return
        key = event.keysym
        if key == "Escape":
            self.clear()
            return "break"
        if key in ("Left", "Right", "Up", "Down", "Prior", "Next", "Home", "End"):
            self.clear()
            return
        if event.state & 4:
            # Leave editor shortcuts and platform clipboard bindings intact.
            if key.lower() in ("a", "z", "y"):
                self.clear()
            return
        if key in ("BackSpace", "Delete"):
            return self._edit("", key)
        if key in ("Return", "KP_Enter", "Tab"):
            return self._edit("\t" if key == "Tab" else "\n")
        if event.char and event.char >= " " and event.char != "\x7f" and not event.state & 0x20000:
            return self._edit(event.char)

    def copy(self, event=None):
        if not self.active:
            return
        if self.selected:
            t = self.text
            value = "\n".join(t.get(r.start, r.stop) for r in self.ranges)
            t.clipboard_clear()
            t.clipboard_append(value)
        return "break"

    def cut(self, event=None):
        if not self.active:
            return
        self.copy()
        return self._edit("")

    def paste(self, event=None):
        if not self.active:
            return
        try:
            value = self.text.clipboard_get().replace("\r\n", "\n").replace("\r", "\n")
        except tk.TclError:
            return "break"
        return self._edit(value, "Paste")

    def _edit(self, value, key=None):
        """Apply right to left. Tk marks track post-edit carets across line breaks."""
        if self.work.busy:
            return "break"
        t = self.text
        started = perf_counter()
        parts = value.split("\n") if key == "Paste" else []
        if len(parts) == len(self.ranges)+1 and parts[-1] == "":
            parts.pop()
        distribute = len(parts) == len(self.ranges)
        edits = []
        for i, r in enumerate(self.ranges):
            a, b, pad = r.start, r.stop, r.pad
            replacement = parts[i] if distribute else value
            if a == b and key == "BackSpace":
                if pad:
                    pad -= 1
                elif not a.endswith(".0"):
                    a = t.index(a+"-1c")
            elif a == b and key == "Delete" and not pad and t.compare(b, "<", b+" lineend"):
                b = t.index(b+"+1c")
            if replacement and pad:
                replacement = " "*pad + replacement
                pad = 0
            edits.append((a, b, replacement, pad))
        if sum(len(e[2]) for e in edits) > MAX_CHARS or "\0" in value:
            t.bell()
            return "break"
        marks = []
        old = t.cget("autoseparators")
        t.configure(autoseparators=False)
        t.edit_separator()
        try:
            for i, (a, b, replacement, pad) in enumerate(reversed(edits)):
                mark = f"mp_caret_{i}"
                if a != b or replacement:
                    self._own_change = True
                    t.replace(a, b, replacement)
                t.mark_set(mark, f"{a}+{len(replacement)}c")
                marks.append((mark, pad))
            carets = {Range(t.index(mark), t.index(mark), pad) for mark, pad in marks}
        finally:
            for mark, _ in marks:
                t.mark_unset(mark)
            t.edit_separator()
            t.configure(autoseparators=old)
        ordered = sorted(carets, key=Range.order)
        self._show(ordered)
        t.mark_set("insert", ordered[-1].stop)
        t.see("insert")
        self.work.code_view.refresh()
        log.debug("multi edit targets=%d elapsed=%.5f", len(edits), perf_counter()-started)
        return "break"
