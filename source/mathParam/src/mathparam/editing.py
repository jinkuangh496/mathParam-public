"""Editing operations on the existing designer text and output controls."""
import re
import tkinter as tk

from .catalog import hint
from .language.editor import completion_span, highlight, suggest
from .language._expression import Names
from .language._syntax import Block, Statement
from .logging_api import get_logger
from .model import Diagnostic
from .prediction_editor import (
    fold_regions, masked_source, safe_book_blocks, safe_statements,
)
from .snippet import SnippetChoice, is_trigger, popup_header, snippet_suggestions

log = get_logger(__name__)


def visible_text(source):
    return source.replace("\r\n", "\n").replace("\r", "\n")


def original_endings(source, displayed):
    """Save an unchanged document byte-for-byte, including its mixed line endings."""
    original = visible_text(source)
    if original == displayed:
        return source
    endings = re.findall(r"\r\n?|\n", source)
    if not endings:
        return displayed
    lines = displayed.split("\n")
    # Insertions in one block must not shift the original line endings of following blocks.
    before = original.split("\n")
    common = min(len(lines), len(before))
    head = tail = 0
    while head < common and lines[head] == before[head]:
        head += 1
    while head+tail < common and lines[-1-tail] == before[-1-tail]:
        tail += 1
    split_at = min(head, len(lines)-1, len(endings))
    remain = max(0, len(lines)-1-split_at)
    keep_end = min(max(0, tail-1), remain, len(endings)-split_at)
    reuse = endings[split_at:len(endings)-keep_end][:remain-keep_end]
    following = endings[len(endings)-keep_end:]
    nearby = endings[max(0, split_at-1)]
    merged = endings[:split_at] + reuse + [nearby]*(remain-keep_end-len(reuse)) + following
    return "".join(line + merged[i]
                   for i, line in enumerate(lines[:-1])) + lines[-1]


def current_block(source, line):
    return sum(first <= line for first, _ in safe_book_blocks(source))


def table_region(source, line):
    """Return a complete table statement in this block, never a partial edit."""
    blocks = safe_book_blocks(source)
    index = sum(first <= line for first, _ in blocks) - 1
    if index < 0:
        raise Diagnostic("E060")
    text = blocks[index][1]
    base = sum(len(part) for _, part in blocks[:index])
    starts = [base + int(text.startswith("\ufeff"))]
    starts.extend(base+m.end() for m in re.finditer(r"\r\n?|\n", text))
    region = None
    for tokens in safe_statements(text, phase="P7"):
        if tokens[0].keyword != "table":
            continue
        if region is not None:
            raise Diagnostic("E025", tokens[0].span)
        if any(a.kind == ")" and b.keyword in ("from", "来自") for a, b in zip(tokens, tokens[1:])):
            raise Diagnostic("E050", tokens[0].span, "bound_table")
        Statement(tokens, Block(Names("P7"), allow_plan=True,
                                prediction=object())).read(first=True)
        left, right = tokens[0].span, tokens[-2].span
        if tokens[-2].kind != "]":
            raise Diagnostic("E011", right)
        region = (starts[left.line-1] + left.column-1, starts[right.end_line-1] + right.end_column-1)
    return region or (base+len(text), base+len(text))


