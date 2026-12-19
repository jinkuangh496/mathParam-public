"""In-place literal find cycling for read-only child-panel help and preview text."""
from functools import partial
from time import perf_counter
from tkinter import simpledialog

from .logging_api import get_logger
from .search_editor import Matches

log = get_logger(__name__)


class PanelFind:
    """Bind Ctrl+F, F3 and Shift+F3 to one read-only text widget only."""

    _shortcuts = (
        ("<Control-f>", "_prompt"),
        ("<F3>", "_forward"),
        ("<Shift-F3>", "_backward"),
    )

    def __init__(self, panel, widget):
        self.panel = panel
        self.widget = widget
        self.query = ""
        self.matches = None
        self._text = None
        self._index = None
        self._bindings = []
        for sequence, action in self._shortcuts:
            binding = widget.bind(
                sequence, partial(self._key, getattr(self, action)), add="+",
            )
            self._bindings.append((sequence, binding))
        log.debug("panel find attached panel=%s", type(panel).__name__)

    @property
    def count(self):
        return len(self.matches) if self.matches is not None else 0

    @property
    def index(self):
        return self._index

    def close(self):
        for sequence, binding in self._bindings:
            if binding:
                try:
                    self.widget.unbind(sequence, binding)
                except Exception:
                    log.debug("panel find detach failed panel=%s sequence=%s",
                              type(self.panel).__name__, sequence)
        self._bindings.clear()
        log.debug("panel find detached panel=%s", type(self.panel).__name__)

    def _key(self, handler, event=None):
        started = perf_counter()
        action = getattr(handler, "__name__", "find")
        log.debug("panel find shortcut start panel=%s action=%s",
                  type(self.panel).__name__, action)
        try:
            handler()
        except Exception:
            log.exception("panel find shortcut failed panel=%s action=%s",
                          type(self.panel).__name__, action)
        finally:
            log.debug("panel find shortcut end panel=%s action=%s elapsed=%.6f",
                      type(self.panel).__name__, action, perf_counter() - started)
        return "break"

    def _read(self):
        return self.widget.get("1.0", "end-1c")

    def _cursor(self):
        try:
            return len(self.widget.get("1.0", "insert"))
        except Exception:
            return 0

    def _scan(self, *, force=False):
        text = self._read()
        if not self.query:
            self.matches = None
            self._text = text
            self._index = None
            return None
        if force or self.matches is None or text != self._text:
            self.matches = Matches(text, self.query)
            self._text = text
            self._index = None
            log.debug("panel find scan panel=%s chars=%d matches=%d",
                      type(self.panel).__name__, len(text), len(self.matches))
        return self.matches

    def _show(self):
        if self.matches is None:
            return
        if self.matches and self._index is not None:
            value = f'{self.panel.t("search_find")}    {self._index + 1} / {len(self.matches)}'
        else:
            value = self.panel.t("search_none")
        try:
            self.panel.status.configure(text=value)
        except Exception:
            log.exception("panel find status update failed panel=%s", type(self.panel).__name__)

    def _clear_selection(self):
        self.widget.tag_remove("sel", "1.0", "end")

    def _select(self, index):
        hit = self.matches
        self._index = index
        first, last = map(hit.position, hit.span(index))
        self.widget.tag_remove("sel", "1.0", "end")
        self.widget.tag_add("sel", first, last)
        self.widget.mark_set("insert", first)
        self.widget.see(first)
        if last != first:
            self.widget.see(last)
        raise_tag = getattr(self.widget, "tag_raise", None)
        if callable(raise_tag):
            raise_tag("sel")
        self._show()
        log.debug("panel find selected panel=%s index=%d total=%d",
                  type(self.panel).__name__, index + 1, len(hit))

    def _focus_target(self):
        try:
            self.widget.focus_set()
        except Exception:
            log.debug("panel find focus restore failed panel=%s", type(self.panel).__name__)

    def _prompt(self, backwards=False):
        started = perf_counter()
        query = simpledialog.askstring(
            self.panel.t("search_find"),
            self.panel.t("search_hint"),
            initialvalue=self.query,
            parent=self.panel.form.root,
        )
        self._focus_target()
        if query is None:
            log.debug("panel find prompt cancelled panel=%s elapsed=%.6f",
                      type(self.panel).__name__, perf_counter() - started)
            return False
        query = str(query)
        if not query:
            self.query = ""
            self.matches = None
            self._text = None
            self._index = None
            self._clear_selection()
            log.debug("panel find cleared panel=%s", type(self.panel).__name__)
            return False
        self.query = query
        self.matches = None
        self._text = None
        self._index = None
        hit = self._scan()
        if not hit:
            self._clear_selection()
            self._show()
            log.debug("panel find no matches panel=%s query_length=%d elapsed=%.6f",
                      type(self.panel).__name__, len(query), perf_counter() - started)
            return False
        self._select(len(hit) - 1 if backwards else 0)
        log.debug("panel find prompt complete panel=%s matches=%d elapsed=%.6f",
                  type(self.panel).__name__, len(hit), perf_counter() - started)
        return True

    def _step(self, backwards):
        if not self.query:
            return self._prompt(backwards)
        hit = self._scan()
        if not hit:
            self._clear_selection()
            self._show()
            return False
        if self._index is None:
            index = hit.locate(self._cursor(), backwards)
        else:
            index = (self._index + (-1 if backwards else 1)) % len(hit)
        self._select(index)
        return True

    def _forward(self):
        return self._step(False)

    def _backward(self):
        return self._step(True)
