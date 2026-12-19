"""Tk front end for the paused prediction worker. All channel reads are non-blocking."""
from functools import partial
import io
from itertools import islice
import keyword
from time import perf_counter
from tkinter import TclError, font
import tokenize

from .debug_labels import label
from .debug_source import SourceLines
from .hover import HoverHelp
from .i18n import choose_font, tr
from .logging_api import get_logger
from .source_navigation import resolve_definition

log = get_logger(__name__)
_PAGE_SIZE = 100
_ACTIONS = {
    "进入下一行": ("step", "F11"),
    "单步跳过": ("next", "F10"),
    "继续运行": ("continue", "F5"),
    "停止调试": ("stop", "Shift-F5"),
    "上一页": ("previous", ""),
    "下一页": ("more", ""),
}
_VARIABLES = (("name", 160, 84), ("type", 112, 60), ("shape", 76, 48),
              ("value", 184, 88), ("scope", 70, 44))
_ELEMENTS = (("index", 104, 58), ("value", 260, 90))
_COLORS = {
    "keyword": ("#144aa1", "#98beff"), "string": ("#964c00", "#ffbc85"),
    "comment": ("#197044", "#92cf9f"), "number": ("#734398", "#d8a4f3"),
}


def _clear(tree):
    rows = tree.get_children()
    if rows:
        tree.delete(*rows)


def _syntax(text, code):
    """Colour one module in bounded chunks so large files don't block stepping."""
    tokens = tokenize.generate_tokens(io.StringIO(code).readline)
    kinds = {tokenize.COMMENT: "comment", tokenize.STRING: "string", tokenize.NUMBER: "number"}
    try:
        while batch := list(islice(tokens, 512)):
            groups = {key: [] for key in _COLORS}
            for token in batch:
                tag = kinds.get(token.type)
                if token.type == tokenize.NAME and keyword.iskeyword(token.string):
                    tag = "keyword"
                if tag:
                    groups[tag].extend(f"{line}.{col}" for line, col in (token.start, token.end))
            for tag, spans in groups.items():
                if spans:
                    text.tag_add(tag, *spans)
            if len(batch) == 512:
                yield
    except (tokenize.TokenError, IndentationError):
        log.debug("debug syntax colouring incomplete")