class Editor:
    def __init__(self, window, text, report, colors):
        self.window, self.text, self.report = window, text, report
        self.items = []
        self.choice_action = None
        self._snippet_active = False
        self._snippet_pending = None
        self._typing = False
        self._pending = None
        self._fold_tags = {}
        self._folded = set()
        self._regions = None
        self.text.configure(undo=True, maxundo=150, autoseparators=True, wrap="none",
                            padx=14, pady=12, spacing1=2, spacing3=2)
        for name, color in (("number", colors.info), ("keyword", colors.primary),
                            ("function", colors.success), ("string", colors.warning),
                            ("comment", colors.secondary)):
            self.text.tag_configure(name, foreground=color)
        self.text.tag_configure("issue", foreground=colors.danger, underline=True)
        self.text.tag_raise("issue")
        self.text.tag_raise("sel")

    def read(self):
        return self.text.get("1.0", "end-1c")

    def offset(self, index="insert"):
        return len(self.text.get("1.0", index))

    def bind(self):
        self.text.bind("<<Modified>>", self._changed, add="+")
        self.text.bind("<Double-Button-1>", self._select_token)
        self.text.bind("<F10>", self._insert_question)
        self.text.bind("<F8>", self._workbook)
        self.text.bind("<Control-k>", lambda e: self.completion(False))
        self.text.bind("<Control-m>", lambda e: self.completion(True))
        self.text.bind("<Tab>", self._accept)
        self.text.bind("<Return>", self._accept)
        self.text.bind("<Escape>", self._dismiss)
        self.text.bind("<KeyPress>", self._note_key, add="+")
        self.text.bind("<KeyRelease>", self._check_snippet, add="+")
        self.text.bind("<ButtonRelease-1>", self._check_snippet, add="+")
        self.text.bind("<<Paste>>", self._not_typing, add="+")
        self.text.bind("<<Cut>>", self._not_typing, add="+")
        self.text.bind("<Control-period>", self.window.apply_repair)
        self.text.bind("<Motion>", self._hover, add="+")
        self.text.bind("<Leave>", lambda event: self.window.status(*self.window._status), add="+")
        for key, direction in (("Up", -1), ("Down", 1)):
            self.text.bind("<"+key+">", lambda e, d=direction: self._move(d))

    def _workbook(self, event):
        if not self.window.busy:
            from .workbook_panel import open_workbook
            self.window._call(open_workbook, self.window)
        return "break"

    def _insert_question(self, event):
        if not self.window.busy and self.window.mode == "script":
            t = self.text
            at = self.offset()
            before = t.get("insert linestart", "insert")
            after = t.get("insert", "insert lineend")
            prefix = ("\n" if before.strip() else "") + 'question "'
            self.change(at, at, prefix+'"' + ("\n" if after.strip() else ""))
            t.mark_set("insert", f"1.0+{at+len(prefix)}c")
            t.tag_remove("sel", "1.0", "end")
            t.see("insert")
            log.debug("inserted question at offset=%d", at)
        return "break"

    def _select_token(self, event):
        # Use the DSL token span even in an unformatted script.
        from .editor_actions import _tokenize, _split_comment
        from .keyword_help import lookup
        t = self.text
        line, col = map(int, t.index(f"@{event.x},{event.y}").split("."))
        try:
            code, _ = _split_comment(t.get(f"{line}.0", f"{line}.end"))
            for token in _tokenize(code, line):
                a, b = token.span.column-1, token.span.end_column-1
                if a <= col < b and token.kind not in ("quoted", "string", "number") and lookup(token.text):
                    t.focus_set()
                    t.tag_remove("sel", "1.0", "end")
                    t.tag_add("sel", f"{line}.{a}", f"{line}.{b}")
                    t.mark_set("insert", f"{line}.{b}")
                    return "break"
        except Diagnostic:
            return

    def _hover(self, event):
        policy = getattr(self.window,"hint_policy",None)
        if self.window.busy or (policy and not policy.allows("editor")):
            return
        pos = self.text.index(f"@{event.x},{event.y}")
        tags = self.text.tag_names(pos)
        if any(t in tags for t in ("comment", "string")):
            self.window.status(*self.window._status)
            return
        word = self.text.get(pos + " wordstart", pos + " wordend")
        line = int(pos.partition(".")[0])
        if (word and self.window.result
                and any(r.open_line <= line <= r.close_line for r in self.python_folds())):
            self.window.status(*self.window._status)
            return
        value = hint(word) if any(t in tags for t in ("keyword", "function")) else ""
        if not value and word and self.window.result:
            for block in self.window.result["blocks"]:
                if word in block.get("parameter_names", ()):
                    value = self.window.t("parameters") + "    " + word
                    break
                if word in block.get("columns", ()):
                    value = self.window.t("table") + "    " + word
                    break
        if value:
            self.window.ui["使用提示"].configure(text=value)
        else:
            self.window.status(*self.window._status)

    def replace_all(self, source):
        w = self.text
        columns = getattr(self.window, "columns", None)
        if columns:
            columns.clear()
        self._clear_folds()
        search = getattr(self.window, "search", None)
        if search is not None:
            search.reset()
        w.delete("1.0", "end")
        w.insert("1.0", visible_text(source))
        w.mark_set("insert", "1.0")
        w.edit_reset()
        w.edit_modified(False)
        self.items = []
        if not getattr(self.window, "navigator", None):
            self.highlight()

    def _total_lines(self):
        try:
            return max(1, int(self.text.index("end-1c").split(".")[0]))
        except (tk.TclError, ValueError):
            return max(1, self.read().count("\n") + 1)

    def _clear_folds(self):
        nav = getattr(getattr(self.window,"commands",None), "navigation", None)
        if nav:
            nav.clear_folds()
        self._regions = None
        tags = getattr(self, "_fold_tags", {})
        for tag in tuple(tags.values()):
            try:
                self.text.tag_configure(tag, elide=False)
                self.text.tag_remove(tag, "1.0", "end")
            except tk.TclError:
                pass
        self._fold_tags = {}
        self._folded = set()

    def python_folds(self):
        """Return fold regions in the current document without changing source text."""
        if getattr(self, "_regions", None) is None:
            self._regions = fold_regions(self.read())
        return self._regions

    def _select_folds(self, line=None):
        regions = self.python_folds()
        if line is None:
            return regions
        try:
            line = int(line)
        except (TypeError, ValueError):
            return ()
        for region in regions:
            if line in (region.index, region.header_line, region.open_line):
                return (region,)
        for region in regions:
            if region.open_line <= line <= region.close_line:
                return (region,)
        return ()

    def _unfold_regions(self, regions):
        changed = []
        for region in regions:
            tag = self._fold_tags.pop(region.index, None)
            if tag is None:
                self._folded.discard(region.index)
                continue
            try:
                self.text.tag_configure(tag, elide=False)
                self.text.tag_remove(tag, "1.0", "end")
            except tk.TclError:
                log.exception("python unfold failed region=%d", region.index)
                continue
            self._folded.discard(region.index)
            changed.append(region.index)
        if changed:
            log.info("python unfold complete regions=%s", changed)
            view = getattr(self.window, "code_view", None)
            if view is not None:
                view.refresh()
        return tuple(changed)

    def fold_python(self, line=None):
        """Fold one inline Python fence (by header/body line) or all fences."""
        if getattr(self.window, "busy", False):
            return ()
        regions = self._select_folds(line)
        total = self._total_lines()
        folded = []
        for region in regions:
            tag = self._fold_tags.get(region.index)
            if tag is None:
                tag = f"python_fold_{region.index}"
                try:
                    self.text.tag_configure(tag, elide=True)
                except tk.TclError:
                    log.exception("python fold configure failed region=%d", region.index)
                    continue
                self._fold_tags[region.index] = tag
            start = f"{region.open_line}.0"
            end = f"{region.close_line + 1}.0" if region.close_line < total else "end"
            try:
                self.text.tag_add(tag, start, end)
            except tk.TclError:
                log.exception("python fold apply failed region=%d", region.index)
                continue
            try:
                cursor_line = int(self.text.index("insert").split(".")[0])
                if region.open_line <= cursor_line <= region.close_line:
                    self.text.mark_set("insert", f"{region.header_line}.end")
            except (tk.TclError, ValueError, AttributeError):
                pass
            self._folded.add(region.index)
            folded.append(region.index)
        if folded:
            self.text.edit_modified(False)
            view = getattr(self.window, "code_view", None)
            if view is not None:
                view.refresh()
            log.info("python fold complete regions=%s", folded)
        return tuple(folded)

    def unfold_python(self, line=None):
        """Unfold one inline Python fence (by header/body line) or all fences."""
        if line is None:
            if not self._fold_tags and not self._folded:
                return ()
            regions = self.python_folds()
            indices = tuple(self._folded)
            self._unfold_regions(regions)
            self._clear_folds()
            self.text.edit_modified(False)
            log.info("python unfold all complete regions=%s", indices)
            return indices
        changed = self._unfold_regions(self._select_folds(line))
        if changed:
            self.text.edit_modified(False)
        return changed

    def toggle_python_fold(self, line=None):
        """Toggle a fence or all fences and return whether any fence is now folded."""
        if line is None:
            if self._folded:
                self.unfold_python()
                return False
            self.fold_python()
            return bool(self._folded)
        region = self._select_folds(line)
        if region and any(item.index in self._folded for item in region):
            self._unfold_regions(region)
            self.text.edit_modified(False)
            return False
        self.fold_python(line)
        return any(item.index in self._folded for item in region)

    def is_python_folded(self, line=None):
        if line is None:
            return bool(self._folded)
        return any(region.index in self._folded for region in self._select_folds(line))

    def unfold_containing(self, line):
        """Make an error or navigation target inside a folded fence visible."""
        nav = getattr(getattr(self.window,"commands",None), "navigation", None)
        if nav:
            nav.unfold(line)
        if not self._folded:
            return ()
        regions = tuple(region for region in self.python_folds()
                        if region.open_line <= line <= region.close_line
                        and region.index in self._folded)
        if not regions:
            return ()
        changed = self._unfold_regions(regions)
        if changed:
            self.text.edit_modified(False)
        return changed

    def change(self, start, stop, value, *, focus=True):
        w = self.text
        columns = getattr(self.window, "columns", None)
        if columns:
            columns.clear()
        self._clear_folds()
        w.edit_separator()
        w.replace(f"1.0+{start}c", f"1.0+{stop}c", value)
        w.mark_set("insert", f"1.0+{start+len(value)}c")
        w.edit_separator()
        w.see("insert")
        if focus:
            w.focus_set()
        view = getattr(self.window, "code_view", None)
        if view is not None:
            view.refresh()

    def _changed(self, event=None):
        if not self.text.edit_modified():
            return
        columns = getattr(self.window, "columns", None)
        if columns:
            columns.changed()
        self._clear_folds()
        self.text.edit_modified(False)
        snippet_popup = any(isinstance(item, SnippetChoice) for item in self.items)
        typing = self._typing
        self._typing = False
        self._snippet_active = False
        self.items = []
        self.window.navigator.changed()
        self.window.editor_changed()
        search = getattr(self.window, "search", None)
        if search is not None and getattr(search, "editor", self) is self:
            search.changed()
        if snippet_popup:
            self.window.render()
        if typing:
            self._cancel_snippet_pending()
            self._snippet_pending = self.text.after_idle(self._offer_auto_snippet)
        if self._pending:
            self.text.after_cancel(self._pending)
        self._pending = self.text.after(90, self.highlight)

    def highlight(self):
        if self._pending:
            self.text.after_cancel(self._pending)
        self._pending = None
        if hasattr(self.window, "code_view"):
            self.window.code_view.refresh()
            return
        for kind in ("keyword", "number", "function", "string", "comment"):
            self.text.tag_remove(kind, "1.0", "end")
        spans = {}
        # Move the highlighter's bounded work window with the active model.
        nav = getattr(self.window, "navigator", None)
        if nav and nav.pending:
            return
        line = nav.lines[nav.position()] if nav and nav.lines else 1
        first = self.text.index(f"{line}.0")
        if self.text.compare("insert", ">", f"{first}+30000c"):
            first = self.text.index("insert-16000c linestart")
        source = self.read()
        masked = masked_source(source) if "```" in source else source
        start_offset = self.offset(first)
        chunk = masked[start_offset:start_offset + 32768]
        for kind, start, end in highlight(chunk, phase="P10"):
            spans.setdefault(kind, []).extend((f"{first}+{start}c", f"{first}+{end}c"))
        for kind, ranges in spans.items():
            self.text.tag_add(kind, *ranges)

    def mark(self, issue):
        self.text.tag_remove("issue", "1.0", "end")
        if issue:
            self.unfold_containing(issue["line"])
            start = f'{issue["line"]}.0+{issue["column"]-1}c'
            end = f'{issue["end_line"]}.0+{max(0, issue["end_column"]-1)}c'
            if self.text.compare(start, ">=", end):
                end = f"{start}+1c"
            self.text.tag_add("issue", start, end)
            self.text.see(start)

    def history(self, undo):
        if self.window.busy:
            return
        columns = getattr(self.window, "columns", None)
        if columns:
            columns.clear()
        try:
            (self.text.edit_undo if undo else self.text.edit_redo)()
        except tk.TclError:
            self.text.bell()
        self.text.focus_set()
        view = getattr(self.window, "code_view", None)
        if view is not None:
            view.refresh()

    def completion(self, functions):
        if self.window.busy:
            return "break"
        self._cancel_snippet_pending()
        self._typing = False
        source = self.read()
        cursor = self.offset()
        self.span = completion_span(source, cursor)
        self.functions = functions
        self.choice_action = None
        snippets = () if functions or self._selection() else self._snippet_choices(source, cursor)
        # A typed Chinese prefix still selects its own spellings, regardless of the UI.
        self.items = [*snippets, *suggest(source, cursor, functions=functions, phase="P10")]
        self._snippet_active = bool(snippets)
        self.selection = 0
        if self.items:
            self._options()
            if snippets:
                log.debug("editor snippets offered ids=%s language=%s count=%d",
                          ",".join(item.id for item in snippets),
                          snippets[0].language, len(snippets))
        else:
            self.window.status("no_suggestions")
        return "break"

    def offer_choices(self, items, action):
        self._cancel_snippet_pending()
        self._snippet_active = False
        self.items = list(items)
        self.choice_action = action
        self.functions = False
        self.selection = 0
        self.text.focus_set()
        self._options()

    def _options(self):
        out = self.report
        out.configure(state="normal")
        out.delete("1.0", "end")
        has_snippets = any(isinstance(item, SnippetChoice) for item in self.items)
        if has_snippets:
            heading = popup_header(self._language())
        else:
            key = ("choose_sheet" if self.choice_action else
                   ("shortcut_functions" if self.functions else "shortcut_words"))
            heading = self.window.t(key) + "     ↑ ↓    Tab    Esc"
        out.insert("end", heading + "\n\n", "heading")
        for idx, item in enumerate(self.items):
            tag = f"option_{idx}"
            marker = "›  " if idx == self.selection else "    "
            if isinstance(item, SnippetChoice):
                shown = f"{item.title} — {item.summary}"
            else:
                shown = hint(item) if self.functions else item
            out.insert("end", marker + shown + "\n",
                       (tag, "answer" if idx == self.selection else "body"))
            out.tag_bind(tag, "<Button-1>", lambda event, j=idx: self._insert(j))
        if 0 <= self.selection < len(self.items):
            chosen = self.items[self.selection]
            if isinstance(chosen, SnippetChoice):
                out.insert("end", "\n" + chosen.text + "\n", "formula")
        out.see(f"{self.selection+3}.0")
        out.configure(state="disabled")

    def _move(self, delta):
        if self.items:
            self.selection = (self.selection + delta) % len(self.items)
            self._options()
            return "break"

    def _dismiss(self, event=None):
        self._typing = False
        self._snippet_active = False
        if self.items:
            self.items = []
            self.window.render()
            return "break"
        search = getattr(self.window, "search", None)
        if search is not None and search.visible:
            search.close()
            return "break"

    def _accept(self, event):
        if self.items:
            self._insert(self.selection)
            return "break"

    def _insert(self, index):
        if index >= len(self.items) or self.window.busy:
            return
        item = self.items[index]
        if self.choice_action:
            action = self.choice_action
            self.choice_action, self.items = None, []
            self.window.render()
            self.window._call(action, item)
            return
        if isinstance(item, SnippetChoice):
            source = self.read()
            start, end = item.replace if item.replace is not None else self.span
            self.items = []
            self._snippet_active = False
            self._typing = False
            self._cancel_snippet_pending()
            if not (0 <= start <= end <= len(source)):
                log.warning("editor snippet rejected stale range id=%s start=%d end=%d chars=%d",
                            item.id, start, end, len(source))
                self.window.render()
                return
            if item.replace is not None and not any(
                    current.id == item.id and current.replace == item.replace
                    for current in snippet_suggestions(
                        source, end, language=item.language
                    )):
                log.warning("editor snippet rejected changed source id=%s start=%d end=%d",
                            item.id, start, end)
                self.window.render()
                return
            self.change(start, end, item.text)
            self.window.render()
            log.info("editor snippet inserted id=%s language=%s lines=%d chars=%d",
                     item.id, item.language, len(item.lines), len(item.text))
            return
        word = item
        start, end = self.span
        self.items = []
        self._snippet_active = False
        if self.functions and self.text.get(f"1.0+{end}c", f"1.0+{end+1}c") != "(":
            self.change(start, end, word + "()")
            self.text.mark_set("insert", "insert-1c")
        else:
            self.change(start, end, word)
        self.window.render()

    def _language(self):
        return getattr(self.window, "language", "zh_CN") or "zh_CN"

    def _selection(self):
        try:
            return bool(self.text.tag_ranges("sel"))
        except (AttributeError, tk.TclError):
            return False

    def _snippet_choices(self, source, cursor):
        if getattr(self.window, "mode", "script") != "script":
            return ()
        try:
            return snippet_suggestions(source, cursor, language=self._language())
        except Exception:
            log.exception("editor snippet suggestion failed cursor=%d", cursor)
            return ()

    def _cancel_snippet_pending(self):
        if self._snippet_pending is None:
            return
        try:
            self.text.after_cancel(self._snippet_pending)
        except (AttributeError, tk.TclError):
            pass
        self._snippet_pending = None

    def _note_key(self, event):
        state = getattr(event, "state", 0)
        char = getattr(event, "char", "")
        self._typing = bool(
            getattr(self.window, "mode", "script") == "script"
            and not self.window.busy
            and not (state & 0x000C)
            and isinstance(char, str) and len(char) == 1 and char.isprintable()
        )
        return None

    def _not_typing(self, event=None):
        self._typing = False
        return None

    def _offer_auto_snippet(self):
        self._snippet_pending = None
        if self.window.busy or getattr(self.window, "mode", "script") != "script":
            return
        if self._selection() or not self.text.compare("insert","==","insert lineend"):
            return
        if not is_trigger(self.text.get("insert linestart","insert")):
            return
        source = self.read()
        cursor = self.offset()
        snippets = self._snippet_choices(source, cursor)
        if not snippets:
            return
        if self._snippet_active and any(isinstance(item, SnippetChoice) for item in self.items):
            return
        self._snippet_active = False
        self.span = completion_span(source, cursor)
        self.functions = False
        self.choice_action = None
        self.items = list(snippets)
        self.selection = 0
        self._snippet_active = True
        self._options()
        log.debug("editor snippet auto offered id=%s language=%s cursor=%d",
                  snippets[0].id, snippets[0].language, cursor)

    def _check_snippet(self, event=None):
        if not self._snippet_active or not any(isinstance(item, SnippetChoice) for item in self.items):
            self._snippet_active = False
            return None
        if (self._selection() or self.window.busy
                or getattr(self.window, "mode", "script") != "script"):
            self._clear_snippet_popup()
            return None
        source = self.read()
        cursor = self.offset()
        current = self._snippet_choices(source, cursor)
        shown = tuple(item for item in self.items if isinstance(item, SnippetChoice))
        if len(current) == len(shown) and all(
                a.id == b.id and a.replace == b.replace and a.indent == b.indent
                for a, b in zip(current, shown)):
            return None
        self._clear_snippet_popup()
        return None

    def _clear_snippet_popup(self):
        self.items = []
        self._snippet_active = False
        self._typing = False
        self.window.render()
