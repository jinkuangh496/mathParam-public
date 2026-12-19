"""Script outline using the same top-level block splitter as the model service."""
from bisect import bisect_right
from dataclasses import dataclass
from time import perf_counter

from .language._lex import MAX_BLOCKS, MAX_CHARS, _lines, _tokens
from .logging_api import get_logger
from .model import Diagnostic
from .prediction_editor import masked_source, safe_book_blocks

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Heading:
    index: int
    first: int
    line: int
    title: str
    task: str


def outline(source):
    return _headings(safe_book_blocks(source))


def _headings(blocks):
    records = []
    heads = {"minimize", "maximize", "fit", "solve", "show", "timeline", "require", "input", "note"}
    for pos, (first, part) in enumerate(blocks, 1):
        title, task, line = "", "model", first
        scan = masked_source(part) if "```" in part else part
        for row, _, content in _lines(scan):
            if row > 1600:  # Heading and position are authoritative even for a table-first model.
                break
            stream = _tokens(content, row, True)
            try:
                token = next(stream, None)
                if token is None:
                    continue
                if token.keyword == "model":
                    line = row + first - 1
                    value = next(stream, None)
                    if value is not None and value.kind == "string":
                        title = value.text
                elif token.keyword in heads or token.text in ("时轴","待补","说明"):
                    task = {"show":"calculate", "timeline":"simulation", "时轴":"simulation",
                            "require":"feasible", "input":"needs_input", "待补":"needs_input",
                            "note":"reference_note", "说明":"reference_note"}.get(token.keyword, token.keyword)
                    break
            except Diagnostic:
                # Syntax errors inside one block do not prevent jumping to the others.
                continue
        records.append(Heading(pos, first, line, title, task))
    return tuple(records)


def _index(source, previous="", items=(), offsets=(), position=0):
    """Reuse unchanged headings only after checking the exact text on both sides.

    The neighboring title probes must survive the same top-level splitter. Any
    changed boundary, broken delimiter or uncertain position falls back to the
    complete document. Only the editor uses this cache, never SDK preparation.
    """
    if (len(items) > 16 and 0 <= position < len(items) and len(offsets) == len(items)+1
            and len(source) <= MAX_CHARS and "\r" not in source and "\r" not in previous):
        start, stop = offsets[position:position+2]
        growth = len(source)-len(previous)
        last = stop+growth
        after = position+1 < len(items)
        if (start < last and source.startswith(previous[:start]) and source.endswith(previous[stop:])
                and (not after or source[last-1]=="\n")):
            fragment = source[start:last]
            mark = 'question "boundary"\n'
            left, right = (mark if position else ""), (mark if after else "")
            try:
                spans = safe_book_blocks(left+fragment+right)
            except Diagnostic:
                spans = ()
            i = int(bool(left))
            if len(spans) == 1+i+int(after) and spans[i][1] == fragment:
                first = items[position].first
                head, = _headings(((first,fragment),))
                shift = fragment.count("\n") - previous.count("\n",start,stop)
                current = Heading(position+1,first,head.line,head.title,head.task)
                following = items[position+1:]
                if shift:
                    following = tuple(Heading(h.index,h.first+shift,h.line+shift,h.title,h.task)
                                      for h in following)
                ends = offsets[:position+1]+tuple(x+growth for x in offsets[position+1:])
                return items[:position]+(current,)+following, ends
    parsed = safe_book_blocks(source)
    ends = [0]
    for _, fragment in parsed:
        ends.append(ends[-1]+len(fragment))
    return _headings(parsed), tuple(ends)


