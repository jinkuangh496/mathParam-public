"""Session records for runs and postprocessing. Replaying a record only reads frozen data."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import perf_counter
from tkinter import font as tkfont

from .language import book_blocks
from .language._prediction import _read_source_file
from .logging_api import get_logger
from .model import Diagnostic, Span

log = get_logger(__name__)


def _isolated(row):
    # Solver arrays and tables are immutable after publication. Presentation is
    # replaced on F9. Its mutable lookup tables must never be shared with history.
    result = dict(row)
    for field in ("sensitivities", "session_variables", "session_details"):
        if field in row:
            result[field] = row[field].copy()
    return result


def _question_parts(request):
    source = (request or {}).get("source", "")
    if (request or {}).get("mode") == "expression":
        return (source,)
    try:
        return tuple(text for _, text in book_blocks(source))
    except Diagnostic:
        return (source,)


def _source_files(row):
    spec = row.get("prediction") or {}
    yield from spec.get("sources", ())
    yield from spec.get("dependencies", ())


@dataclass(slots=True)
class Entry:
    number: int
    time: str
    title: str
    kind: str
    result: dict
    source: str
    files: tuple
    text: str = ""
    sheets: tuple = ()
    images: tuple = ()

    def label(self, t):
        kind = t(self.kind)
        return f"{self.title or kind}    ·    {self.time}    ·    {kind}   #{self.number}"

    def archive(self, t):
        return dict(time=self.time, title=self.title or t(self.kind), kind=t(self.kind),
                    source=self.source, files=self.files,
                    result=None if self.result.get("session_only") else self.result,
                    panels=tuple(row for row in self.result.get("blocks", ()) if self.result.get("session_only") and
                                 (row.get("figures") or row.get("plot_tables"))),
                    text=self.text, sheets=self.sheets, images=self.images)


class SessionLog:
    """Window lifetime history. Current calculation and selected history are separate."""
    def __init__(self, work):
        self.work = work
        self.menu = work.ui["报告选择"]
        self.entries = []
        self.index = 0
        self.times = {}
        self.snapshot = self.active = None
        self.sources = {}
        self._python = {}
        self._active_label = None
        self._labels = []

    def freeze_files(self, preview):
        """Retain only code covered by the user's explicit approval and verified digest."""
        cache = {}
        for row in preview.get("blocks", ()):
            if row.get("status") != "ready":
                continue
            for item in _source_files(row):
                filename = item.get("filename")
                if not filename or filename == "<inline>":
                    continue
                key = filename, item["sha256"]
                if key in self._python:
                    continue
                _, _, code, _, digest = _read_source_file(filename, None, Span(), cache)
                if digest != key[1]:
                    raise Diagnostic("E041", detail="python_source_changed")
                self._python[key] = code
        log.info("session approved sources=%d", len(cache))

    def files_for(self, row):
        files = {}
        for item in _source_files(row):
            k = item.get("filename"), item.get("sha256")
            if k in self._python:
                files[k] = (Path(k[0]).name, self._python[k])
        return tuple(files.values())

    def selected_entry(self):
        return self.entries[self.index - 1] if 0 < self.index <= len(self.entries) else None

    def selection_key(self):
        entry = self.selected_entry()
        return entry.number if entry else 0

    def selected(self):
        entry = self.selected_entry()
        return entry.result if entry else self.active

    def _add(self, title, kind, result, source, files=(), *, text="", sheets=(), images=()):
        entry = Entry(len(self.entries)+1, datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                      title, kind, result, source, files, text, tuple(sheets), tuple(images))
        self.entries.insert(0, entry)
        self.sources[id(result)] = source
        return entry

    def _publish(self, current, source=""):
        previous = self.active
        if previous is not None:
            self.sources.pop(id(previous), None)
        self.active = current
        if current is not None:
            self.sources[id(current)] = source
        self.index = 0
        self._active_label = None

    def clear_current(self):
        # A declaration-only F9 result has no Workbench.result to clear.
        self.snapshot = None
        self.times = {}
        self._publish(None)
        self.translate()

    def update(self, times=None, *, record=True):
        from .postprocess import decorated
        result = self.work.result
        if self.snapshot is result and times is None:
            return
        self.times = times or {}
        self.snapshot = result
        payload = self.work.requested or {}
        self._publish(decorated(result, payload, self.times), payload.get("source", ""))
        if record and result and result.get("action") == "run" and result.get("blocks"):
            self.add_run(self.active, payload, active=True)
        else:
            self.translate()

    def add_run(self, result, payload, *, active=False, kind=None, refresh=True, files=(), text=""):
        started = perf_counter()
        parts = _question_parts(payload)
        extra_text = text
        kind = kind or {"once":"pred_once", "step":"pred_step"}.get(payload.get("probe"), "run")
        # Keep every finished question in a multi-question request accessible.
        for row in result["blocks"]:
            idx = row["index"]
            text = parts[idx-1] if 0 < idx <= len(parts) else payload.get("source","")
            title = row.get("title") or (text.strip().split("\n")[0] if text.strip() else "")
            frozen = dict(result, blocks=[_isolated(row)], fe=row.get("fe", 0))
            if len(result["blocks"]) > 1:
                for field in ("status", "reason", "analysis_count", "rhs_count"):
                    if field in row:
                        frozen[field] = row[field]
            entry = self._add(title, kind, frozen, text, (*self.files_for(row), *files), text=extra_text)
            if not active and self.index:
                self.index += 1
            # Single-result export validates the *unmodified* original hash before slicing.
            self.sources[id(frozen)] = payload.get("source","")
            if active and len(result["blocks"]) == 1:
                self._active_label = entry
        if refresh:
            self.translate()
        log.info("session stored blocks=%d entries=%d elapsed=%.4f",
                 len(result["blocks"]), len(self.entries), perf_counter()-started)

    def statement(self, row, source, kind, command, *, answer="", variables=None, details=None,
                  value=None, focus="", solved=False):
        """Store a separate event, without charging FE or mutating a previous result."""
        w = self.work
        from .postprocess import variable_notes
        stored = _isolated(row)
        stored["variable_notes"] = variable_notes(source)
        stored.update(session_variables=dict(variables or {}), session_details=dict(details or {}))
        if value is not None:
            stored["session_answer"] = value
        stored["session_notice"] = (kind, answer or command.strip())
        if focus:
            stored["session_focus"] = focus
        if solved:
            # Link measured results to their verified input. The retyped F9 line is separate.
            base = w.result
            current = dict(base, blocks=[stored], fe=stored.get("fe",0))
            original = (w.requested or {}).get("source","")
        else:
            stored["session_only"] = True
            current = dict(action="statement", blocks=[stored], session_only=True)
            original = source
        title = stored.get("title") or command.strip().split("\n")[0]
        self.snapshot = w.result
        self._publish(current, original)
        frozen = dict(current, blocks=[_isolated(stored)])
        self._active_label = self._add(title, kind, frozen, source, self.files_for(stored),
                                       text=answer or command)
        self.sources[id(frozen)] = original
        self.translate()
        w.helping = False
        w.render()
        w.set_busy(False)
        log.info("session statement block=%d kind=%s entries=%d", row["index"], kind, len(self.entries))

    def auxiliary(self, *, title, kind, source, text, sheets=(), images=(), row=None, files=()):
        """Subwindows can publish a completed calculation without replacing active work."""
        if self.work._closing:
            return
        item = {"index": 1, "title": title, **(row or {}), "session_only": True, "session_notice": (kind, text)}
        result = dict(action="statement", blocks=[item], session_only=True)
        if self.index:
            self.index += 1
        self._add(title, kind, result, source, tuple(files), text=text, sheets=sheets, images=images)
        self.translate()
        self.work.commands.sync()
        if not self.work.busy:
            self.work.set_busy(False)
        log.info("session child result kind=%s entries=%d", kind, len(self.entries))

    def translate(self):
        t = self.work.t
        active = self._active_label
        values = [t("current") + (f"   ·   {active.label(t)}" if active else "")]
        values.extend(e.label(t) for e in self.entries)
        self._labels = values
        self.menu.set_items(values, silent=True)
        self.menu.set_selected_indices([self.index], silent=True)
        if getattr(self.menu, "tk", None):
            face = tkfont.Font(root=self.menu, font=self.menu.cget("font"))
            width = max((face.measure(v) for v in values), default=0) + 68
            self.menu.configure(dropdown_width=min(max(self.menu.winfo_width(), width),
                                                   self.menu.winfo_screenwidth()-32))
            self._hint()

    def _hint(self):
        if hasattr(self.work, "hints") and 0 <= self.index < len(self._labels):
            self.work.hints.messages[self.menu] = self._labels[self.index] + "\n" + self.work.t("history_hint")

    def show(self, index=None):
        if self.work.busy:
            return
        index = self.menu.current() if index is None else index
        if not 0 <= index <= len(self.entries):
            return
        self.index = index
        self.menu.set_selected_indices([index], silent=True)
        self.work.helping = False
        self._hint()
        self.work.render()
        self.work.set_busy(False)
        log.info("result selection index=%d", index)

    def records(self):
        return tuple(e.archive(self.work.t) for e in reversed(self.entries))
