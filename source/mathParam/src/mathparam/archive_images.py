"""Collect one PNG per drawable result panel, using only recorded data and frozen view settings."""

from copy import copy
from dataclasses import dataclass
from time import perf_counter

from . import documents, figure_builder, figure_render, plot_render, plot_surface
from .chart import PlotController
from .logging_api import get_logger
from .model import Diagnostic
from .plot_commands import _COLORS, _Viewport
from .plot_data import PlotIssue

log = get_logger(__name__)
# Fit the Office writer's 880 × 570 box, including the model and panel caption.
_PAGE = _Viewport(880, 544)
_MAX_IMAGES = 128


@dataclass(frozen=True)
class _Display:
    row: dict
    views: tuple
    family: str


def snapshot(plot, blocks):
    """Freeze navigation and selection without redrawing or retaining the live canvas."""
    if not any(plot._row is block for block in blocks):
        return None
    views = []
    for view in plot._panels():
        # Projections are read-only. History navigation and additive selection are mutable.
        frozen = copy(view)
        frozen.preview = view.window
        frozen.selection = {key: mask.copy() for key, mask in view.selection.items()}
        views.append(frozen)
    return _Display(plot._row, tuple(views), plot.family) if views else None


def _recorded(row, language):
    """Localize declared figures from stored arrays. Never run missing analyses."""
    if row.get("presentation") and any(row.get(key) for key in (
            "curve_data", "optimization_history", "sensitivities")):
        figures = figure_builder.build(row, language)
        if figures and len(figures) >= len(row.get("figures") or ()):
            return dict(row, figures=figures)
    return row


def _scenes(row, ordinal, language, displayed):
    family = displayed.family if displayed else "Microsoft YaHei UI"
    controller = PlotController(None, language, family, _COLORS)
    try:
        if displayed and displayed.row is row:
            views = displayed.views
        else:
            controller.set_result(_recorded(row, language))
            if controller._invalid:
                return
            views = controller._panels()
        t = controller._t
        model = f"#{row.get('index', ordinal)}"
        if row.get("title"):
            model += " · " + row["title"]
        if not views:
            # The controller can also draw a point's parameter bars without a table.
            point = row.get("point") or row.get("best_candidate") or {}
            if not (row.get("parameter_names") and point.get("parameters")):
                return
            views = (None,)
        for index, view in enumerate(views, 1):
            if isinstance(view, figure_render.FigureView):
                if not view.has_data:
                    continue
                scene, _ = figure_render.render(_PAGE, [view], 0, family, _COLORS, t)
            else:
                if view and not view.projection.layers:
                    continue
                scene, _ = plot_render.render(_PAGE, [view] if view else [], 0, row, family, _COLORS, t)
            scene.height += 26
            scene.text(9, scene.height-13, f"{t('plot')} {index}    ·    {model}",
                       _COLORS.secondary, "w", width=scene.width-18, tag="caption")
            yield scene
    finally:
        controller.close()


def collect(blocks, language, displayed=None):
    """Preserve model and panel order independently of screen pagination or the active panel."""
    started = perf_counter()
    images = []
    size = 0
    try:
        for ordinal, row in enumerate(blocks, 1):
            if row.get("diagnostic"):
                continue
            for scene in _scenes(row, ordinal, language, displayed):
                if len(images) >= _MAX_IMAGES:
                    raise Diagnostic("E053", detail="archive_images")
                image = plot_surface.encoded(scene)
                size += len(image)
                if size > documents.MAX_BYTES:
                    raise Diagnostic("E053", detail="archive_images")
                images.append(image)
    except PlotIssue as exc:
        log.warning("archive plot refused key=%s", exc.key)
        raise Diagnostic("E028", detail=exc.key) from exc
    except (OSError, ValueError, ImportError, OverflowError) as exc:
        log.exception("archive plot failed")
        raise Diagnostic("E028", detail="plot_image_error") from exc
    log.info("archive plots complete count=%d bytes=%d elapsed=%.4fs",
             len(images), size, perf_counter()-started)
    return tuple(images)
