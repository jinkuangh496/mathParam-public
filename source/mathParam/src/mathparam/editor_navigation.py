"""Definition links, return locations and non-destructive folding for the workbench text panes."""
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import sys
from unicodedata import normalize

from .language._lex import _tokens
from .language._prediction import is_context_word, scan_predictions, _read_source_file
from .language.editor import _scan
from .logging_api import get_logger
from .model import Diagnostic
from .prediction_editor import masked_source, python_fences, safe_book_blocks
from .source_navigation import fold_blocks, index_source, resolve_definition

log = get_logger(__name__)
_BRACKET = re.compile(r"^\s*(?:table|chart|style|curveReport|historyPlot|sensitivity|表格|数据表|图表|绘图|图样|曲线评价|优化过程图|参数敏感性)\b", re.I)
_HEADING = re.compile(r'^\s*(?:question|model|问题|模型)\s*"', re.I)
_FOLDABLE = re.compile(r"^\s*(?:async\s+def|def|class|predict|预测入口|预测)\s+\S", re.I)


def prediction_path(line, column):
    """Return a file token only on an actual prediction declaration."""
    try:
        tokens = list(_tokens(line, 1, True))
    except Diagnostic:
        return None
    if (len(tokens) == 5 and is_context_word(tokens[0], "predict")
            and is_context_word(tokens[1], "python") and tokens[2].kind == "id"
            and is_context_word(tokens[3], "from") and tokens[4].kind == "string"):
        path = tokens[4]
        if path.span.column - 1 <= column < path.span.end_column and path.text.casefold().endswith(".py"):
            return path
    return None


def reveal_python(line, column, base_dir, *, launch=None):
    token = prediction_path(line, column)
    if not token:
        return False
    path, *_ = _read_source_file(token.text, base_dir, token.span, {})
    log.info("locating Python source platform=%s", sys.platform)
    try:
        if launch is not None:
            launch(path)
        elif os.name == "nt":
            subprocess.Popen([str(Path(os.environ["WINDIR"]) / "explorer.exe"), "/select,", str(path)],
                             shell=False)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)], shell=False)
        else:
            subprocess.Popen(["xdg-open", str(path.parent)], shell=False)
    except OSError as exc:
        log.exception("cannot reveal Python file")
        raise Diagnostic("E054", token.span, "file_data") from exc
    log.info("file location opened")
    return True


def block_at(text, line):
    parts = safe_book_blocks(text)
    return next(((n, part) for n, part in reversed(parts) if n <= line), (1, text))


def fold_range(text, line):
    """Return the header and last body line for the innermost applicable code block."""
    first, part = block_at(text, line)
    rows = part.splitlines()
    local = line - first + 1
    if not 1 <= local <= len(rows):
        return None
    if _HEADING.match(rows[local-1]):
        last = first + len(rows)-1
        return (line, last) if last > line else None
    for fence in python_fences(part):
        end = fence.close_line or len(rows)
        if fence.header_line <= local <= end:
            func = [b for b in fold_blocks(fence.code)
                    if b.header_line <= local-fence.open_line <= b.end_line]
            if func:
                block = max(func, key=lambda b:b.header_line)
                return (first + fence.open_line + block.header_line - 1,
                        first + fence.open_line + block.end_line - 1)
            return first + fence.header_line - 1, first + end - 1
    start = None
    depth = 0
    for i, raw in enumerate(masked_source(part).splitlines(), first):
        if start is None and _BRACKET.match(raw):
            start = i
        if start is None:
            continue
        for token in _scan(raw, 0, len(raw)):
            if token.kind == "[":
                depth += 1
            elif token.kind == "]":
                depth -= 1
        if depth <= 0 and (i > start or "[" in raw):
            if start <= line <= i and i > start:
                return start, i
            start, depth = None, 0
    return None


def _declared_name(part, name):
    for line, raw in enumerate(masked_source(part).splitlines(), 1):
        words = list(_scan(raw, 0, len(raw)))
        if not words:
            continue
        first = words[0].word
        if first not in {"real","whole","integer","binary","choice","let","given","readout",
                         "input","paramnames","fit","table","flow","initial","state","参数名列表"}:
            continue
        for item in words[1:]:
            if item.raw == "=" or item.word in {"in","as","start","search","decimals","weight"}:
                break
            if item.kind == "id" and normalize("NFC", item.raw) == name:
                return line, item.start, item.end
    return None


