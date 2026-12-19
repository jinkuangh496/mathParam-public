"""Apply plotView to a recorded result's controller and return savePlot PNG/TSV bytes."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePath
from time import perf_counter
from types import SimpleNamespace

from . import plot_surface
from .logging_api import get_logger
from .model import Diagnostic, Span
from .plot_data import PlotIssue
from .plot_geometry import Box

log = get_logger(__name__)

_SETTINGS = {
    "panel": "panel", "mode": "mode", "xcolumn": "x_column", "ycolumn": "y_column",
    "xscale": "x_scale", "yscale": "y_scale", "legend": "legend", "grid": "grid", "tool": "tool",
}
_ACTIONS = ("zoom_in", "zoom_out", "back", "forward", "home", "reset_legend",
            "clear_selection", "legend", "grid")
_METADATA = {"kind", "title", "line", "column", "end_line", "end_column"}
_VIEW_FIELDS = _METADATA | _SETTINGS.keys() | {
    "pan", "select", "actions", "zoom", "legendposition", "legendstart", "additive",
}
_SAVE_FIELDS = {".png": _METADATA | {"width", "height"}, ".tsv": _METADATA | {"selected"}}
_COLORS = SimpleNamespace(bg="#ffffff", fg="#172033", primary="#265bd1", success="#0c866f",
                          secondary="#536175", border="#dce2eb", warning="#905916")


def _span(spec):
    def location(field, default):
        value = spec.get(field)
        return value if type(value) is int and value > 0 else default

    line, column = location("line", 1), location("column", 1)
    return Span(line, column, location("end_line", line), location("end_column", column))


def _vector(value, length, minimum):
    if (not isinstance(value, (tuple, list)) or len(value) != length or
            any(type(v) not in (int, float) or not minimum <= v <= 1 for v in value)):
        raise PlotIssue("plot_unavailable_mode")
    return value


def _rectangle(value):
    x0, y0, x1, y1 = _vector(value, 4, 0)
    if x0 == x1 or y0 == y1:
        raise PlotIssue("plot_unavailable_mode")
    # Projection.select allows half a device pixel at each edge. Use a fixed
    # virtual grid so that tolerance is at float precision, independent of DPI.
    size = 2.0**52
    area = Box(min(x0, x1)*size, (1-max(y0, y1))*size,
               max(x0, x1)*size, (1-min(y0, y1))*size)
    return Box(0, 0, size, size), area


def apply_plot_views(controller, commands):
    """Keep later declarations usable in the UI and report the first failure once."""
    if not isinstance(commands, (list, tuple)):
        return None
    first = None
    for spec in commands:
        if not isinstance(spec, dict) or spec.get("kind") != "plotview":
            continue
        try:
            _apply_plot_view(controller, spec)
        except PlotIssue as exc:
            span = _span(spec)
            log.warning("plotView refused line=%d column=%d key=%s", span.line, span.column, exc.key)
            if first is None:
                first = Diagnostic("E028", span, exc.key)
    return first


def _apply_plot_view(controller, spec):
    """Run one declaration without a redraw or a clipboard/file side effect."""
    started = perf_counter()
    actions = spec.get("actions", ())
    if (spec.keys() - _VIEW_FIELDS or not isinstance(actions, (tuple, list))
            or any(a not in _ACTIONS for a in actions)
            or any(k in spec and type(spec[k]) is not bool for k in ("grid", "legend"))):
        raise PlotIssue("plot_unavailable_mode")
    pan = _vector(spec["pan"], 2, -1) if "pan" in spec else None
    rectangle = _rectangle(spec["select"]) if "select" in spec else None
    crop = _rectangle(spec["zoom"]) if "zoom" in spec else None
    if not controller._panels():
        raise PlotIssue("plot_no_data")
    for field, action in _SETTINGS.items():
        if field in spec:
            controller._change(action, spec[field])
    view = controller._view
    if not controller._has_plot(view):
        raise PlotIssue("plot_no_data")
    if "legendposition" in spec:
        view.legend_offset = tuple(_vector(spec["legendposition"], 2, 0))
    if "legendstart" in spec:
        view.legend_start = spec["legendstart"] - 1
    if crop:
        view.history.push(view.window.crop(*crop))
    if pan:
        dx, dy = pan
        # Window.pan accepts device deltas (positive down).
        view.history.push(view.window.pan(dx, -dy))
    if rectangle:
        box, area = rectangle
        controller._select_area(view, box, view.window, area, spec.get("additive", False))
    for action in actions:
        if controller._change(action, None) is False:
            raise PlotIssue("plot_unavailable_mode")
    log.info("plotView applied line=%d panel=%d actions=%d elapsed=%.4fs",
             _span(spec).line, controller._active+1, len(actions), perf_counter()-started)


@dataclass(frozen=True)
class _Viewport:
    """The layout engine needs only dimensions and DPI to record a Scene."""

    width: int
    height: int

    def winfo_width(self):
        return self.width

    def winfo_height(self):
        return self.height

    def winfo_fpixels(self, unit):
        return 96


def view_state(row, language):
    """Resolve the same panel and selection for non-interactive hosts, without rasterizing."""
    from .chart import PlotController
    controller = PlotController(None, language, "Microsoft YaHei UI", _COLORS)
    try:
        controller.set_result(row)
        if controller.last_diagnostic:
            raise controller.last_diagnostic
        state = controller.state()
        return {k: state[k] for k in ("panel", "panels", "mode", "tool", "x_scale", "y_scale",
                                       "x_column", "y_column", "grid", "legend", "view",
                                       "selected_count", "can_back", "can_forward") if k in state}
    finally:
        controller.close()


def export_plot(row, language, spec) -> bytes:
    """Replay the row's view once using the live plot engine, without Tk or file I/O."""
    from .chart import PlotController

    started = perf_counter()
    span = _span(spec)
    title = spec.get("title")
    suffix = PurePath(title).suffix.lower() if isinstance(title, str) else ""
    selected = spec.get("selected", False)
    width, height = spec.get("width", 1200), spec.get("height", 800)
    log.info("savePlot start line=%d", span.line)
    controller = PlotController(None, language, "Microsoft YaHei UI", _COLORS)
    try:
        if suffix not in _SAVE_FIELDS or type(selected) is not bool or spec.keys() - _SAVE_FIELDS[suffix]:
            raise PlotIssue("plot_unavailable_mode")
        if (type(width) is not int or type(height) is not int or
                not 155 <= width <= 8192 or not 85 <= height <= 8192 or width*height > 16_000_000):
            raise PlotIssue("plot_export_limit")
        controller.set_result(row)
        if controller.last_diagnostic:
            raise controller.last_diagnostic
        if suffix == ".tsv":
            text = controller.tsv(selected)
            if not text:
                raise PlotIssue(controller.last_error or "plot_no_data")
            data = text.encode("utf-8-sig")
        else:
            controller._render(_Viewport(width, height))
            data = plot_surface.encoded(controller._export_scene())
    except PlotIssue as exc:
        log.warning("savePlot refused line=%d key=%s", span.line, exc.key)
        raise Diagnostic("E028", span, exc.key) from exc
    except (OSError, ValueError, ImportError, OverflowError) as exc:
        log.exception("savePlot failed line=%d", span.line)
        raise Diagnostic("E028", span, "plot_image_error") from exc
    finally:
        controller.close()
    log.info("savePlot complete format=%s bytes=%d elapsed=%.4fs",
             suffix, len(data), perf_counter()-started)
    return data
