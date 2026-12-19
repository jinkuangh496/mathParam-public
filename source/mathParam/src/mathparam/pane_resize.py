"""Live, DPI-aware resizing for the two existing workbench paned windows."""
from dataclasses import dataclass
from time import perf_counter
import tkinter as tk

from .logging_api import get_logger

log = get_logger(__name__)

# Name, first pane's initial share in percent, logical content minima.
_PANES = (("主分栏", 53, 260, 260), ("结果分栏", 55, 100, 140))


def _bounds(space, limits):
    """Allow both sides to shrink when their nominal minima no longer fit."""
    first, last = limits
    shortage = first + last - space
    if shortage > 0:
        # Relax the minima gradually. Keep a visible, draggable split even
        # when a small window cannot accommodate either requested minimum.
        floor = min(space // 2, max(1, space // 5))
        first = max(floor, first - shortage)
        last = max(floor, last - shortage)
    return first, space - last


@dataclass
class _Drag:
    offset: int
    start: int
    position: int
    focus: str
    since: float


class _Pane:
    def __init__(self, pane, name, percent, limits, thickness):
        self.pane = pane
        self.name = name
        self.limits = limits
        self.thickness = thickness
        self.horizontal = str(pane.cget("orient")) == "horizontal"
        self.arrow = "sb_h_double_arrow" if self.horizontal else "sb_v_double_arrow"
        self.cursor = pane.cget("cursor")
        self.hovering = False
        self.drag = None
        self.pending = None
        self.extent = 0
        self.share = percent / 100
        pane.pane(0, weight=percent)
        pane.pane(1, weight=100 - percent)

        # Tk uses a sublayout named after the *divider*, perpendicular to
        # the pane orientation. Keep the theme and every other sash untouched.
        base = pane.cget("style") or ("Horizontal" if self.horizontal else "Vertical") + ".TPanedwindow"
        self.style = f"MathParamSplit{thickness}.{base}"
        self.sash = self.style + (".Vertical.Sash" if self.horizontal else ".Horizontal.Sash")
        self.theme = None
        self._theme()

        # Widget bindings precede the runtime's deferred preview and Tk's
        # class bindings. Only these two widgets commit positions live.
        for sequence, callback in (
            ("<Configure>", self._configure), ("<Map>", self._configure),
            ("<<ThemeChanged>>", self._theme),
            ("<Enter>", self._hover), ("<Motion>", self._hover),
            ("<Leave>", self._leave), ("<<EnteredChild>>", self._leave),
            ("<ButtonPress-1>", self._press), ("<B1-Motion>", self._move),
            ("<ButtonRelease-1>", self._release), ("<Escape>", self._cancel),
            ("<ButtonPress-3>", self._cancel), ("<FocusOut>", self._cancel),
            ("<Unmap>", self._unmap), ("<Destroy>", self._destroy),
        ):
            pane.bind(sequence, callback, add="+")
        self._configure()

    def _theme(self, event=None):
        pane = self.pane
        style = ("ttk::style", "configure", self.sash, "-sashthickness")
        # A style write itself queues <<ThemeChanged>> throughout the app.
        changed = str(pane.tk.call(*style)) != str(self.thickness)
        if changed:
            pane.tk.call(*style, self.thickness)
        theme = pane.tk.call("ttk::style", "theme", "use")
        if changed or theme != self.theme or str(pane.cget("style")) != self.style:
            # The new theme may have measured its default sash already.
            # Reattach the style so Tk recalculates the sublayout now.
            self.theme = theme
            pane.tk.call(pane._w, "configure", "-style", self.style)
            self.extent = 0
            self._configure()

    def _configure(self, event=None):
        pane = self.pane
        extent = pane.winfo_width() if self.horizontal else pane.winfo_height()
        if self.extent == extent and (event is None or event.type != tk.EventType.Map):
            return  # The other sash often changes only our cross-axis size.
        self.extent = extent
        if extent > 1 and self.pending is None:
            self.pending = pane.after_idle(self._layout)

    def _layout(self):
        self.pending = None
        if self.extent <= 1 or not self.pane.winfo_ismapped():
            return
        if self.drag is None:
            self._place(round(self.share * self.space))
        else:
            self.drag.position = self._place(self.drag.position)

    @property
    def space(self):
        return max(0, self.extent - self.thickness)

    def _place(self, requested):
        low, high = _bounds(self.space, self.limits)
        position = max(low, min(high, requested))
        if position != self.pane.sashpos(0):
            return self.pane.sashpos(0, position)
        return position

    def _axis(self, event):
        return event.x if self.horizontal else event.y

    def _hit(self, event):
        pane = self.pane
        # ttk identify can include the first pixel of the next child.
        return (0 <= event.x < pane.winfo_width() and 0 <= event.y < pane.winfo_height()
                and str(pane.identify(event.x, event.y)) == "0"
                and 0 <= self._axis(event) - pane.sashpos(0) < self.thickness
                and not pane.instate(("disabled",)))

    def _cursor(self, active):
        if self.hovering != active:
            self.pane.configure(cursor=self.arrow if active else self.cursor)
            self.hovering = active

    def _hover(self, event):
        self._cursor(self.drag is not None or self._hit(event))
        return "break"

    def _leave(self, event):
        self._cursor(self.drag is not None)
        return "break"

    def _press(self, event):
        if self.drag is not None:
            self._cancel()
        if not self._hit(event):
            self._cursor(False)
            return "break"
        pane = self.pane
        position = pane.sashpos(0)
        # -lastfor is local to this toplevel, even while another window
        # is active. Never take focus from another application or dialog.
        focus = str(pane.tk.call("focus", "-lastfor", pane))
        self.drag = _Drag(self._axis(event) - position, position, position, focus, perf_counter())
        # Keep Tk's automatic button grab. A second grab_set would redirect
        # motion into the child panes on Windows. Focus allows Escape to cancel.
        pane.focus_set()
        self._cursor(True)
        log.debug("pane drag started pane=%s position=%d", self.name, position)
        return "break"

    def _move(self, event):
        drag = self.drag
        if drag is not None:
            position = self._axis(event) - drag.offset
            if position != drag.position:
                drag.position = self._place(position)
        return "break"

    def _release(self, event):
        if self.drag is None:
            self._place(self.pane.sashpos(0))
        else:
            self._move(event)
            self._finish(True)
        return self._hover(event)

    def _finish(self, commit):
        drag, self.drag = self.drag, None
        if drag is None:
            return
        if commit:
            if self.space and drag.position != drag.start:
                self.share = drag.position / self.space
        else:
            self._place(drag.start)
            self._cursor(False)
        pane = self.pane
        if (drag.focus and str(pane.tk.call("focus", "-lastfor", pane)) == pane._w
                and pane.tk.call("winfo", "exists", drag.focus)):
            pane.tk.call("focus", drag.focus)
        log.debug("pane drag finished pane=%s commit=%s position=%d elapsed=%.4f",
                  self.name, commit, drag.position, perf_counter() - drag.since)

    def _cancel(self, event=None):
        if self.drag is not None:
            self._finish(False)
            return "break"

    def _unmap(self, event):
        self._cancel()
        self._cursor(False)
        self.extent = 0
        self._cancel_layout()

    def _cancel_layout(self):
        if self.pending is not None:
            self.pane.after_cancel(self.pending)
            self.pending = None

    def _destroy(self, event):
        self.drag = None
        self._cancel_layout()


def install(work):
    """Attach once per widget and keep the workbench's DPI-scaled limits API."""
    started = perf_counter()
    scale = work.form.root.winfo_fpixels("1i") / 96.0
    thickness = max(1, round(12 * scale))
    work._pane_limits = {}
    try:
        for name, percent, first, last in _PANES:
            pane = work.ui.get(name)
            if pane is None:
                continue
            controller = getattr(pane, "_mathparam_resize", None)
            if controller is None:
                limits = max(1, round(first * scale)), max(1, round(last * scale))
                controller = _Pane(pane, name, percent, limits, thickness)
                pane._mathparam_resize = controller
            work._pane_limits[name] = controller.limits
    except tk.TclError:
        log.exception("pane setup failed pane=%s elapsed=%.4f", name, perf_counter() - started)
        raise
    log.info("native panes ready count=%d sash=%d elapsed=%.4f",
             len(work._pane_limits), thickness, perf_counter() - started)
