"""Read-only Python line metadata and a viewport-synchronised debugger gutter."""
import ast
from tkinter import TclError, font

from .debug_condition import parse_condition
from .logging_api import get_logger
from .source_navigation import fold_blocks

log = get_logger(__name__)
_FOLD_X = 22
_FOLD_HALF_WIDTH = 8


def _names(target):
    if isinstance(target, (ast.Tuple, ast.List)):
        for child in target.elts:
            yield from _names(child)
    elif isinstance(target, ast.Starred):
        yield from _names(target.value)
    else:
        # In a[i] or record.value the owner is being changed, not the index.
        while isinstance(target, (ast.Attribute, ast.Subscript)):
            target = target.value
        if isinstance(target, ast.Name):
            yield target.id


def inspect_lines(source):
    """Parse once per module. Ignore comparisons, keyword arguments and comments."""
    try:
        module = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return {}, set()
    assignments, executable = {}, set()
    for node in ast.walk(module):
        if isinstance(node, ast.stmt) and not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                                                 ast.ClassDef, ast.Global, ast.Nonlocal)):
            executable.add(node.lineno)
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            targets = (node.target,)
        else:
            continue
        row = assignments.setdefault(node.lineno, [])
        for target in targets:
            for name in _names(target):
                if name not in row:
                    row.append(name)
    return assignments, executable