class DebugPanel:
    """Bind the designer's controls to a single live debug channel."""

    def __init__(self, form):
        self.form, self.root, self.ui = form, form.root, form.ui
        data = getattr(form, "输入数据", None) or getattr(form, "_输入数据", None) or {}
        self.channel = data.get("channel")
        self.status, self.caption = self.ui["调试状态"], self.ui["元素页"]
        self.variables, self.elements = self.ui["变量表"], self.ui["元素表"]
        widget = self.ui["调试源码"]
        self.source = getattr(widget, "text", widget)
        self.hints = HoverHelp(form)
        self._fonts = font.families(root=self.root)
        self._after = self._paint_after = None
        self._bindings = []
        self._buttons = {}
        self._loaded = self._cancelled = False
        self.state = "waiting" if self.channel is not None else "offline"
        self._code = None
        self._frame = {}
        self._display_frame = None
        self._display_column = 0
        self._display_span = None
        self._display_execution = True
        self._history = []
        self._rows = {}
        self._selected = None
        self._pending = self._page = None
        self._stops = self._pages = 0
        self._started = perf_counter()
        self._setup_tree(self.variables, _VARIABLES, self.ui.get("变量滚动"))
        self._setup_tree(self.elements, _ELEMENTS, self.ui.get("元素滚动"))
        self._setup_source()
        self.lines = SourceLines(self, self.ui.get("调试行号"))
        self.variables.tag_configure("assignment", background=self.highlight_bg, foreground=self.highlight_fg)
        self.set_language(data.get("language", "zh_CN"))
        log.info("debug panel initialized connected=%s", self.channel is not None)

    @staticmethod
    def _setup_tree(tree, columns, scrollbar):
        _clear(tree)
        tree.configure(columns=tuple(c[0] for c in columns), displaycolumns="#all",
                       show="headings", selectmode="browse")
        for name, width, minimum in columns:
            tree.column(name, width=width, minwidth=minimum, stretch=True, anchor="w")
        if scrollbar is not None:
            scrollbar.configure(orient="vertical", command=tree.yview)
            tree.configure(yscrollcommand=scrollbar.set)

    def _setup_source(self):
        text = self.source
        face = next((f for f in ("Cascadia Mono", "Consolas", "DejaVu Sans Mono")
                     if f in self._fonts), "TkFixedFont")
        # The designer creates the horizontal bar at construction time. Keep long
        # lines readable in forms without one, without changing logical line numbers.
        wrap = "none" if getattr(self.ui["调试源码"], "hbar", None) is not None else "char"
        text.configure(wrap=wrap, font=(face, 11), padx=8, pady=6, spacing3=2,
                       undo=False, state="normal")
        text.delete("1.0", "end")
        text.configure(state="disabled")
        dark = sum(text.winfo_rgb(text.cget("background"))) < 3 * 32768
        for tag, colors in _COLORS.items():
            text.tag_configure(tag, foreground=colors[dark])
        self.highlight_bg = "#704b05" if dark else "#ffe09a"
        self.highlight_fg = "#ffffff" if dark else "#16293a"
        text.tag_configure("debug_line", background=self.highlight_bg, foreground=self.highlight_fg)
        text.tag_configure("nav_target", underline=True,
                           background="#354d6b" if dark else "#dbeafe")
        text.tag_raise("sel")

    def label(self, key, **values):
        return label(self.lang, key, **values)

    def set_language(self, language):
        """Refresh captions without re-requesting the frame or evaluating any code."""
        self.lang = language
        family = choose_font(language, self._fonts)
        self.root.title("mathParam    ·    " + self.label("title"))
        for name, key in (("变量卡标题标签", "variable"), ("元素卡标题标签", "details")):
            self.ui[name].configure(text=tr(language, key), font=(family, 10, "bold"))
        for widget in (self.status, self.caption):
            widget.configure(font=(family, 10), anchor="w")
        tips = {}
        for name, (action, shortcut) in _ACTIONS.items():
            caption = self.label(action)
            button = self.ui[name]
            options = {"text": caption}
            if hasattr(button, "set_text") or "font" in button.keys():
                options["font"] = (family, 9 if len(caption) > 10 else 10)
            button.configure(**options)
            if shortcut:
                tips[name] = f"{caption}    {shortcut.replace('-', '+')}"
        tips["变量表"] = self.label("pick")
        source_widget = self.ui.get("调试源码")
        try:
            hash(source_widget)
        except TypeError:
            pass
        else:
            tips["调试源码"] = self.label("source_tips")
        if "断点条件" in self.ui:
            tips["断点条件"] = (self.label("condition") + "   ·   500   /   i == 500   /   hit % 100 == 0\n"
                              + self.label("blank"))
        self.hints.set(tips, family)
        for tree, columns in ((self.variables, _VARIABLES), (self.elements, _ELEMENTS)):
            for key, _, _ in columns:
                tree.heading(key, text=self.label(key), anchor="w")
        for iid, item in self._rows.items():
            self.variables.set(iid, "scope", self._scope(item))
            if item.get("pending"):
                item["value"] = self.label("unassigned")
                self.variables.set(iid, "value", item["value"])
        self._refresh()

    def bind(self):
        if self._bindings or self.state == "closed":
            return
        for name, (action, shortcut) in _ACTIONS.items():
            self.ui[name].configure(command=partial(self._command, action))
            if shortcut:
                self._listen(self.root, f"<{shortcut}>", partial(self._shortcut, action))
        self._listen(self.variables, "<<TreeviewSelect>>", self._select)
        self.lines.bind()
        self._listen(self.root, "<F12>", self._definition_shortcut)
        self._listen(self.root, "<Alt-Left>", self._back_shortcut)
        self._listen(self.source, "<F12>", self._definition_shortcut)
        self._listen(self.source, "<Alt-Left>", self._back_shortcut)
        for tree, prefix in ((self.variables, "变量"), (self.elements, "元素")):
            bar = self.ui.get(prefix + "横滚")
            if bar is not None:
                bar.configure(orient="horizontal", command=tree.xview)
                tree.configure(xscrollcommand=bar.set)
            for widget in (tree, self.ui.get(prefix+"滚动"), bar):
                if widget is not None:
                    for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                        self._listen(widget, event, partial(self._wheel, tree, widget is bar))
        log.debug("debug controls bound")

    def _wheel(self, tree, horizontal, event):
        delta = {4:120,5:-120}.get(event.num, event.delta)
        if delta:
            scroll = tree.xview_scroll if horizontal or event.state & 1 else tree.yview_scroll
            scroll((-1 if delta > 0 else 1) * 3 * max(1, abs(delta)//120), "units")
        return "break"

    def _size_values(self, tree, records):
        # Preserve long values in the view. Both grids have their own x scrollbar.
        longest = max((str(r["value"]) for r in records), key=len, default="")
        width = max(160, min(2800, font.nametofont("TkDefaultFont", root=tree).measure(longest)+20))
        tree.column("value", minwidth=width, width=width)

    def _listen(self, widget, event, callback):
        self._bindings.append((widget, event, widget.bind(event, callback, add="+")))

    def _shortcut(self, action, event):
        self._command(action)
        return "break"

    def loaded(self):
        if self._loaded or self.state != "waiting":
            return
        self._loaded = True
        self.bind()
        log.info("debug polling started")
        self._poll()

    def _poll(self):
        self._after = None
        if self.state in ("closed", "finished", "error", "offline"):
            return
        try:
            frame = None if self.channel.finished else self.channel.poll()
            if self.channel.finished:
                self.state = "finished"
                self._pending = None
                self.source.tag_remove("debug_line", "1.0", "end")
                self._refresh()
                log.info("debug finished stops=%d pages=%d elapsed=%.3fs",
                         self._stops, self._pages, perf_counter() - self._started)
                return
            if frame is not None and self.state != "stopping":
                if "page" in frame:
                    self._receive_page(frame["page"])
                else:
                    self._pause(frame)
            self._after = self.root.after(45, self._poll)
        except Exception:
            self._failed()

    def _paint(self, chunks):
        self._paint_after = None
        if self.state == "closed":
            return
        try:
            next(chunks)
        except StopIteration:
            return
        self._paint_after = self.root.after(1, self._paint, chunks)

    def _show_source(self, frame, *, execution=True, reset_history=False):
        text = self.source
        code = frame["code"]
        code_changed = self._code != code
        if code_changed:
            self._code = code
            normalized = code.replace("\r\n", "\n").replace("\r", "\n")
            text.configure(state="normal")
            try:
                text.delete("1.0", "end")
                text.insert("1.0", normalized)
            finally:
                text.configure(state="disabled")
            if self._paint_after is not None:
                self.root.after_cancel(self._paint_after)
            self._paint(_syntax(text, normalized))
        self.lines.at(frame, code_changed)
        line = frame.get("source_line") or frame["line"]
        pos = f"{line}.0"
        text.tag_remove("debug_line", "1.0", "end")
        text.tag_remove("nav_target", "1.0", "end")
        if execution:
            text.tag_add("debug_line", pos, f"{line + 1}.0")
        text.mark_set("insert", pos)
        text.see(pos)
        if reset_history:
            self._history.clear()
        self._display_frame = frame
        self._display_column = 0
        self._display_span = None
        self._display_execution = execution

    def _scope(self, item):
        key = item.get("scope", "")
        return self.label(key) if key in ("local", "module", "table") else key

    def _pause(self, frame):
        self._stops += 1
        same_context = all(self._frame.get(key) == frame.get(key)
                           for key in ("source_index", "filename", "function", "table_id"))
        previous = self._rows.get(self._selected) if same_context else None
        scroll = self.variables.yview()[0] if same_context else 0.
        offset = self._page["offset"] if self._page else 0
        self.state, self._frame = "paused", frame
        self._show_source(frame, execution=True, reset_history=True)
        self._rows.clear()
        self._selected = self._pending = self._page = None
        _clear(self.variables)
        _clear(self.elements)
        targets = self.lines.assignments.get(self.lines.line, ())
        variables = list(frame["variables"])
        # A line event fires before assignment. Show new targets without
        # executing a right-hand side or fabricating a value or a type.
        present = {item["name"] for item in variables}
        missing = [dict(name=name, scope="local", type="—", shape="", pending=True,
                        value=self.label("unassigned")) for name in targets if name not in present]
        boundary = next((i for i,v in enumerate(variables) if v["scope"] not in ("local","table")), len(variables))
        variables[boundary:boundary] = missing
        focus = []
        for item in variables:
            kind = item["type"]
            if item.get("dtype"):
                kind += " · " + item["dtype"]
            tags = ("assignment",) if item["name"] in targets else ()
            iid = self.variables.insert("", "end", tags=tags, values=(
                item["name"], kind, item.get("shape", ""), item["value"], self._scope(item)))
            self._rows[iid] = item
            if tags:
                focus.append(iid)
            if previous and (item["scope"], item["name"]) == (previous["scope"], previous["name"]):
                self._selected = iid
        log.debug("debug paused stop=%d variables=%d", self._stops, len(self._rows))
        self._size_values(self.variables, variables)
        if self._selected:
            self.variables.selection_set(self._selected)
        if focus:
            tree = self.variables
            tree.xview_moveto(0)
            size = len(self._rows)
            first, last = tree.yview()
            visible = max(1, round((last-first)*size))
            center = tree.index(focus[0])
            tree.yview_moveto(max(0, center-visible//2) / size)
        else:
            self.variables.yview_moveto(scroll)
        self._display_selected(offset)

    def _select(self, event=None):
        if self.state != "paused":
            return
        try:
            iid = next(iter(self.variables.selection()), None)
            if iid != self._selected:
                self._selected = iid
                self._display_selected()
        except Exception:
            self._failed()

    def _display_selected(self, offset=0):
        _clear(self.elements)
        self._page = None
        item = self._rows.get(self._selected)
        if item and "id" not in item:
            self.elements.insert("", "end", values=("—", item["value"]))
            self._size_values(self.elements, (item,))
        if item and item.get("size") and not self._pending:
            last = (item["size"] - 1) // _PAGE_SIZE * _PAGE_SIZE
            self._request_page(min(offset, last))
        else:
            self._refresh()

    def _request_page(self, offset):
        key = self._rows[self._selected]["id"]
        self._pending = (key, offset)
        self._refresh()
        self.channel.reply(f"page:{key}:{offset}:{_PAGE_SIZE}")
        log.debug("debug page requested id=%d offset=%d", key, offset)

    def _receive_page(self, page):
        if (page["id"], page["offset"]) != self._pending:
            raise ValueError("unexpected debug page")
        self._pages += 1
        self._pending = None
        # The user may have selected a different array while the worker was reading.
        if self._rows.get(self._selected, {}).get("id") != page["id"]:
            self._display_selected()
            return
        self._page = page
        _clear(self.elements)
        for item in page["items"]:
            self.elements.insert("", "end", values=(item["index"], item["value"]))
        self._size_values(self.elements, page["items"])
        self.elements.yview_moveto(0)
        self._refresh()
        log.debug("debug page displayed elements=%d", len(page["items"]))

    def _enabled(self, action):
        if action == "stop":
            return self.state in ("waiting", "running", "paused")
        if self.state != "paused" or self._pending:
            return False
        if action == "previous":
            return bool(self._page and self._page["offset"] > 0)
        if action == "more":
            return bool(self._page and self._page["offset"] + _PAGE_SIZE < self._page["total"])
        return True

    def _command(self, action):
        if not self._enabled(action):
            return
        try:
            if self.channel.finished:
                return
            if action in ("previous", "more"):
                delta = -_PAGE_SIZE if action == "previous" else _PAGE_SIZE
                self._request_page(max(0, self._page["offset"] + delta))
                return
            if action != "stop" and not self.lines.before_resume():
                return
            can_reply = self.state == "paused" and not self._pending
            self.state = "stopping" if action == "stop" else "running"
            self._pending = None
            self.source.tag_remove("debug_line", "1.0", "end")
            self.source.tag_remove("nav_target", "1.0", "end")
            self._history.clear()
            self._refresh()
            if can_reply:
                self.channel.reply(action)
            else:
                self._cancel()
            log.info("debug action=%s reply=%s stop=%d", action, can_reply, self._stops)
        except Exception:
            self._failed()

    def _source_value(self, source, key, default=None):
        if isinstance(source, dict):
            return source.get(key, default)
        return getattr(source, key, default)

    def _navigation_sources(self):
        sources = tuple(getattr(self.channel, "sources", ()) or ())
        if sources:
            return sources
        frame = self._display_frame or self._frame
        if not frame:
            return ()
        mp_line = frame.get("mp_line")
        line = frame.get("source_line") or frame.get("line") or 1
        first_line = mp_line - line + 1 if isinstance(mp_line, int) else 1
        return ({
            "code": frame.get("code", self._code or ""),
            "filename": frame.get("filename", "<inline>"),
            "first_line": first_line,
        },)

    def go_definition(self, index=None):
        """Show the function or class definition at the caret or Tk position."""
        if self.state != "paused":
            return False
        try:
            position = self.source.index("insert" if index is None else index)
            line, column = map(int, position.split("."))
        except (TclError, ValueError):
            return False
        sources = self._navigation_sources()
        frame = self._display_frame or self._frame
        if not sources or not frame:
            self.root.bell()
            return False
        source_index = frame.get("source_index", 0)
        if type(source_index) is not int or not 0 <= source_index < len(sources):
            source_index = 0
        target = resolve_definition(sources, source_index, line, column)
        if target is None:
            self.root.bell()
            log.debug("debug definition not found line=%d column=%d", line, column)
            return False
        if (self._display_frame is frame and target.source_index == source_index
                and target.line == line and target.column <= column < target.end_column):
            return True
        self._history.append({
            "frame": frame,
            "column": self._display_column,
            "execution": self._display_execution,
            "span": self._display_span,
        })
        source = sources[target.source_index]
        code = self._source_value(source, "code", "")
        filename = self._source_value(source, "filename", "<inline>")
        first_line = self._source_value(source, "first_line", 1) or 1
        view = {
            "source_index": target.source_index,
            "filename": filename,
            "code": code if isinstance(code, str) else "",
            "line": target.line,
            "source_line": target.line,
            "function": target.qualname,
        }
        if filename == "<inline>":
            view["mp_line"] = first_line + target.line - 1
        self._show_source(view, execution=False, reset_history=False)
        start = f"{target.line}.{target.column}"
        end = f"{target.line}.{target.end_column}"
        self.source.tag_add("nav_target", start, end)
        self.source.mark_set("insert", start)
        self.source.see(start)
        self.lines.cursor = target.line
        self.lines.schedule()
        self._display_column = target.column
        self._display_span = (target.line, target.column, target.end_column)
        log.info("debug definition source=%d line=%d name=%s history=%d",
                 target.source_index, target.line, target.name, len(self._history))
        return True

    def go_back(self):
        """Restore the previous source position from this paused inspection."""
        if self.state != "paused" or not self._history:
            return False
        state = self._history.pop()
        self._show_source(state["frame"], execution=state["execution"], reset_history=False)
        line = state["frame"].get("source_line") or state["frame"].get("line") or 1
        column = state.get("column") or 0
        start = f"{line}.{column}"
        self.source.mark_set("insert", start)
        self.source.see(start)
        span = state.get("span")
        if span is not None:
            self.source.tag_add("nav_target", f"{span[0]}.{span[1]}", f"{span[0]}.{span[2]}")
        self.lines.cursor = line
        self.lines.schedule()
        self._display_column = column
        self._display_span = span
        log.info("debug definition back line=%d history=%d", line, len(self._history))
        return True

    def _definition_shortcut(self, event=None):
        self.go_definition()
        return "break"

    def _back_shortcut(self, event=None):
        self.go_back()
        return "break"

    def _location(self):
        frame = self._frame
        name = frame.get("filename", "<inline>")
        name = self.label("inline") if name == "<inline>" else name.replace("\\", "/").rsplit("/", 1)[-1]
        line = self.label("line", line=frame.get("source_line") or frame["line"])
        parts = [self.label("paused"), f"{name}  {line}"]
        if frame.get("breakpoint"):
            parts[0] = self.label("break_hit")
        if frame.get("condition_error"):
            key = frame["condition_error"]
            parts[0] = self.label("value_error" if key == "value" else key)
        if "breakpoint_hits" in frame:
            parts.insert(1, f'hit = {frame["breakpoint_hits"]}')
        if frame.get("mp_line") is not None:
            parts.append(".mp  " + self.label("line", line=frame["mp_line"]))
        if frame.get("function"):
            parts.append(frame["function"] + "()")
        if frame.get("table_id") is not None:
            parts.append(f'{self.label("table")} {frame["table_id"]}')
        return "   ·   ".join(parts)

    def _element_caption(self):
        item = self._rows.get(self._selected)
        if not item:
            return self.label("pick") if self.state == "paused" else ""
        if "id" not in item:
            return item["name"]
        if self._pending:
            detail = self.label("reading")
        elif self._page:
            total = self._page["total"]
            detail = self.label("page", page=self._page["offset"] // _PAGE_SIZE + 1,
                            pages=(total + _PAGE_SIZE - 1) // _PAGE_SIZE, total=total)
        elif not item.get("size"):
            detail = self.label("empty")
        else:
            return ""
        return detail + "   ·   " + item["name"]

    def _refresh(self):
        if self.state == "closed":
            return
        if self.state == "paused":
            message = self._location()
        elif self.state == "finished":
            message = self.channel.summary or self.label("finished")
        else:
            message = self.label(self.state)
        self.status.configure(text=message)
        self.lines.controls()
        self.lines.schedule()
        self.caption.configure(text=self._element_caption())
        for name, (action, _) in _ACTIONS.items():
            enabled = self._enabled(action)
            if self._buttons.get(action) != enabled:
                self.ui[name].configure(state="normal" if enabled else "disabled")
                self._buttons[action] = enabled

    def _cancel(self):
        if self.channel is None or self._cancelled:
            return
        try:
            if not self.channel.finished:
                self.channel.cancel()
                self._cancelled = True
        except Exception:
            log.exception("debug cancellation failed")
            if self.state == "stopping":
                self.state = "error"
                self._refresh()

    def _failed(self):
        log.exception("debug panel failed state=%s stops=%d", self.state, self._stops)
        self.state, self._pending = "error", None
        self._cancel()
        self._refresh()

    def close(self):
        if self.state == "closed":
            return True
        self.state = "closed"
        self._cancel()
        self.lines.close()
        try:
            if self._after is not None:
                self.root.after_cancel(self._after)
                self._after = None
            if self._paint_after is not None:
                self.root.after_cancel(self._paint_after)
                self._paint_after = None
            for widget, event, callback in self._bindings:
                widget.unbind(event, callback)
            self._bindings.clear()
            self.hints.dismiss()
        except TclError:
            log.debug("debug widgets already destroyed", exc_info=True)
        log.info("debug panel closed stops=%d pages=%d elapsed=%.3fs",
                 self._stops, self._pages, perf_counter() - self._started)
        return True
