"""Literal search for the model editor and read-only help view, plus model replacement."""
from array import array
from bisect import bisect_left, bisect_right
from functools import partial
import re
import tkinter as tk
from time import perf_counter

from .documents import MAX_CHARS
from .editing import visible_text
from .editor_view import _mix
from .logging_api import get_logger
from .model import Diagnostic

log = get_logger(__name__)


class Matches:
    """Non-overlapping, original Unicode offsets. No regular expression or template input."""

    def __init__(self, text, term, sensitive=False, *, lines=None, defer=False):
        self.text = text
        self.term = term
        self.sensitive = sensitive
        self.starts = array("I")
        self.lines = lines if lines is not None else array("I", [0])
        self.indexed = lines is not None
        if len(text) > MAX_CHARS:
            raise Diagnostic("E053", detail="source")
        if not defer:
            for _ in self.scan():
                pass

    def scan(self):
        """Yield at bounded intervals, including for a dense one-letter search.

        A start belongs to exactly one chunk. Extend the far edge so a match
        crossing it is found, then skip past that match in the next chunk.
        """
        data, term = self.text, self.term
        if not term or len(term) > len(data):
            return
        if not self.indexed:
            newline = re.compile("\n")
            for pos in range(0, len(data), 16384):
                self.lines.extend(m.end() for m in newline.finditer(data, pos, pos+16384))
                yield
            self.indexed = True
        pattern = re.compile(re.escape(term), 0 if self.sensitive else re.IGNORECASE)
        width = len(term)
        pos = 0
        while pos <= len(data)-width:
            edge = min(pos + 65536, len(data))
            for i, found in enumerate(pattern.finditer(data, pos, edge+width-1), 1):
                self.starts.append(found.start())
                if not i % 2048:
                    yield
            pos = max(edge, self.starts[-1]+width if self.starts else 0)
            yield

    def __len__(self):
        return len(self.starts)

    def locate(self, cursor, backwards=False):
        if not self.starts:
            return None
        if backwards:
            return (bisect_right(self.starts, cursor-len(self.term))-1) % len(self)
        return bisect_left(self.starts, cursor) % len(self)

    def span(self, index):
        start = self.starts[index]
        return start, start+len(self.term)

    def position(self, offset):
        line = bisect_right(self.lines, offset)
        return f"{line}.0+{offset-self.lines[line-1]}c"

    def replace(self, replacement, index=None):
        """Return one bounded edit, suitable for a single Text.replace undo record."""
        if not self.starts:
            return None
        replacement = visible_text(replacement)
        if "\0" in replacement:
            raise Diagnostic("E052")
        count = len(self) if index is None else 1
        if len(self.text)+count*(len(replacement)-len(self.term)) > MAX_CHARS:
            raise Diagnostic("E053", detail="source")
        if index is not None:
            a, b = self.span(index)
            return a, b, replacement
        a, b = self.starts[0], self.starts[-1]+len(self.term)
        section = self.text[a:b]
        if self.sensitive:
            result = section.replace(self.term, replacement)
        else:
            # In particular, \1, \n and Windows paths are text, not backreferences.
            result = re.sub(re.escape(self.term), replacement.replace("\\", "\\\\"),
                            section, flags=re.IGNORECASE)
        return a, b, result