class SourceLines:
    """Only Tk callbacks draw numbers and set breakpoints. The worker remains paused."""

    def __init__(self, panel, canvas):
        self.panel = panel
        self.canvas = canvas
        self.source = t = panel.source
        self.job = None
        self.index = 0
        self.assignments = {}
        self.executable = set()
        self.blocks = ()
        self.line = None
        self.cursor = None
        self._fold_state = {}
        self._source_codes = {}
        self._folded = set()
        self.points = getattr(panel.channel, "breakpoints", set())
        self.conditions = getattr(panel.channel, "conditions", {})
        self.field = panel.ui.get("断点条件")
        self.editing = False
        self.invalid = False
        self.scroll = t.cget("yscrollcommand")
        if canvas is None:
            return
        canvas.configure(background=t.cget("background"), borderwidth=0, highlightthickness=0,
                         cursor="hand2", takefocus=False)
        self.face = font.Font(root=t, font=t.cget("font"))
        self.dot = "#e04c44" if sum(t.winfo_rgb(t.cget("background"))) > 3*32768 else "#ff8474"
        t.configure(yscrollcommand=self._scrolled)

    def bind(self):
        if self.canvas is None:
            return
        listen = self.panel._listen
        listen(self.canvas, "<Configure>", self.schedule)
        listen(self.canvas, "<Button-1>", self._click)
        if self.field is not None:
            listen(self.canvas, "<Button-3>", self._right_click)
            listen(self.field.entry, "<FocusIn>", self._focus)
            listen(self.field.entry, "<Return>", self._enter)
            listen(self.field.entry, "<Escape>", self.cancel)
            self.panel.ui["保存条件"].configure(command=self.save)
            self.panel.ui["取消条件"].configure(command=self.cancel)
        listen(self.source, "<Button-1>", self._target)
        listen(self.source, "<Configure>", self.schedule)
        for widget in (self.source, self.panel.root):
            if widget is not self.source:
                listen(widget, "<F9>", self._key)
            listen(widget, "<Control-bracketleft>", self._fold_key)
            listen(widget, "<Control-bracketright>", self._unfold_key)
            listen(widget, "<Control-Shift-bracketleft>", self._fold_key)
            listen(widget, "<Control-Shift-bracketright>", self._unfold_key)
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            listen(self.canvas, event, self._wheel)
        self.panel.ui["清除断点"].configure(command=self.clear)

    def _scrolled(self, first, last):
        if self.scroll:
            self.source.tk.call(*self.source.tk.splitlist(self.scroll), first, last)
        self.schedule()

    def _wheel(self, event):
        delta = {4:120, 5:-120}.get(event.num, event.delta)
        if delta:
            self.source.yview_scroll((-1 if delta > 0 else 1)*max(1,abs(delta)//120)*3, "units")
        return "break"

    def schedule(self, event=None):
        if self.canvas is not None and self.job is None and self.panel.state != "closed":
            self.job = self.canvas.after_idle(self.paint)

    def at(self, frame, code_changed):
        previous_index = self.index
        self.index = frame.get("source_index", 0)
        self.line = frame.get("source_line") or frame["line"]
        self.cursor = self.line
        self.editing = self.invalid = False
        code = frame.get("code", "")
        previous_code = self._source_codes.get(self.index)
        source_changed = previous_index != self.index or code_changed or previous_code != code
        if source_changed:
            self.assignments, self.executable = inspect_lines(code)
            if previous_code is not None and previous_code != code:
                self._fold_state.pop(self.index, None)
            self._source_codes[self.index] = code
            self.blocks = fold_blocks(code)
            self._folded = self._fold_state.setdefault(self.index, set())
            self._clear_fold_tags()
            self._apply_folds()
        if "breakable" in frame:
            self.executable = set(frame["breakable"])
        self.reveal(self.line)
        self.schedule()

    def _row(self, widget, y):
        t = self.source
        y += widget.winfo_rooty() - t.winfo_rooty()
        row = int(t.index(f"@0,{y}").partition(".")[0])
        box = t.dlineinfo(f"{row}.0")
        return row if box and box[1] <= y < box[1]+box[3] else None

    def _target(self, event):
        if getattr(event, "state", 0) & 0x4:
            position = self.source.index(f"@{event.x},{event.y}")
            row = int(position.partition(".")[0])
            if row:
                self.cursor = row
            self.source.mark_set("insert", position)
            self.source.focus_set()
            self.panel.go_definition(position)
            return "break"
        row = self._row(self.source, event.y)
        if row:
            self.cursor = row
            self.source.mark_set("insert", self.source.index(f"@{event.x},{event.y}"))
            self.source.focus_set()
            self.editing = self.invalid = False
            self.controls()
            self.schedule()

    def _right_click(self, event):
        row = self._row(self.canvas, event.y)
        if self.panel.state == "paused" and row:
            if row not in self.executable:
                self.panel.ui["断点提示"].configure(text=self.panel.label("no_code"))
                return "break"
            self.cursor = row
            self.editing, self.invalid = True, False
            self.field.set(self.conditions.get((self.index, row), ""))
            self.controls()
            self.field.entry.focus_set()
            self.field.entry.selection_range(0, "end")
            self.field.entry.icursor("end")
            self.schedule()
        return "break"

    def _focus(self, event):
        if self.panel.state == "paused" and not self.editing:
            self.editing = True
            self.controls()

    def _enter(self, event):
        self.save()
        return "break"

    def cancel(self, event=None):
        self.editing = self.invalid = False
        self.cursor = self.line
        self.controls()
        self.source.focus_set()
        self.schedule()
        return "break"

    def save(self):
        if self.panel.state != "paused" or self.cursor not in self.executable:
            return False
        pair = self.index, self.cursor
        condition = self.field.get().strip()
        if condition:
            try:
                parse_condition(condition)
            except ValueError:
                self.invalid = self.editing = True
                self.controls()
                self.field.entry.focus_set()
                log.debug("invalid breakpoint condition line=%d", self.cursor)
                return False
            self.conditions[pair] = condition
        else:
            self.conditions.pop(pair, None)
        self.points.add(pair)
        self.editing = self.invalid = False
        self._update()
        self.source.focus_set()
        return True

    def before_resume(self):
        if not self.editing:
            return True
        if self.field.get().strip() != self.conditions.get((self.index, self.cursor), ""):
            return self.save()
        self.editing = False
        return True

    def _click(self, event):
        row = self._row(self.canvas, event.y)
        if row:
            block = self.fold_at_header(row)
            if block is not None and abs(event.x - _FOLD_X) <= _FOLD_HALF_WIDTH:
                self.toggle_block(block)
                return "break"
            self.cursor = row
            self.toggle(row)
        return "break"

    def _key(self, event=None):
        if self.cursor is not None:
            self.toggle(self.cursor)
        return "break"

    def _current_line(self):
        try:
            return int(self.source.index("insert").partition(".")[0])
        except (TclError, ValueError):
            return self.cursor

    def fold_at_header(self, line):
        matches = [block for block in self.blocks if block.header_line == line]
        if not matches:
            return None
        return min(matches, key=lambda block: block.end_line - block.start_line)

    def block_at(self, line):
        matches = [block for block in self.blocks
                   if block.header_line <= line <= block.end_line]
        if not matches:
            return None
        return min(matches, key=lambda block: (
            block.end_line - block.start_line, -block.header_line))

    def _fold_tag(self, block):
        return f"debug_fold_{self.index}_{block.start_line}_{block.end_line}"

    def _clear_fold_tags(self):
        try:
            for tag in tuple(self.source.tag_names()):
                if tag.startswith("debug_fold_"):
                    self.source.tag_configure(tag, elide=False)
                    self.source.tag_remove(tag, "1.0", "end")
                    self.source.tag_delete(tag)
        except TclError:
            log.debug("debugger fold tags already cleared")

    def _apply_folds(self):
        if self.canvas is None:
            return
        try:
            last = max(1, int(self.source.index("end-1c").partition(".")[0]))
            for block in self.blocks:
                if block.key not in self._folded:
                    continue
                tag = self._fold_tag(block)
                self.source.tag_configure(tag, elide=True)
                stop = f"{block.end_line + 1}.0" if block.end_line < last else "end"
                self.source.tag_add(tag, f"{block.start_line}.0", stop)
        except TclError:
            log.exception("debugger fold apply failed source=%d", self.index)

    def reveal(self, line):
        if not line or not self._folded:
            return False
        hidden = {block.key for block in self.blocks if block.contains(line)}
        changed = self._folded & hidden
        if not changed:
            return False
        self._folded.difference_update(changed)
        self._clear_fold_tags()
        self._apply_folds()
        self.schedule()
        return True

    def toggle_block(self, block):
        if self.panel.state != "paused" or block is None:
            return False
        if block.key in self._folded:
            self._folded.remove(block.key)
            folded = False
        else:
            self._folded.add(block.key)
            folded = True
            try:
                cursor_line = int(self.source.index("insert").partition(".")[0])
                if block.contains(cursor_line):
                    self.source.mark_set("insert", f"{block.header_line}.end")
                    self.cursor = block.header_line
            except (TclError, ValueError):
                pass
        self._clear_fold_tags()
        self._apply_folds()
        self.controls()
        self.schedule()
        log.debug("python fold change line=%d folded=%s", block.header_line, folded)
        return folded

    def toggle_fold(self, line=None):
        line = self._current_line() if line is None else line
        return self.toggle_block(self.block_at(line))

    def unfold_fold(self, line=None, *, all_if_missing=False):
        if self.panel.state != "paused":
            return False
        line = self._current_line() if line is None else line
        block = self.block_at(line)
        if block is not None and block.key in self._folded:
            return not self.toggle_block(block)
        if all_if_missing and self._folded:
            self._folded.clear()
            self._clear_fold_tags()
            self._apply_folds()
            self.controls()
            self.schedule()
            return True
        return False

    def _fold_key(self, event=None):
        self.toggle_fold()
        return "break"

    def _unfold_key(self, event=None):
        self.unfold_fold(all_if_missing=True)
        return "break"

    def toggle(self, line):
        if self.panel.state != "paused":
            return
        pair = (self.index, line)
        if pair in self.points:
            self.points.remove(pair)
            self.conditions.pop(pair, None)
        elif line not in self.executable:
            self.panel.ui["断点提示"].configure(text=self.panel.label("no_code"))
            return
        else:
            self.points.add(pair)
        self._update()

    def clear(self):
        if self.panel.state == "paused":
            self.points.clear()
            self.conditions.clear()
            self._update()

    def _update(self):
        self.editing = self.invalid = False
        self.panel.channel.save_breakpoints()
        log.debug("python breakpoint change count=%d", len(self.points))
        self.controls()
        self.schedule()

    def controls(self):
        if self.canvas is not None:
            ui, label = self.panel.ui, self.panel.label
            paused = self.panel.state == "paused"
            hint = label("right_hint") + f"   ·   {len(self.points)}"
            if self.field is not None:
                active = paused and self.cursor in self.executable
                ui["条件行号"].configure(text=label("line", line=self.cursor) if active else label("condition"))
                self.field.entry.configure(state="normal" if active else "disabled")
                ui["保存条件"].configure(text=label("save"), state="normal" if active else "disabled")
                ui["取消条件"].configure(text=label("cancel"), state="normal" if active and self.editing else "disabled")
                if self.editing and active:
                    hint = label("invalid" if self.invalid else "blank") + "   ·   500   /   i == 500"
                else:
                    self.field.set(self.conditions.get((self.index, self.cursor), "") if active else "")
            ui["断点提示"].configure(text=hint)
            ui["清除断点"].configure(text=label("clear_breaks"),
                state="normal" if self.points and paused else "disabled")

    def paint(self):
        self.job = None
        c, t = self.canvas, self.source
        if self.panel.state == "closed" or not c.winfo_ismapped():
            return
        c.delete("all")
        start = int(t.index("@0,0").partition(".")[0])
        end = int(t.index(f"@0,{t.winfo_height()}").partition(".")[0])
        shift = t.winfo_rooty()-c.winfo_rooty()
        width = c.winfo_width()
        for line in range(start, end+1):
            box = t.dlineinfo(f"{line}.0")
            if not box:
                continue
            top, height = box[1]+shift, box[3]
            y = top + height/2
            r = max(3,round(height * .20))
            color = t.cget("foreground")
            if self.panel.state == "paused" and line == self.line:
                c.create_rectangle(0,top,width,top+height,fill=self.panel.highlight_bg,outline="")
                color = self.panel.highlight_fg
            if self.editing and line == self.cursor:
                c.create_rectangle(1, top, width-1, top+height-1, outline=self.dot)
            if (self.index, line) in self.conditions:
                r += 1
                x = 3+r
                c.create_polygon(x-r,y,x,y-r,x+r,y,x,y+r,fill=self.dot,outline="",
                                 tags=("breakpoint", "conditional"))
            elif (self.index,line) in self.points:
                c.create_oval(3,y-r,3+2*r,y+r,fill=self.dot, outline="",tags=("breakpoint",))
            block = self.fold_at_header(line)
            if block is not None:
                folded = block.key in self._folded
                if folded:
                    points = (_FOLD_X-2, y-4, _FOLD_X+3, y, _FOLD_X-2, y+4)
                    tags = ("fold_marker", "folded")
                else:
                    points = (_FOLD_X-4, y-2, _FOLD_X+4, y-2, _FOLD_X, y+3)
                    tags = ("fold_marker", "expanded")
                c.create_polygon(*points, fill=color, outline="", tags=tags)
            c.create_text(width-4,y,text=str(line),anchor="e",fill=color,font=self.face,tags=("line_number",))

    def close(self):
        if self.canvas is None:
            return
        try:
            if self.job is not None:
                self.canvas.after_cancel(self.job)
                self.job = None
            self.source.configure(yscrollcommand=self.scroll)
        except TclError:
            log.debug("debugger source window already closed")
