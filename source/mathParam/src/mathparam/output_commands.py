"""Validate MP output declarations and export recorded results only at explicit host entry points."""
from itertools import count
import os
from pathlib import Path, PureWindowsPath
import re
from time import perf_counter

from .logging_api import get_logger
from .model import Diagnostic, Span

log = get_logger(__name__)
FORMATS = {"saveresult": (".xlsx", ".docx", ".txt"), "saveplot": (".png", ".tsv"),
           "savetable": (".csv", ".tsv")}
_VIEWS = {"points": "prediction_points", "trajectory": "prediction_trajectory"}
_PER_TABLE = {"observed_table", "aligned_table", "trajectory_table",
              "table_data", "stats_metrics", "selection_stats", "output_fit_rows", "residuals", *_VIEWS}
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f\ud800-\udfff]')
_ACTIONS = {"zoom_in", "zoom_out", "back", "forward", "home", "reset_legend", "clear_selection", "grid", "legend"}


def validate(spec):
    """Pure syntax checks. Never open a path, evaluate a model or access the desktop."""
    kind = spec["kind"]
    span = Span(spec["line"], spec["column"], spec["end_line"], spec["end_column"])

    def reject(key):
        raise Diagnostic("E028", span, key)

    if kind in FORMATS:
        if "path" in spec:
            _directory(spec["path"], span)
        name = spec["title"]
        path = PureWindowsPath(name)
        if (not name or name.strip() != name or _BAD_NAME.search(name) or len(name) > 180
                or path.is_reserved() or path.suffix.casefold() not in FORMATS[kind]):
            raise Diagnostic("E035", span, kind)
    if kind == "saveplot":
        if path.suffix.lower() == ".png":
            width, height = spec.get("width", 1200), spec.get("height", 800)
            if not (155 <= width <= 8192 and 85 <= height <= 8192 and width * height <= 16_000_000):
                raise Diagnostic("E053", span, "width/height")
            if "selected" in spec:
                reject("selected")
        elif "width" in spec or "height" in spec:
            reject("width/height")
    elif kind == "savetable":
        if "table" in spec and spec.get("view") not in _PER_TABLE:
            reject("table")
    elif kind == "plotview":
        if not spec.keys() - {"kind", "line", "column", "end_line", "end_column", "title"}:
            reject(kind)
        if set(spec.get("actions", ())) - _ACTIONS:
            reject("actions")
        if "additive" in spec and "select" not in spec:
            reject("additive")
        for key, lower, count in (("select", 0, 4), ("pan", -1, 2), ("zoom", 0, 4),
                                  ("legendposition", 0, 2)):
            if key in spec and (len(spec[key]) != count or any(not lower <= v <= 1 for v in spec[key])):
                reject(key)
            if key in spec and count == 4:
                x0, y0, x1, y1 = spec[key]
                if x0 == x1 or y0 == y1:
                    reject(key)


def _sheet(row, spec, language):
    from . import prediction_views, result_pages, tables
    view = spec.get("view", "summary")
    key = _VIEWS.get(view, view)
    if "table" in spec:
        page = next((p for p in result_pages.pages([row], key) if p.number == spec["table"]), None)
        if not page:
            raise Diagnostic("E028", detail="table")
        return page.snapshot(key, language)
    if key in prediction_views.VIEW_KEYS:
        return prediction_views.snapshot([row], (), key, language)
    if key not in tables.views([row]):
        raise Diagnostic("E055", detail=view)
    return tables.snapshot([row], (), key, language)


def _directory(value, span):
    """Normalize separators, validating both Windows and portable local paths without I/O."""
    text = value.replace("\\", "/")
    windows = PureWindowsPath(text)
    root = Path(text)
    parts = root.parts[1:] if root.anchor else root.parts
    if (not text.strip() or text.startswith("//") or len(text) > 2048
            or windows.drive and not windows.is_absolute()
            or (windows.anchor and not root.is_absolute())
            or any(part == ".." or part.endswith((" ", ".")) or _BAD_NAME.search(part)
                   or PureWindowsPath(part).is_reserved() for part in parts)):
        raise Diagnostic("E035", span, "output_path")
    return root


def target_key(spec):
    """Keep the same filename legal in different folders, but catch aliases such as ./a and a."""
    return str(Path(spec.get("path", ".").replace("\\", "/")) / spec["title"]).casefold()