class Navigator:
    def __init__(self, work):
        self.work = work
        self.text = work.editor.text
        self.ui = work.ui
        self.menu = self.ui["代码块选择"]
        self.items, self.lines = (), ()
        self.offsets = ()
        self.pending = None
        self.last = -1
        self.valid = True
        self.source = ""
        self.labels = ()

    def bind(self):
        w = self.work
        self.menu.configure(command=lambda: w._call(self.jump, self.menu.current()))
        for name, delta in (("上块按钮", -1), ("下块按钮", 1)):
            self.ui[name].configure(command=lambda step=delta: w._call(self.move, step))
        for event in ("<KeyRelease>", "<ButtonRelease-1>", "<<Selection>>", "<FocusIn>"):
            self.text.bind(event, self.follow, add="+")
        self.text.bind("<Control-Prior>", lambda e: self._step(-1), add="+")
        self.text.bind("<Control-Next>", lambda e: self._step(1), add="+")
        w.form.root.bind("<Control-g>", self.search, add="+")
        self.text.tag_configure("block_heading", foreground=w.colors.primary)
        self.text.tag_lower("block_heading", "sel")

    def _step(self, step):
        self.work._call(self.move, step)
        return "break"

    def search(self, event=None):
        self.flush()
        if not self.work.busy and self.valid and self.items:
            self.menu.open_dropdown()
        return "break"

    def changed(self):
        self.close()
        self.pending = self.text.after(300 if len(self.source) > 100000 else 125, self.rebuild)

    def close(self):
        if self.pending is not None:
            self.text.after_cancel(self.pending)
            self.pending = None

    def flush(self):
        if self.pending is not None:
            self.rebuild()

    def rebuild(self, *, opened=False):
        self.close()
        start = perf_counter()
        self.valid = True
        previous = self.source
        self.source = self.work.editor.read() if self.work.mode == "script" else ""
        try:
            if self.work.mode == "script":
                self.items, self.offsets = _index(self.source,previous,self.items,self.offsets,self.position())
            else:
                self.items, self.offsets = (), ()
        except Diagnostic as issue:
            self.valid = False
            self.items, self.offsets = (), ()
            log.debug("outline suspended code=%s", issue.code)
        self.lines = tuple(h.first for h in self.items)
        if self.work.mode == "script" and hasattr(self.work,"files") and hasattr(self.work,"file_label"):
            self.work.file_label(changed=(self.source,"script") != self.work.files._baseline)
        if opened or len(self.items) > MAX_BLOCKS:
            current = int(len(self.items)>1)
            if self.ui["范围选择"].current() != current:
                self.work.choose("范围选择", current)
        self.refresh_choices()
        if hasattr(self.work, "code_view"):
            self.work.code_view.headings()
        else:
            self.work.editor.highlight()
        log.info("outline indexed blocks=%d valid=%s elapsed=%.4f", len(self.items), self.valid,
                 perf_counter()-start)

    def translate(self):
        w = self.work
        face = w.family
        for name, value in (("上块按钮", "‹"), ("下块按钮", "›")):
            self.ui[name].configure(text=value, font=(face, 15))
        self.ui["代码块标签"].configure(text=w.t("blocks"), font=(face, 10, "bold"))
        self.ui["代码块计数"].configure(font=(face, 9))
        self.menu.configure(font=(face, 10), placeholder=w.t("find_block"))
        self.labels = ()
        self.refresh_choices()

    def refresh_choices(self):
        w = self.work
        labels = [f'{h.index}   ·   {h.title or w.t(h.task)}     ·   L{h.line}' for h in self.items]
        if self.labels != tuple(labels):
            self.menu.set_items(labels or ["—"], silent=True)
            self.labels = tuple(labels)
        self.last = -1
        self.follow()
        self.enable()

    def position(self):
        return max(0, bisect_right(self.lines, int(self.text.index("insert").split(".")[0])) - 1)

    def follow(self, event=None):
        if self.pending is not None:
            return
        pos = self.position() if self.items else -1
        if pos != self.last and pos >= 0:
            old = self.last
            self.last = pos
            if self.menu.current() != pos:
                self.menu.set_selected_indices([pos], silent=True)
            self.enable()
            if old >= 0 and not self.work.busy and self.work.requested and "block" in self.work.requested:
                # A replace can move the caret before <<Modified>> schedules reindexing.
                # Never invalidate the current result using the old block boundaries.
                if self.work.requested["block"] != pos+1 and self.source == self.work.editor.read():
                    self.work.invalidate()
            if old >= 0 and event is not None:
                self.work.editor.highlight()

    def enable(self):
        ready = self.work.mode == "script" and self.valid and not self.work.busy
        total = len(self.items)
        self.ui["代码块计数"].configure(text=f"{self.last+1} / {total}" if total else "—")
        for name, active in (("上块按钮", self.last > 0), ("下块按钮", self.last+1 < total),
                             ("代码块选择", total > 0)):
            self._state(name, ready and active)
        self._state("范围选择", ready and total <= MAX_BLOCKS)
        choices = (self.last > 0, self.last+1 < total, bool(total))
        if getattr(self,"_actions",None) != choices and hasattr(self.work,"commands"):
            self._actions = choices
            self.work.commands.sync()

    def _state(self, name, enabled):
        control = self.ui[name]
        requested = "normal" if enabled else "disabled"
        if str(control.cget("state")) == requested:
            return
        # Disabling an open chooser legitimately closes it. Reconfiguring an
        # already disabled chooser on every keystroke would steal keyboard focus.
        editing = self.text.focus_get() is self.text
        control.configure(state=requested)
        if editing and not self.work.busy and self.text.focus_get() in (control, self.work.form.root):
            self.text.focus_set()

    def move(self, delta):
        self.flush()
        self.jump(self.position()+delta)

    def jump(self, pos):
        self.flush()
        if self.work.busy or not self.valid or not 0 <= pos < len(self.items):
            return
        node = self.items[pos]
        columns = getattr(self.work, "columns", None)
        if columns:
            columns.clear()
        unfold = getattr(self.work.editor, "unfold_containing", None)
        if unfold is not None:
            unfold(node.line)
        where = f"{node.line}.0"
        self.text.tag_remove("sel", "1.0", "end")
        self.text.mark_set("insert", where)
        self.text.yview(where)
        self.text.xview_moveto(0)
        self.text.see(where)
        self.text.focus_set()
        self.work.choose("范围选择", 1)
        if self.work.requested and self.work.requested.get("block") != node.index:
            self.work.invalidate()
        self.follow()
        self.work.editor.highlight()
        self.text.tag_add("block_heading", where, f"{node.line}.end+1c")
        log.info("outline jumped index=%d line=%d", node.index, node.line)