@dataclass(frozen=True, slots=True)
class Destination:
    sources: tuple
    source_index: int
    line: int
    column: int
    end: int
    first: int = 1

    @property
    def external(self):
        return self.source_index >= 0 and self.sources[self.source_index].filename != "<inline>"

    @property
    def editor_line(self):
        offset = self.sources[self.source_index].first_line-1 if self.source_index >= 0 else 0
        return self.first + self.line + offset - 1


def destination(text, line, column, base_dir=None):
    """Resolve one question in isolation. Parsing sources never imports a module."""
    first, part = block_at(text, line)
    local = line-first+1
    rows = part.splitlines()
    if not 1 <= local <= len(rows):
        return None
    raw = rows[local-1]
    in_python = next((p for p in python_fences(part) if p.open_line < local < (p.close_line or len(rows)+1)),None)
    pieces = list(_scan(raw, 0, len(raw)))
    word = next((token for token in pieces if token.kind == "id" and token.start <= column <= token.end),None)
    if not word and not in_python:
        return None
    name = normalize("NFC", word.raw) if word else ""
    if not in_python:
        found = _declared_name(part, name)
        if found:
            return Destination((), -1, *found, first)
    sources = scan_predictions(part, base_dir=base_dir).sources
    if in_python:
        index = next((i for i, s in enumerate(sources)
                      if s.filename == "<inline>" and s.first_line == in_python.open_line+1), None)
        if index is None:
            return None
        result = resolve_definition(sources, index, local-in_python.open_line, column)
        if result:
            return Destination(sources, result.source_index, result.line, result.column, result.end_column, first)
        return None
    for index, source in enumerate(sources):
        if source.role != "entry":
            continue
        definition = index_source(source.code, index).module_definition((name,))
        if definition:
            d = definition.target
            return Destination(sources, index, d.line, d.column, d.end_column, first)
    return None