def _target(spec, folder, allow_absolute):
    from . import documents
    directory = _directory(spec.get("path", "."), Span())
    if not directory.is_absolute() or not allow_absolute:
        if not folder or not Path(folder).is_absolute() or ".." in Path(folder).parts:
            raise Diagnostic("E035", detail="base_dir")
        base = Path(folder)
        if directory.is_absolute() and not directory.is_relative_to(base):
            raise Diagnostic("E035", detail="output_path")
        directory = base / directory
    return documents._local(directory / spec["title"], set(FORMATS[spec["kind"]]))


def save_one(result, row, spec, *, source, folder, language, allow_absolute=False):
    """Resolve an authorized local destination, then use the menu writers' atomic file protocol."""
    from . import documents
    started = perf_counter()
    validate(spec)
    policy = spec.get("onexists", "error")
    with documents._operation("MP output"):
        original = _target(spec, folder, allow_absolute)
        original.parent.mkdir(parents=True, exist_ok=True)
        for serial in count():
            path = (original if not serial else
                    original.with_name(f"{original.stem}_{serial}{original.suffix}"))
            if policy != "overwrite" and os.path.lexists(path):
                if policy == "number":
                    continue
                raise Diagnostic("E041", detail="exists")
            try:
                _write(result, row, spec, source, language, path, policy == "overwrite")
            except Diagnostic as issue:
                # A second writer may have claimed this name after the first existence check.
                if policy == "number" and issue.code == "E041" and issue.detail in ("exists", "created", "busy"):
                    continue
                raise
            break
    log.info("MP export kind=%s block=%d policy=%s serial=%d elapsed=%.4f",
             spec["kind"], row["index"], policy, serial, perf_counter()-started)
    return path


def _write(result, row, spec, source, language, path, overwrite):
    from . import documents, result_archive, tables
    kind = spec["kind"]
    if kind == "saveresult":
        blocks = result["blocks"] if spec.get("scope") == "run" else [row]
        # A later archive must not embed prior output paths or transient write failures.
        blocks = [{k: v for k, v in b.items() if k not in ("saved_files", "output_issues")} for b in blocks]
        images = ()
        if path.suffix.lower() != ".txt":
            from .archive_images import collect
            images = collect(blocks, language)
        result_archive.save_result(path, dict(result, blocks=blocks), language=language,
                                   images=images, source=source, overwrite=overwrite)
    elif kind == "savetable":
        sheet = _sheet(row, spec, language)
        if not sheet.rows:
            raise Diagnostic("E055", detail=spec.get("view", "summary"))
        tables.export(path, sheet, overwrite=overwrite)
    else:
        from .plot_commands import export_plot
        data = export_plot(row, language, {k: v for k, v in spec.items() if k not in ("path", "onexists")})
        with documents._operation("plot export"):
            documents._commit(path, data, None, overwrite)


def export_run(result, source, folder, language, *, allow_absolute=False):
    """Publish only completed rows. Keep the numerical result even when a writer fails."""
    if result.get("action") != "run" or result.get("status") == "cancelled":
        return
    for row in result["blocks"]:
        if row["status"] not in ("completed", "limit") or row.get("diagnostic"):
            continue
        views = [s for s in row.get("presentation", ()) if s["kind"] == "plotview"]
        for spec in row.get("presentation", ()):
            if spec["kind"] not in FORMATS and (not views or spec is not views[0]):
                continue
            try:
                if spec["kind"] == "plotview":
                    from .plot_commands import view_state
                    row["plot_view"] = view_state(row, language)
                    continue
                saved = save_one(result, row, spec, source=source, folder=folder, language=language,
                                 allow_absolute=allow_absolute)
            except Diagnostic as exc:
                code, detail = exc.code, exc.detail
                if spec["kind"] == "plotview":
                    spec = next((s for s in views if s["line"] == exc.span.line), spec)
                log.warning("MP export rejected line=%d code=%s detail=%s", spec["line"], code, detail)
            except Exception:
                log.exception("MP export failed line=%d", spec["line"])
                code, detail = "E054", spec["kind"]
            else:
                row.setdefault("saved_files", []).append(str(saved))
                continue
            span = Span(spec["line"], spec["column"], spec["end_line"], spec["end_column"])
            issue = Diagnostic(code, span, detail).as_dict(row["line"] - 1)
            if spec["title"]:
                issue["filename"] = spec["title"]
            row.setdefault("output_issues", []).append(issue)
            result.setdefault("diagnostic", issue)
            result.update(ok=False, status="partial")