class SearchEditor:
    """The host owns all widgets, language and document invalidation."""

    _replace_controls = ("替换内容", "替换当前", "替换全部")

    def __init__(self, work):
        self.work = work
        self.ui = work.ui
        self.editor = work.editor
        self.text = self.editor.text
        self.bar = self.ui["查找条"]
        self.query = self.ui["查找内容"]
        self.replacement = self.ui["替换内容"]
        self.counter = self.ui["查找计数"]
        self.visible = self.replacing = self.sensitive = False
        self._pending = self._matches = self._index = None
        self._snapshot = self._lines = None
        self._generation = 0
        self._anchor = 0
        self._busy = bool(work.busy)
        self._editing = False
        self._helping = False
        self._buttons = {
            "查找上个": self.previous, "查找下个": self.next, "替换当前": self.replace_current,
            "替换全部": self.replace_all, "关闭查找": self.close, "区分大小写": self.toggle_case,
        }
        for key, fn in self._buttons.items():
            self.ui[key].configure(command=partial(work._call, fn))

        entry = self.query.entry
        self._var = tk.StringVar(master=entry, value=self.query.get())
        entry.configure(textvariable=self._var, exportselection=False)
        self.replacement.entry.configure(exportselection=False)
        self._var.trace_add("write", self._typed)
        controls = [self.text]
        out = getattr(work, "out", None)
        if out is not None and out is not self.text:
            controls.append(out)
        controls.extend((self.query.entry, self.replacement.entry, work.form.root))
        for control in controls:
            for sequence, fn in (("<Control-f>", self.open), ("<Control-h>", partial(self.open, True)),
                                 ("<F3>", self.next), ("<Shift-F3>", self.previous)):
                control.bind(sequence, partial(self._key, fn), add="+")
        for field in (self.query.entry, self.replacement.entry):
            field.bind("<Escape>", partial(self._key, self.close), add="+")
            field.bind("<Shift-Return>", partial(self._key, self.previous), add="+")
        self.query.entry.bind("<Return>", partial(self._key, self.next), add="+")
        self.replacement.entry.bind("<Return>", partial(self._key, self.replace_current), add="+")
        hints = {"查找内容": "search_hint", "替换内容": "search_replace_hint",
                 "查找上个": "search_previous", "查找下个": "search_next",
                 "区分大小写": "search_case", "关闭查找": "search_close",
                 "替换当前": "search_replace_one", "替换全部": "search_replace_all"}
        for key, hint in hints.items():
            widget = self.ui[key].entry if key in ("查找内容", "替换内容") else self.ui[key]
            widget.bind("<Enter>", partial(self._hint, hint), add="+")
            widget.bind("<Leave>", self._status, add="+")
        self.translate()
        self.enable(self._busy)
        self._height(0)

    def _height(self, height):
        rows, _, _, _, _, arrange = self.ui["模型区"]._py880_track_runtime
        rows[0][1] = height
        arrange()

    @property
    def count(self):
        return len(self._matches) if self._matches is not None else 0

    def _key(self, fn, event):
        w = self.work
        if event is not None and not self._blocked() and not getattr(w, "helping", False):
            target = getattr(w, "report_editor", None) if event.widget is getattr(w, "out", None) else (
                w.editor if event.widget is w.editor.text else None)
            if target is not None and target is not self.editor:
                self.close()
                self.editor = target
                self.text = target.text
                self._snapshot = self._lines = None
        self.work._call(fn)
        return "break"

    def _hint(self, key, event=None):
        policy = getattr(self.work,"hint_policy",None)
        if not self._busy and self.visible and (not policy or policy.allows("navigation")):
            self.ui["使用提示"].configure(text=self.work.t(key))

    def _status(self, event=None):
        self.work.status(*self.work._status)

    def translate(self):
        face = self.work.family
        for name, symbol in (("查找上个","↑"), ("查找下个","↓"), ("关闭查找","×")):
            self.ui[name].configure(text=symbol, font=(face, 12))
        self.ui["区分大小写"].configure(text="✓ Aa" if self.sensitive else "Aa", font=(face, 9))
        self.ui["替换当前"].configure(text=self.work.t("search_replace_one"), font=(face, 9))
        self.ui["替换全部"].configure(text=self.work.t("search_replace_all"), font=(face, 9))
        for name in ("查找内容", "替换内容", "查找计数"):
            self.ui[name].configure(font=(face, 9))
        self._display()

    def enable(self, busy):
        self._busy = bool(busy)
        for name in (*self._buttons, "查找内容", "替换内容"):
            hidden = not self.visible or (name in self._replace_controls and not self.replacing)
            state = "disabled" if hidden or (busy and name != "关闭查找") else "normal"
            self.ui[name].configure(state=state)
        if busy:
            self._cancel()
        elif self.visible and self._matches is None:
            self._typed()

    def _blocked(self):
        return self._busy or self.work.busy

    def _read_target(self):
        if self._helping:
            return self.text.get("1.0", "end-1c")
        return self.editor.read()

    def _offset(self):
        if not self._helping:
            return self.editor.offset()
        spans = self.text.tag_ranges("sel")
        index = spans[0] if len(spans) == 2 else "insert"
        try:
            return len(self.text.get("1.0", index))
        except (AttributeError, tk.TclError, TypeError):
            return 0

    def _style_help_target(self):
        if not self._helping and self.editor is self.work.editor:
            return
        target = self.text
        required = ("cget", "winfo_rgb", "tag_configure", "tag_raise")
        if not all(callable(getattr(target, name, None)) for name in required):
            return
        try:
            background = target.cget("background")
            dark = sum(target.winfo_rgb(background)) / 3 < 32768
            accent = "#f3bd73" if dark else "#9b4b09"
            target.tag_configure("search_match", background=_mix(target, accent, background, .3))
            target.tag_raise("search_match")
            target.tag_raise("sel")
        except (AttributeError, TypeError, tk.TclError):
            log.exception("help search highlight styling failed")

    def open(self, replace=False, *, immediate=False):
        if self._blocked():
            return False
        helping = bool(getattr(self.work, "helping", False))
        target = getattr(self.work, "out", None) if helping else self.editor.text
        if target is None:
            log.warning("search open rejected: missing help output target")
            return False
        self._cancel()
        old_target, old_helping = self.text, self._helping
        if self.visible and target is not old_target:
            old_target.tag_remove("search_match", "1.0", "end")
            if old_helping:
                old_target.tag_remove("sel", "1.0", "end")
            self._matches = self._index = None
            self._snapshot = self._lines = None
        self._helping = helping
        self.text = target
        self._style_help_target()
        selected = ""
        if helping:
            self._anchor = 0
        else:
            columns = getattr(self.work if self.editor is self.work.editor else self.editor, "columns", None)
            if columns:
                columns.clear()
            if self.editor.items:
                self.editor._dismiss()
            spans = self.text.tag_ranges("sel")
            selected = self.text.get(*spans) if len(spans) == 2 else ""
            self._anchor = self.editor.offset(spans[0] if selected else "insert")
        self.visible = True
        self.replacing = bool(replace) and not helping
        self._height(74 if self.replacing else 34)
        self.enable(False)
        if selected and "\n" not in selected and "\r" not in selected:
            self.query.set(selected)
        self._matches = self._index = None
        if helping:
            self._snapshot = self._lines = None
            self._cancel()
            self.text.tag_remove("search_match", "1.0", "end")
            self.text.tag_remove("sel", "1.0", "end")
            self._display()
            self._repaint()
            if self.query.get():
                self.work._call(self._start_scan, True, False, immediate)
        else:
            self._refresh(select=True)
        self.query.entry.focus_set()
        self.query.entry.selection_range(0, "end")
        self.query.entry.icursor("end")
        self._hint("search_replace_hint" if self.replacing else "search_hint")
        log.info("editor search opened target=%s replace=%s",
                 "help" if helping else "model", self.replacing)
        return True

    def close(self):
        self._cancel()
        self._matches = self._index = None
        self._snapshot = self._lines = None
        if self.visible:
            target, was_help = self.text, self._helping
            self.visible = self.replacing = False
            target.tag_remove("search_match", "1.0", "end")
            if was_help:
                target.tag_remove("sel", "1.0", "end")
            if not self._blocked():
                if getattr(self.work, "helping", False):
                    out = getattr(self.work, "out", None)
                    if out is not None and callable(getattr(out, "focus_set", None)):
                        out.focus_set()
                else:
                    self.editor.text.focus_set()
                self._status()
            self._height(0)
            self.enable(self._busy)
            self._helping = False
            self.editor = self.work.editor
            self.text = self.editor.text
            log.info("editor search closed target=%s", "help" if was_help else "model")

    def reset(self):
        """Release offsets when a different document is loaded."""
        self.close()
        self._anchor = 0

    def _cancel(self):
        self._generation += 1
        if self._pending is not None:
            self.text.after_cancel(self._pending)
            self._pending = None

    def _typed(self, *args):
        if not self.visible or self._blocked():
            return
        self._cancel()
        self._matches = self._index = None
        self.text.tag_remove("search_match", "1.0", "end")
        if self._helping:
            self.text.tag_remove("sel", "1.0", "end")
        self._display()
        self._pending = self.text.after(65, self._preview)

    def _preview(self):
        self._pending = None
        if self.visible and not self._blocked():
            self.work._call(self._start_scan, True)

    def changed(self):
        """Typing in the editor must not move the insertion cursor to the next match."""
        if self._helping:
            return
        self._snapshot = self._lines = None
        if not self.visible or self._editing:
            return
        if self._matches is not None and self._matches.text == self.editor.read():
            return  # A queued notification can follow our own refreshed edit.
        self._cancel()
        self._matches = self._index = None
        self._anchor = self.editor.offset()
        self.text.tag_remove("search_match", "1.0", "end")
        self._display()
        if not self._blocked():
            self._pending = self.text.after(140, self._recount)

    def content_changed(self):
        """Synchronize an open help search after render() rebuilds w.out.

        Closed searches, and searches targeting the model editor, do no work.
        A view switch closes the bar without touching the model selection or
        insertion mark. Help searches are re-counted and scrolled to a match.
        """
        if not self.visible:
            return False
        helping = bool(getattr(self.work, "helping", False))
        if helping != self._helping:
            previous = "help" if self._helping else "model"
            self.close()
            log.info("search closed on view change previous=%s helping=%s", previous, helping)
            return False
        if not self._helping:
            if self.editor is not self.work.editor:
                self.changed()
            return False
        target = getattr(self.work, "out", None)
        if target is not self.text:
            self.close()
            log.info("search closed on help target change")
            return False
        text = self._read_target()
        query = self.query.get()
        current = self._matches
        if (query and current is not None and current.term == query
                and current.sensitive == self.sensitive and current.text == text):
            if current:
                index = self._index
                if index is None or index >= len(current):
                    index = current.locate(self._anchor)
                self._select(index)
            else:
                self._display()
                self._repaint()
            log.debug("help search synchronized chars=%d matches=%d reused=true", len(text), len(current))
            return True
        self._cancel()
        self._matches = self._index = None
        self._snapshot = self._lines = None
        self._anchor = 0
        self.text.tag_remove("search_match", "1.0", "end")
        self.text.tag_remove("sel", "1.0", "end")
        self._display()
        if not query or self._blocked():
            log.debug("help search synchronized chars=%d query_length=%d blocked=%s",
                      len(text), len(query), self._blocked())
            return True
        self.work._call(self._start_scan, True)
        log.info("help search synchronized chars=%d query_length=%d", len(text), len(query))
        return True

    def _recount(self):
        self._pending = None
        if self.visible and not self._blocked():
            self.work._call(self._start_scan, False)

    def _start_scan(self, select, backwards=False, immediate=False):
        if not self.visible or self._blocked():
            return
        query = self.query.get()
        if not query:
            self._matches = self._index = None
            self._display()
            self._repaint()
            return
        if self._snapshot is None:
            self._snapshot = self._read_target()
        hit = Matches(self._snapshot, query, self.sensitive, lines=self._lines, defer=True)
        self._advance(self._generation, hit, hit.scan(), select, backwards, immediate)

    def _advance(self, generation, hit, chunks, select, backwards=False, immediate=False):
        """Only publish completed results for the current snapshot and query."""
        if generation != self._generation or not self.visible or self._blocked():
            return
        self._pending = None
        deadline = perf_counter() + .004
        for _ in chunks:
            if perf_counter() >= deadline:
                self._pending = self.text.after(
                    1, partial(self._advance, generation, hit, chunks, select, backwards, immediate))
                return
        if hit.indexed:
            self._lines = hit.lines
        self._matches = hit
        self._index = None
        self._display()
        if hit and select:
            # Broad prefixes should not jump across questions while the user is
            # still typing. Explicit F3/Return always acts immediately.
            if not immediate and len(hit.text) >= 100000 and len(hit.term) < 3:
                self._pending = self.text.after(180, partial(self._settled, generation, hit, backwards))
            else:
                self._select(hit.locate(self._anchor, backwards))
        self._repaint()
        log.debug("editor find target=%s chars=%d term_length=%d matches=%d",
                  "help" if self._helping else "model",
                  len(hit.text), len(hit.term), len(hit))

    def _settled(self, generation, hit, backwards=False):
        if generation == self._generation and self.visible and not self._blocked():
            self._pending = None
            self._select(hit.locate(self._anchor, backwards))

    def _repaint(self):
        # A new query only needs the visible search decoration, not the DSL
        # highlighter, heading layout or a rebuild of the editor navigation.
        if not self._matches:
            self.text.tag_remove("search_match", "1.0", "end")
        if self._helping or self.editor is not self.work.editor:
            self._paint_visible()
        else:
            self.work.code_view.refresh_search()

    def _paint_visible(self):
        hit = self._matches
        if self.text is not getattr(self.work, "out", None) or not self.visible or not hit:
            return
        text = self.text
        try:
            first = int(text.index("@0,0").partition(".")[0])
            height = max(1, int(text.winfo_height()))
            last = int(text.index(f"@0,{height}").partition(".")[0])
        except (AttributeError, TypeError, ValueError, tk.TclError):
            first, last = 1, len(hit.lines)
        self.paint(first, max(first, last))

    def _display(self):
        if self._matches is None or not self._matches.term:
            value = ""
        elif not self.count:
            value = self.work.t("search_none")
        else:
            value = f"{0 if self._index is None else self._index+1} / {self.count}"
        self.counter.configure(text=value)

    def _refresh(self, select=False, *, backwards=False):
        self._cancel()
        query = self.query.get()
        if not query:
            self._matches = self._index = None
            self.text.tag_remove("search_match", "1.0", "end")
            if self._helping:
                self.text.tag_remove("sel", "1.0", "end")
            self._display()
            return None
        text = self._read_target()
        if text != self._snapshot:
            self._snapshot, self._lines = text, None
        hit = self._matches
        if hit is None or (text,query,self.sensitive) != (hit.text,hit.term,hit.sensitive):
            self._matches = hit = Matches(text, query, self.sensitive, lines=self._lines)
            if hit.indexed:
                self._lines = hit.lines
            self._index = None
        if select and hit:
            self._select(hit.locate(self._anchor, backwards))
        self._display()
        self._repaint()
        return hit

    def paint(self, first, last):
        """Use one batched tag operation for matches in the current viewport only."""
        hit = self._matches
        if not self.visible or not hit:
            return
        self.text.tag_remove("search_match", "1.0", "end")
        a = hit.lines[min(len(hit.lines)-1, max(0, first-1))]
        b = hit.lines[last] if last < len(hit.lines) else len(hit.text)
        lo = bisect_left(hit.starts, a)
        hi = min(bisect_left(hit.starts, b), lo+1024)
        ranges = []
        for j in range(lo, hi):
            ranges.extend(hit.position(p) for p in hit.span(j))
        if ranges:
            self.text.tag_add("search_match", *ranges)

    def _select(self, index):
        hit = self._matches
        self._index = index
        first, last = map(hit.position, hit.span(index))
        if self._helping or self.editor is not self.work.editor:
            if self.editor is not self.work.editor:
                self.editor.columns.clear()
            self.text.tag_remove("sel", "1.0", "end")
            self.text.tag_add("sel", first, last)
            self.text.mark_set("insert", first)
            self.text.see(first)
            self._display()
            self._paint_visible()
            return
        if getattr(self.editor, "_folded", ()):
            self.editor.unfold_containing(int(first.partition(".")[0]))
        columns = getattr(self.work if self.editor is self.work.editor else self.editor, "columns", None)
        if columns:
            columns.clear()
        self.text.tag_remove("sel", "1.0", "end")
        self.text.tag_add("sel", first, last)
        self.text.mark_set("insert", first)
        self.text.see(first)
        self.work.code_view.schedule()
        self._display()

    def _current(self, hit):
        if self._index is None:
            return False
        sel = self.text.tag_ranges("sel")
        if len(sel) != 2:
            return False
        first, last = hit.span(self._index)
        return (self.text.compare(sel[0], "==", hit.position(first))
                and self.text.compare(sel[1], "==", hit.position(last))
                and self.text.get(*sel) == hit.text[first:last])

    def _navigate(self, backwards):
        if self._blocked():
            return False
        if not self.visible:
            if not self.open(immediate=True):
                return False
            if self._helping and self._matches is None:
                if not self.query.get():
                    return False
                if backwards:
                    self._cancel()
                    self.work._call(self._start_scan, True, True, True)
                return True
            if not backwards:
                return bool(self.count)
        # Reuse completed searches for F3. The Modified callback invalidates
        # the snapshot, and edit_modified covers the interval before delivery.
        hit = self._matches
        modified = (not self._helping and hasattr(self.text, "edit_modified")
                    and self.text.edit_modified())
        if hit is None or modified:
            hit = self._refresh()
        else:
            self._cancel()
        if not hit:
            return False
        if self._current(hit):
            index = (self._index+(-1 if backwards else 1)) % len(hit)
        else:
            index = hit.locate(self._offset(), backwards)
        self._select(index)
        return True

    def next(self):
        return self._navigate(False)

    def previous(self):
        return self._navigate(True)

    def toggle_case(self):
        if self._blocked():
            return False
        self.sensitive = not self.sensitive
        self.translate()
        if not self.visible:
            return True
        if self._helping:
            self._cancel()
            self._matches = self._index = None
            self.text.tag_remove("search_match", "1.0", "end")
            self.text.tag_remove("sel", "1.0", "end")
            self._display()
            if self.query.get():
                self.work._call(self._start_scan, True)
            return True
        self._refresh(select=True)
        return True

    def replace_current(self):
        return self._replace(False)

    def replace_all(self):
        return self._replace(True)

    def _replace(self, everything):
        if (self._blocked() or not self.visible or not self.replacing or self._helping
                or bool(getattr(self.work, "helping", False)) != self._helping):
            return False
        hit = self._refresh(select=self._matches is None)
        if not hit:
            return False
        if not everything and not self._current(hit):
            self._select(hit.locate(self.editor.offset()))
            return False
        index = None if everything else self._index
        a,b,value = hit.replace(self.replacement.get(), index)
        before = hit.text[a:b]
        if value == before:
            if not everything:
                self.next()
            return False
        self._editing = True
        try:
            self.text.tag_remove("sel", "1.0", "end")
            self.editor.change(a,b,value,focus=False)
        finally:
            self._editing = False
        self._matches = self._index = None
        self._anchor = a+len(value)
        self._refresh(select=not everything)
        count = len(hit) if everything else 1
        self.work.status("search_replaced", f"   ·   {count}")
        log.info("editor replacement complete all=%s matches=%d", everything, count)
        return True