class Navigation:
    """Use the original editor and its read-only report for linked external Python."""
    def __init__(self, work):
        self.work = work
        self.stack = []
        self.current = None
        self.folded = {}
        self.offset = 0
        self.text = work.editor.text
        for widget in (self.text, work.out):
            widget.bind("<F12>", self._jump, add="+")
            widget.bind("<Control-Button-1>", self._jump, add="+")
            widget.bind("<Alt-Left>", self._back, add="+")
        self.text.bind("<Control-Shift-bracketleft>", self._toggle, add="+")
        self.text.bind("<Control-Shift-braceleft>", self._toggle, add="+")
        self.text.bind("<Control-bracketleft>", self._toggle, add="+")

    def reset(self):
        self.stack.clear()
        self.current = None
        self.clear_folds()

    def clear_folds(self):
        for tag, _ in self.folded.values():
            self.text.tag_delete(tag)
        self.folded.clear()

    def unfold(self, line):
        for first, (tag, end) in tuple(self.folded.items()):
            if first < line <= end:
                self.text.tag_delete(tag)
                del self.folded[first]

    def marker(self, line):
        if line in self.folded:
            return "▸"
        raw = self.text.get(f"{line}.0", f"{line}.end")
        if _HEADING.match(raw):
            return "▾"
        if _BRACKET.match(raw):
            depth = sum((p.kind=="[")-(p.kind=="]") for p in _scan(raw,0,len(raw)))
            return "▾" if depth > 0 else ""
        if _FOLDABLE.match(raw):
            if raw.lstrip().casefold().startswith(("predict ", "预测 ", "预测入口 ")):
                if not self.text.get(f"{line+1}.0", f"{line+1}.end").strip().startswith("```"):
                    return ""
                return "▸" if self.work.editor.is_python_folded(line) else "▾"
            return "▾" if raw.partition("#")[0].rstrip().endswith(":") else ""
        return ""

    def toggle(self, line=None):
        if self.work.busy:
            return
        t = self.text
        line = line or int(t.index("insert").partition(".")[0])
        if line in self.folded:
            tag, _ = self.folded.pop(line)
            t.tag_delete(tag)
        else:
            region = fold_range(self.work.editor.read(), line)
            if not region:
                self.work.status("no_fold")
                return
            first, last = region
            if first in self.folded:
                return self.toggle(first)
            if any(item.header_line==first and item.index in self.work.editor._folded
                   for item in self.work.editor.python_folds()):
                self.work.editor.unfold_python(first)
                return
            tag = f"nav_fold_{first}"
            t.tag_configure(tag, elide=True)
            t.tag_add(tag, f"{first+1}.0", f"{last+1}.0")
            self.folded[first] = (tag, last)
            if first < int(t.index("insert").partition(".")[0]) <= last:
                t.mark_set("insert", f"{first}.end")
            t.see(f"{first}.0")
        self.work.code_view.refresh()
        log.info("source fold line=%d count=%d", line, len(self.folded))

    def _toggle(self, event):
        self.work._call(self.toggle)
        return "break"

    def _jump(self, event):
        external = event.widget is self.work.out
        if external and not self.viewing:
            return
        pos = event.widget.index(f"@{event.x},{event.y}" if event.num == 1 else "insert")
        self.work._call(self.jump, pos, external)
        return "break"

    def _back(self, event):
        self.work._call(self.back)
        return "break"

    @property
    def viewing(self):
        return self.work.helping and self.work._topic == "model_source" and self.current is not None

    @property
    def directory(self):
        path = self.work.files.path
        return path.absolute().parent if path else None

    def reveal(self, pos):
        line, col = map(int, self.text.index(pos).split("."))
        if not reveal_python(self.text.get(f"{line}.0", f"{line}.end"), col, self.directory):
            self.work.status("no_definition")

    def jump(self, position=None, external=False):
        w = self.work
        if w.busy:
            return
        t = w.out if external else self.text
        pos = t.index(position or "insert")
        line, column = map(int, pos.split("."))
        target = None
        if external and self.viewing:
            c = self.current
            match = resolve_definition(c.sources, c.source_index, line-self.offset, column)
            if match:
                target = Destination(c.sources, match.source_index, match.line,
                                     match.column, match.end_column, c.first)
        else:
            target = destination(w.editor.read(), line, column, self.directory)
        if target is None:
            return w.status("no_definition")
        self.stack.append((self.current if external else None, pos, t.xview()[0], t.yview()[0]))
        del self.stack[:-64]
        if target.external:
            self.show_source(target)
        else:
            w.editor.unfold_containing(target.editor_line)
            self._highlight(self.text, target.editor_line, target.column, target.end)
        w.commands.sync()
        log.info("source jump external=%s depth=%d", target.external, len(self.stack))

    def _highlight(self, text, line, start, end):
        index = f"{line}.{start}"
        text.tag_remove("sel","1.0","end")
        text.tag_add("sel",index,f"{line}.{end}")
        text.mark_set("insert",index)
        text.see(index)
        text.focus_set()

    def show_source(self, target):
        self.current = target
        w = self.work
        w._topic_source = ""
        w.display_help("", "model_source")

    def render_source(self):
        w = self.work
        c = self.current
        src = c.sources[c.source_index]
        w.out.insert("end", Path(src.filename).name + "   ·   ", "heading")
        w.help_view._link(w.t("code_back")+"   Alt+←", self.back)
        w.out.insert("end","\n\n")
        self.offset = int(w.out.index("end-1c").split(".")[0])-1
        w.out.tag_configure("source_code", font=(w.code_view.face, w.code_view.size))
        w.out.insert("end",src.code,"source_code")
        log.debug("read-only source displayed line=%d", c.line)

    def back(self):
        if self.work.busy or not self.stack:
            return
        previous, pos, x, y = self.stack.pop()
        w = self.work
        if previous:
            self.show_source(previous)
            text = w.out
        else:
            if self.viewing:
                self.current = None
                w.helping = False
                w.render()
            text = self.text
            w.editor.unfold_containing(int(pos.split(".")[0]))
        text.tag_remove("sel","1.0","end")
        text.mark_set("insert",pos)
        text.xview_moveto(x)
        text.yview_moveto(y)
        text.see("insert")
        text.focus_set()
        w.commands.sync()
        log.info("source position restored depth=%d", len(self.stack))
