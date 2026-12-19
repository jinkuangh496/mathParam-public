"""Render one recorded result and its plotView declarations on a Canvas or off screen."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import figure_render, plot_surface, prediction_views
from .logging_api import get_logger
from .model import Diagnostic
from .plot_commands import apply_plot_views
from .plot_data import MODES, SCALES, TOOLS, PlotIssue, build_curves, make_panels, scan_pairs
from .plot_geometry import Box, History, Projection, Window, _fraction, _limits
from .plot_render import Frame, render
from .report import number

__all__ = ["PlotController", "paint", "MODES", "SCALES", "TOOLS"]
log = get_logger(__name__)


def _row_figures(row):
    """Return a non-empty figures payload while leaving every legacy result on its old path."""
    if not isinstance(row, dict) or row.get("diagnostic"):
        return None
    figures = row.get("figures")
    return figures if isinstance(figures, (list, tuple)) and figures else None


def _scan(row):
    """Legacy preview projection. The controller retains all recorded rows instead."""
    pairs = [entry for entry in scan_pairs(row) if entry[1] is not None and entry[2] is not None]
    if not pairs:
        return None
    subset = pairs[::max(1, (len(pairs)+1999)//2000)]
    return dict(x=[p[1] for p in subset], observed=[p[2] for p in subset], x_name=pairs[0][3],
                y_name=pairs[0][4], indices=[])


class _View:
    def __init__(self, panel):
        self.panel = panel
        self.mode = "point_line"
        self.x_column, self.y_column = panel.initial_x, 0
        self.x_scale = self.y_scale = "auto"
        self.legend_offset = None
        self.legend_start = 0
        self.grid = self.legend = True
        self.history = History()
        self.preview = None
        self.selection = {}
        self._projection = None

    @property
    def window(self):
        return self.preview or self.history.current

    @property
    def selected_count(self):
        return sum(int(mask.sum()) for mask in self.selection.values())

    @property
    def projection(self):
        if self._projection is None:
            self._projection = Projection.build(self.panel, self.mode, self.x_column, self.y_column,
                                                self.x_scale, self.y_scale)
        return self._projection

    @property
    def curves(self):
        if self._projection is not None:
            return self._projection.curves
        return build_curves(self.panel, self.mode, self.x_column, self.y_column)

    def configure(self, field, value):
        if field == "mode":
            if value not in MODES:
                raise PlotIssue("plot_unavailable_mode")
        elif field in ("x_scale", "y_scale"):
            if value not in SCALES:
                raise PlotIssue("plot_invalid_scale")
        else:
            upper = min(len(src.columns) for src, _ in self.panel.members)
            if type(value) is not int or not 0 <= value <= upper:
                raise PlotIssue("plot_invalid_column")
        if getattr(self, field) == value:
            return
        settings = {key: getattr(self, key)
                    for key in ("mode", "x_column", "y_column", "x_scale", "y_scale")}
        settings[field] = value
        candidate = Projection.build(self.panel, **settings)
        if not candidate.layers:
            raise PlotIssue("plot_unavailable_mode" if field == "mode" else "plot_invalid_column")
        # Prepare first so invalid axes leave the old chart and navigation intact.
        setattr(self, field, value)
        self.legend_start = 0
        self._projection = candidate
        self.history = History()
        self.preview = None
        keep = {}
        for layer in candidate.layers:
            key = layer.curve.key
            if key in self.selection:
                if key in keep:
                    keep[key] |= layer.valid & self.selection[key]
                else:
                    keep[key] = layer.valid & self.selection[key]
        self.selection = {key: mask for key, mask in keep.items() if mask.any()}


@dataclass(slots=True)
class _Gesture:
    frame: Frame
    action: str
    x: float
    y: float
    window: Window
    offset: tuple[float, float] | None
    additive: bool


class PlotController:
    """One controller per Canvas, or None for off-screen use. Never edit the SDK record."""

    def __init__(self, canvas, lang, family, colors, *, on_change=None, on_error=None, on_menu=None):
        self.canvas = canvas
        self.lang, self.family, self.colors = lang, family, colors
        self.on_change, self.on_error, self.on_menu = on_change, on_error, on_menu
        self._row = None
        self._preview = None
        self.hint_policy = None
        self._views = []
        self._figure_views = []
        self._figure_source = False
        self._scene = None
        self._frames = {}
        self._active = 0
        self._tool = "pan"
        self._drag = None
        self._timer = None
        self._hover_timer = self._pointer = None
        self._bindings = []
        self._closed = self._notifying = False
        self._invalid = self.last_error = self.last_diagnostic = None
        self._tk_errors = ()
        if canvas is not None:
            from tkinter import TclError
            self._tk_errors = (TclError,)
            self._bind()

    def _bind(self):
        for sequence, fn in (
            ("<ButtonPress-1>", self._press), ("<B1-Motion>", self._motion),
            ("<ButtonRelease-1>", self._release), ("<Button-3>", self._menu),
            ("<MouseWheel>", self._wheel), ("<Button-4>", self._wheel), ("<Button-5>", self._wheel),
            ("<Double-Button-1>", self._double), ("<Motion>", self._hover), ("<Leave>", self._leave),
            ("<Configure>", self._resize), ("<Escape>", self._escape),
            ("<Home>", lambda e: self._key("home")), ("<Alt-Left>", lambda e: self._key("back")),
            ("<Alt-Right>", lambda e: self._key("forward")), ("<Control-c>", self._copy_key),
            ("<Prior>", lambda e: self._cycle(-1)), ("<Next>", lambda e: self._cycle(1)),
        ):
            token = self.canvas.bind(sequence, fn, add="+")
            if token:
                self._bindings.append((sequence, token))

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._cancel_timer()
        self._cancel_hover()
        for sequence, token in self._bindings:
            try:
                self.canvas.unbind(sequence, token)
            except self._tk_errors:
                pass  # The hosting form may already have destroyed its Canvas.
        self._bindings.clear()
        self._views.clear()
        self._figure_views.clear()
        self._frames.clear()
        self._scene = self._row = self._drag = None

    def _t(self, key):
        return prediction_views.text(self.lang, key)

    def _notify(self):
        if self.on_change and not self._notifying and not self._closed:
            self._notifying = True
            try:
                self.on_change()
            finally:
                self._notifying = False

    def _error(self, key):
        self.last_error = key
        if self.on_error:
            self.on_error(key)
        return False

    @property
    def _view(self):
        views = self._figure_views if self._figure_source else self._views
        return views[self._active] if views else None

    def _panels(self):
        return self._figure_views if self._figure_source else self._views

    def _panel_at(self, index):
        views = self._panels()
        return views[index] if 0 <= index < len(views) else None

    def _has_plot(self, view):
        if view is None:
            return False
        if self._figure_source:
            return view.has_data
        return bool(view.projection.layers)

    def set_result(self, row, *, lang=None, family=None, colors=None, preview=None):
        """Display a block or the first usable block in a response. Repaints preserve view state."""
        if self._closed:
            return
        if row and "blocks" in row:
            row = next((b for b in row["blocks"] if not b.get("diagnostic")), None)
        changed = row is not self._row
        self.lang = self.lang if lang is None else lang
        self.family = self.family if family is None else family
        self.colors = self.colors if colors is None else colors
        if changed:
            self._row = row
            self._preview = None
            if preview:
                from .session_panels import Preview
                self._preview = Preview(preview)
            self._active = 0
            self._drag = None
            self._invalid = self.last_error = self.last_diagnostic = None
            figures = _row_figures(row)
            self._figure_source = figures is not None
            self._views = []
            self._figure_views = []
            if self._figure_source:
                self._figure_views = list(figure_render.normalize_figures(figures))
                if not self._figure_views:
                    self._invalid = self.last_error = "plot_no_data"
                    log.warning("figure projection refused key=plot_no_data")
                else:
                    log.info("figure projection prepared panels=%d", len(self._figure_views))
            else:
                try:
                    self._views = [_View(p) for p in make_panels(row)]
                except PlotIssue as exc:
                    self._invalid = self.last_error = exc.key
                    log.warning("plot projection refused key=%s", exc.key)
            if row and not row.get("diagnostic"):
                self.last_diagnostic = apply_plot_views(self, row.get("presentation"))
                if self.last_diagnostic:
                    self._error(self.last_diagnostic.detail)
        self.redraw()
        if changed:
            self._notify()

    def redraw(self):
        if self._closed or self.canvas is None:
            return
        self._cancel_timer()
        self._cancel_hover()
        self._draw(self.canvas)

    def _render(self, canvas):
        if self._preview:
            self._scene, self._frames = self._preview, {}
        elif self._figure_source:
            self._scene, self._frames = figure_render.render(
                canvas, self._figure_views, self._active,
                self.family, self.colors, self._t, self._invalid,
            )
        else:
            self._scene, self._frames = render(canvas, self._views, self._active, self._row,
                                               self.family, self.colors, self._t, self._invalid)

    def _draw(self, canvas):
        self._render(canvas)
        if self._scene is not None:
            self._scene.draw(canvas)
        else:
            canvas.delete("series")

    def _cancel_timer(self):
        if self._timer is not None:
            try:
                self.canvas.after_cancel(self._timer)
            except self._tk_errors:
                pass
            self._timer = None

    def _schedule(self):
        if self._closed or self._timer is not None:
            return
        if not hasattr(self.canvas, "after"):
            self.redraw()
            return

        def draw():
            self._timer = None
            self.redraw()

        self._timer = self.canvas.after(16, draw)

    def _resize(self, event):
        self._cancel_drag()
        self._schedule()

    def state(self):
        """A detached, menu-friendly description of the active panel and command availability."""
        if self._figure_source:
            return self._figure_state()
        view = self._view
        projection = view.projection if view else None
        frame = self._frames.get(self._active)
        mode = view.mode if view else "point_line"
        count = sum(v.selected_count for v in self._views)
        can_plot = bool(projection and projection.layers)
        comparison = bool(projection and any(curve.comparison for curve in projection.curves))
        responses = tuple(curve.response for curve in projection.curves if curve.response is not None) if view else ()
        has_predictions = any(np.any(r.active & np.isfinite(r.predictions)) for r in responses)
        has_residuals = any(np.any(r.active & np.isfinite(r.residuals)) for r in responses)
        has_trajectory = bool(projection and any(curve.kind == "trajectory" for curve in projection.curves))
        point = (self._row.get("point") or self._row.get("best_candidate")) if self._row else None
        window = view.window if view else Window()
        return dict(mode=mode, tool=self._tool,
                    x_scale=view.x_scale if view else "auto", y_scale=view.y_scale if view else "auto",
                    effective_x=projection.x_axis.scale if can_plot else None,
                    effective_y=projection.y_axis.scale if can_plot else None,
                    x_column=view.x_column if view else 0, y_column=view.y_column if view else 0,
                    x_columns=view.panel.options("x", comparison, self._t) if view else [],
                    y_columns=view.panel.options("y", comparison, self._t) if view else [],
                    panel=self._active+1 if view else 0, panels=len(self._views),
                    panel_names=[v.panel.title(self._t) for v in self._views],
                    visible_panels=[i+1 for i in self._frames],
                    plot_rect=frame.axes.xyxy() if frame else None,
                    legend_rect=frame.legend.xyxy() if frame and frame.legend else None,
                    view=(window.x0, window.x1, window.y0, window.y1),
                    grid=view.grid if view else True, legend=view.legend if view else True,
                    can_back=bool(view and view.history.can_back),
                    can_forward=bool(view and view.history.can_forward),
                    has_selection=bool(count), selected_count=count,
                    has_data=bool(self._views or (point and not self._invalid and not self._row.get("diagnostic"))),
                    has_predictions=has_predictions, has_residuals=has_residuals,
                    has_trajectory=has_trajectory, can_plot=can_plot,
                    can_export=bool(self._preview or self._scene and (can_plot or (not self._views and point
                                    and not self._invalid and not self._row.get("diagnostic")))),
                    last_error=self.last_error)

    def _figure_state(self):
        view = self._view
        frame = self._frames.get(self._active)
        figure = view.figure if view else None
        count = sum(item.selected_count for item in self._figure_views)
        window = view.window if view else Window()
        names = []
        for index, item in enumerate(self._figure_views):
            if item.figure.title:
                names.append(item.figure.title)
            else:
                names.append(f"{self._t('plot')} {index+1}" if len(self._figure_views) > 1
                             else self._t("plot"))
        can_plot = bool(view and view.has_data)
        can_export = bool(self._scene and any(item.has_data for item in self._figure_views))
        return dict(
            mode="figure", tool=self._tool,
            x_scale=figure.xscale if figure else "linear",
            y_scale=figure.yscale if figure else "linear",
            effective_x=figure.xscale if figure and view.x_axis else None,
            effective_y=figure.yscale if figure and view.y_axis else None,
            x_column=0, y_column=0, x_columns=[], y_columns=[],
            panel=self._active+1 if view else 0, panels=len(self._figure_views),
            panel_names=names, visible_panels=[i+1 for i in self._frames],
            plot_rect=frame.axes.xyxy() if frame else None,
            legend_rect=frame.legend.xyxy() if frame and frame.legend else None,
            view=(window.x0, window.x1, window.y0, window.y1),
            grid=view.grid if view else True,
            legend=view.legend_draggable if view else False,
            can_back=bool(view and view.history.can_back),
            can_forward=bool(view and view.history.can_forward),
            has_selection=bool(count), selected_count=count,
            has_data=any(item.has_data for item in self._figure_views),
            has_predictions=False, has_residuals=False, has_trajectory=False,
            can_plot=can_plot, can_export=can_export,
            last_error=self.last_error, figure_mode=True,
            supports=dict(mode=False, scales=False, columns=False, panels=True,
                          zoom=True, selection=True, grid=True, legend=True,
                          export=True, copy=True),
        )

    def _change(self, action, value):
        if action == "panel":
            if type(value) is not int or not 1 <= value <= len(self._panels()):
                raise PlotIssue("plot_invalid_column")
            self._active = value-1
            return
        if action == "tool":
            if value not in TOOLS:
                raise PlotIssue("plot_unavailable_mode")
            self._tool = value
            return
        view = self._view
        if not view:
            raise PlotIssue("plot_no_data")
        if self._figure_source:
            if action in ("mode", "x_scale", "y_scale", "x_column", "y_column"):
                raise PlotIssue("plot_unavailable_mode")
            if action in ("legend", "grid"):
                if value is not None and type(value) is not bool:
                    raise PlotIssue("plot_unavailable_mode")
                if action == "legend" and view.figure.legend == "none":
                    raise PlotIssue("plot_unavailable_mode")
                current = view.legend_draggable if action == "legend" else view.grid
                setting = (not current) if value is None else value
                if action == "legend":
                    view.legend_draggable = setting
                else:
                    view.grid = setting
            elif action == "reset_legend":
                view.legend_offset = None
                view.legend_start = 0
            elif action == "clear_selection":
                self._clear()
            elif action == "home":
                view.history.push(Window())
            elif action in ("zoom_in", "zoom_out"):
                view.history.push(view.window.zoom(.75 if action == "zoom_in" else 1/.75))
            elif action in ("back", "forward"):
                return view.history.go(-1 if action == "back" else 1)
            else:
                raise PlotIssue("plot_unavailable_mode")
            return
        if action in ("mode", "x_scale", "y_scale", "x_column", "y_column"):
            view.configure(action, value)
        elif action in ("legend", "grid"):
            if value is not None and type(value) is not bool:
                raise PlotIssue("plot_unavailable_mode")
            setattr(view, action, (not getattr(view, action)) if value is None else value)
        elif action == "reset_legend":
            view.legend_offset = None
            view.legend_start = 0
        elif action == "clear_selection":
            self._clear()
        elif action == "home":
            view.history.push(Window())
        elif action in ("zoom_in", "zoom_out"):
            view.history.push(view.window.zoom(.75 if action == "zoom_in" else 1/.75))
        elif action in ("back", "forward"):
            return view.history.go(-1 if action == "back" else 1)
        else:
            raise PlotIssue("plot_unavailable_mode")

    def invoke(self, action, value=None, *, overwrite=False):
        """Return True on success. Errors are delivered as translation keys."""
        if self._closed:
            return False
        self.last_error = None
        if action == "save_image":
            return self.save(value, overwrite=overwrite)
        if action == "copy_image":
            return self.copy_image()
        if action in ("copy_all", "copy_selected"):
            text = self.tsv(selected=action == "copy_selected")
            if not text:
                return False
            try:
                self.canvas.clipboard_clear()
                self.canvas.clipboard_append(text)
            except (OSError, *self._tk_errors):
                return self._error("plot_clipboard_error")
            return True
        self._cancel_drag()
        try:
            if self._change(action, value) is False:
                return False
        except PlotIssue as exc:
            return self._error(exc.key)
        self.redraw()
        self._notify()
        return True

    def tsv(self, selected=False):
        self.last_error = None
        try:
            if self._figure_source:
                return figure_render.tsv(self._figure_views, self._t, selected)
            if not self._views and not selected and self._row and not self._invalid:
                return plot_surface.summary_tsv(self._row, self._t)
            return plot_surface.tsv(self._views, self._t, selected)
        except Diagnostic as exc:
            self._error("plot_export_limit" if exc.code == "E053" else "plot_no_data")
            return ""
        except PlotIssue as exc:
            self._error(exc.key)
            return ""

    def _export_scene(self):
        if self._timer is not None:
            self.redraw()
        if self._closed or not self.state()["can_export"]:
            raise PlotIssue("plot_no_data")
        return self._scene

    def save(self, path, *, overwrite=False):
        """Write only a PNG, through the same local conflict checks as other result exports."""
        self.last_error = None
        try:
            plot_surface.save_png(self._export_scene(), path, overwrite=overwrite)
        except PlotIssue as exc:
            return self._error(exc.key)
        except Diagnostic as exc:
            return self._error({"E041": "file_conflict", "E053": "plot_export_limit"}.get(
                exc.code, "plot_image_error"))
        except (OSError, ValueError, ImportError, *self._tk_errors):
            log.exception("image export failed")
            return self._error("plot_image_error")
        return True

    def copy_image(self):
        self.last_error = None
        try:
            data = plot_surface.encoded(self._export_scene(), dib=True)
            plot_surface.copy_dib(self.canvas, data)
        except PlotIssue as exc:
            return self._error(exc.key)
        except (OSError, ValueError, ImportError, *self._tk_errors):
            log.exception("image clipboard failed")
            return self._error("plot_clipboard_error")
        return True

    def _key(self, action):
        self.invoke(action)
        return "break"

    def _copy_key(self, event):
        return self._key("copy_selected" if any(v.selection for v in self._panels()) else "copy_all")

    def _cycle(self, step):
        target = self._active+step
        if 0 <= target < len(self._panels()):
            self.invoke("panel", target+1)
        return "break"

    def _clear(self):
        for view in self._panels():
            view.selection.clear()

    def _select_area(self, view, box, window, area, additive=False):
        masks = (view.select(box, area) if self._figure_source
                 else view.projection.select(box, window, area))
        if not additive:
            self._clear()
        for key, mask in masks.items():
            if key in view.selection:
                view.selection[key] |= mask
            else:
                view.selection[key] = mask

    def activate_at(self, x, y):
        """Resolve canvas-relative pixel coordinates for a designer menu's before_show event."""
        for index, frame in self._frames.items():
            if frame.outer.contains(x, y):
                if index != self._active:
                    self._active = index
                    self._schedule()
                    self._notify()
                return index+1
        return self._active+1 if self._panels() else 0

    def _at(self, event, *, activate=True):
        if activate:
            index = self.activate_at(event.x, event.y)
            frame = self._frames.get(index-1)
            if frame and frame.outer.contains(event.x, event.y):
                return frame
            return None
        return next((frame for frame in self._frames.values()
                     if frame.outer.contains(event.x, event.y)), None)

    def _menu(self, event):
        self._at(event)
        if self.on_menu:
            self.on_menu(event)
            return "break"

    def _double(self, event):
        frame = self._at(event)
        if frame and frame.legend and frame.legend.contains(event.x, event.y):
            return self._key("reset_legend")
        return self._key("home") if frame else None

    def _wheel(self, event):
        frame = self._at(event)
        view = self._view
        if not frame or not frame.axes.contains(event.x, event.y) or not self._has_plot(view):
            return
        delta = getattr(event, "delta", 0)
        if getattr(event, "num", None) in (4, 5):
            delta = 120 if event.num == 4 else -120
        if not delta:
            return
        self._cancel_drag()
        steps = (1 if delta > 0 else -1)*min(4., max(1., abs(delta)/120))
        fx = (event.x-frame.axes.left)/frame.axes.width
        fy = (frame.axes.bottom-event.y)/frame.axes.height
        window = view.window.zoom(.8**steps, fx, fy)
        view.history.push(window)
        self._schedule()
        self._notify()
        return "break"

    def _press(self, event):
        self._cancel_drag()
        self._leave(event)
        frame = self._at(event)
        if not frame:
            return
        if hasattr(self.canvas, "focus_set"):
            self.canvas.focus_set()
        flags = getattr(event, "state", 0)
        action = "select" if flags & 1 else self._tool
        view = self._view
        if frame.legend and frame.legend.contains(event.x, event.y):
            draggable = view.legend_draggable if self._figure_source else view.legend
            if not draggable and frame.legend_visible == len(frame.legend_labels):
                return
            action = "legend"
        elif not frame.axes.contains(event.x, event.y) or not self._has_plot(view):
            return
        self._drag = _Gesture(frame, action, event.x, event.y, view.window,
                              view.legend_offset, bool(flags & 4))
        return "break"

    def _area(self, event):
        drag = self._drag
        box = drag.frame.axes
        x, y = box.clamp(event.x, event.y)
        return Box(min(drag.x, x), min(drag.y, y), max(drag.x, x), max(drag.y, y))

    def _move(self, event):
        drag = self._drag
        dx, dy = event.x-drag.x, event.y-drag.y
        view = self._panel_at(drag.frame.index)
        if drag.action == "legend":
            draggable = view.legend_draggable if self._figure_source else view.legend
            if not draggable:
                return
            outer, legend = drag.frame.outer, drag.frame.legend
            wx = max(1., outer.width-legend.width)
            wy = max(1., outer.height-legend.height)
            view.legend_offset = (min(1., max(0., (legend.left+dx-outer.left)/wx)),
                                  min(1., max(0., (legend.top+dy-outer.top)/wy)))
        elif drag.action == "pan":
            area = drag.frame.axes
            view.preview = drag.window.pan(dx/area.width, dy/area.height)

    def _motion(self, event):
        if self._drag is None:
            return
        if self._drag.action in ("pan", "legend"):
            self._move(event)
            self._schedule()
        else:
            self.canvas.delete("plot-rubber")
            self.canvas.create_rectangle(*self._area(event).xyxy(), tags=("series", "plot-rubber"),
                                         outline=self.colors.primary, width=2, dash=(5, 3))
        return "break"

    def _pick(self, drag):
        view = self._panel_at(drag.frame.index)
        if self._figure_source:
            hit = view.nearest(drag.frame.axes, drag.x, drag.y,
                               max(6., self._scene.scale*7))
            if not drag.additive:
                self._clear()
            if hit is not None:
                key = hit.series
                old = view.selection.get(key)
                if old is None:
                    old = view.selection[key] = np.zeros(
                        len(view.figure.series[key].y), dtype=np.bool_)
                old[hit.index] = not old[hit.index]
                if not old.any():
                    view.selection.pop(key)
            return
        hit = view.projection.nearest(drag.frame.axes, drag.window, drag.x, drag.y,
                                      max(6., self._scene.scale*7))
        if not drag.additive:
            self._clear()
        if hit is not None:
            key = hit.layer.curve.key
            old = view.selection.get(key)
            if old is None:
                old = view.selection[key] = np.zeros(len(hit.layer.x), dtype=np.bool_)
            old[hit.index] = not old[hit.index]
            if not old.any():
                view.selection.pop(key)

    def _release(self, event):
        drag = self._drag
        if drag is None or self._scene is None:
            return
        view = self._panel_at(drag.frame.index)
        area = self._area(event)
        threshold = 3*self._scene.scale
        if drag.action == "legend":
            if max(abs(event.x-drag.x), abs(event.y-drag.y)) < threshold:
                view.legend_offset = drag.offset
                size, shown = len(drag.frame.legend_labels), drag.frame.legend_visible
                if shown < size:
                    view.legend_start = (view.legend_start+max(1, shown)) % size
            else:
                self._move(event)
        elif drag.action == "zoom" and max(area.width, area.height) < threshold:
            box = drag.frame.axes
            view.history.push(drag.window.zoom(.75, (drag.x-box.left)/box.width,
                                               (box.bottom-drag.y)/box.height))
        elif max(area.width, area.height) < threshold:
            self._pick(drag)
        elif drag.action == "pan":
            self._move(event)
            view.history.push(view.preview)
        elif drag.action == "zoom":
            if min(area.width, area.height) >= threshold:
                view.history.push(drag.window.crop(drag.frame.axes, area))
        else:
            self._select_area(view, drag.frame.axes, drag.window, area, drag.additive)
        view.preview = self._drag = None
        self.redraw()
        self._notify()
        return "break"

    def _cancel_drag(self):
        if self._drag is not None:
            view = self._panel_at(self._drag.frame.index)
            view.preview = None
            view.legend_offset = self._drag.offset
            self._drag = None
            self.canvas.delete("plot-rubber")

    def _escape(self, event):
        if self._drag is not None:
            self._cancel_drag()
            self.redraw()
        elif self._panels():
            self.invoke("clear_selection")
        return "break"

    def _cancel_hover(self):
        if self._hover_timer is not None:
            try:
                self.canvas.after_cancel(self._hover_timer)
            except self._tk_errors:
                pass
        self._hover_timer = self._pointer = None

    def _leave(self, event):
        self._cancel_hover()
        self.canvas.delete("plot-hover")

    def _hover(self, event):
        if self.hint_policy and not self.hint_policy.allows("points"):
            return
        if self._drag or not self._scene or self._closed:
            return
        self._pointer = event
        if not hasattr(self.canvas, "after"):
            self._draw_hover()
        elif self._hover_timer is None:
            self._hover_timer = self.canvas.after(24, self._draw_hover)

    def _draw_hover(self):
        event = self._pointer
        self._pointer = self._hover_timer = None
        if self._closed or not event or self._drag or not self._scene:
            return
        self.canvas.delete("plot-hover")
        frame = self._at(event, activate=False)
        if (not frame or not frame.axes.contains(event.x, event.y)
                or (frame.legend and frame.legend.contains(event.x, event.y))):
            return
        view = self._panel_at(frame.index)
        if self._figure_source:
            hit = view.nearest(frame.axes, event.x, event.y, max(6., 8*self._scene.scale))
            if hit is not None:
                self._draw_figure_hover(view, frame, hit, event)
            return
        hit = view.projection.nearest(frame.axes, view.window, event.x, event.y,
                                      max(6., 8*self._scene.scale))
        if hit is None:
            return
        c, j = hit.layer.curve, hit.index
        detail = None
        if c.kind == "trajectory" and c.trajectory is not None:
            title = (f"{c.y_label(self._t)}  ·  {self._t('prediction_trajectory')}"
                     f"  ·  {self._t('prediction_node')} {j+1}"
                     f"  ·  {self._t('prediction_call')} {c.trajectory.call+1}")
            detail = f"{self._t('prediction_method')}  {c.trajectory.method}"
        else:
            title = f"{c.y_label(self._t)}  ·  {self._t('row')} {int(c.source.numbers[j])}"
            if hit.layer.role in ("observed", "predicted", "residual"):
                title += "  ·  "+self._t(hit.layer.role)
            response = c.response
            diagnostic = response.diagnostics if response is not None else None
            if diagnostic is not None and hit.layer.role in ("observed", "predicted", "residual"):
                method = diagnostic.methods[j]
                if method:
                    detail = str(method)
                    left, right = diagnostic.left_axis[j], diagnostic.right_axis[j]
                    if left is not None and right is not None:
                        detail += f"  ·  [{number(float(left), 7)}, {number(float(right), 7)}]"
                    fraction = diagnostic.fraction[j]
                    if fraction is not None:
                        detail += f"  ·  t = {number(float(fraction), 6)}"
        value = f"X  {number(float(c.x[j]), 9)}    Y  {number(float(hit.layer.original[j]), 9)}"
        lines = (title, value, detail) if detail else (title, value)
        s, outer = self._scene.scale, frame.outer
        height = (23 + 17*(len(lines)-1))*s
        width = min(outer.width-4*s, max(self._scene.measure(q, 11) for q in lines)+16*s)
        x = min(outer.right-width, max(outer.left, event.x+12*s))
        y = event.y-height-10*s if event.y > outer.top+height+11*s else min(
            outer.bottom-height, event.y+12*s)
        tags = ("series", "plot-hover")
        self.canvas.create_rectangle(x, y, x+width, y+height, fill=self.colors.bg,
                                     outline=self.colors.primary, tags=tags)
        for index, text in enumerate(lines):
            self.canvas.create_text(x+7*s, y+(11+17*index)*s, anchor="w", tags=tags,
                                    text=self._scene.fit(text, width-14*s, 11),
                                    font=self._scene.font(11), fill=self.colors.fg)

    def _draw_figure_hover(self, view, frame, hit, event):
        figure = view.figure
        label = figure_render.display_text(
            figure_render.series_label(view, hit.series, self._t))
        title = figure_render.display_text(
            view.title(self._t, frame.index, len(self._figure_views) > 1))
        value = hit.raw_y if hit.raw_y is not None else 0.0
        if figure.kind == "bar":
            category = figure_render.display_text(hit.category or str(hit.index+1))
            lines = (f"{title}  ·  {label}", f"{category}  ·  Y  {number(value, 9)}")
        else:
            x_value = hit.raw_x if hit.raw_x is not None else float(hit.index+1)
            lines = (f"{title}  ·  {label}",
                     f"X  {number(x_value, 9)}    Y  {number(value, 9)}")
        s, outer = self._scene.scale, frame.outer
        height = (23+17*(len(lines)-1))*s
        width = min(outer.width-4*s, max(self._scene.measure(q, 11) for q in lines)+16*s)
        x = min(outer.right-width, max(outer.left, event.x+12*s))
        y = event.y-height-10*s if event.y > outer.top+height+11*s else min(
            outer.bottom-height, event.y+12*s)
        tags = ("series", "plot-hover")
        self.canvas.create_rectangle(x, y, x+width, y+height, fill=self.colors.bg,
                                     outline=self.colors.primary, tags=tags)
        for index, text in enumerate(lines):
            self.canvas.create_text(x+7*s, y+(11+17*index)*s, anchor="w", tags=tags,
                                    text=self._scene.fit(text, width-14*s, 11),
                                    font=self._scene.font(11), fill=self.colors.fg)


def paint(canvas, row, lang, family, colors):
    """One-shot compatibility entry point. It never adds event bindings to the Canvas."""
    controller = PlotController(None, lang, family, colors)
    controller.set_result(row)
    controller._draw(canvas)
