"""Save a frozen mathParam response and optional user-edited copies. No evaluation or UI."""
from collections.abc import Mapping
from hashlib import sha256
import os
from pathlib import Path, PureWindowsPath
import re
import subprocess
import sys
from time import perf_counter

from . import documents, prediction_views, report, tables
from .i18n import tr
from .logging_api import get_logger
from .model import Diagnostic
from .result_archive_office import build_office

log = get_logger(__name__)
FORMATS = (".xlsx", ".docx", ".txt")
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f\ud800-\udfff]+')


def _component(text):
    # Keep enough space for translated captions, file suffixes and a backup name.
    cleaned = _BAD_NAME.sub("_", text).strip(" .")
    return cleaned.encode("utf-16-le")[:360].decode("utf-16-le", "ignore").strip(" .")


def suggested_name(result, language="zh_CN"):
    """A filename stem only. Use the frozen title, never a path from the model."""
    blocks = result.get("blocks", ()) if isinstance(result, Mapping) else ()
    title = blocks[0].get("title", "") if len(blocks) == 1 else ""
    name = _component(title) if isinstance(title, str) else ""
    stem = tr(language, "archive_named", name=name) if name else tr(language, "archive_title")
    return "_" + stem if PureWindowsPath(stem).is_reserved() else stem


def with_suffix(path, selected="xlsx", *, initial_name=""):
    """Preserve explicit extensions, including upper case, and dotted default stems."""
    if not path or not isinstance(selected, str):
        raise Diagnostic("E035", detail="archive_path")
    try:
        target = Path(path)
    except (ValueError, TypeError):
        raise Diagnostic("E035", detail="archive_path") from None
    if not target.name or target.name.endswith((" ", ".")):
        raise Diagnostic("E035", detail="archive_path")
    suffix = "." + selected.casefold().removeprefix(".")
    if suffix not in FORMATS:
        raise Diagnostic("E035", detail="archive_format")
    if (initial_name and target.name == initial_name) or not target.suffix:
        return target.with_name(target.name + suffix)
    if target.suffix.casefold() not in FORMATS:
        raise Diagnostic("E035", detail="archive_format")
    return target


def _checked(sheet):
    if not isinstance(sheet, tables.Sheet) or not sheet.headers:
        raise Diagnostic("E052", detail="archive_sheet")
    if len(sheet.headers) > 16384 or len(sheet.rows) > 1_048_575:
        raise Diagnostic("E053", detail="archive_size")
    if any(len(r) != len(sheet.headers) for r in sheet.rows):
        raise Diagnostic("E052", detail="archive_columns")
    return sheet


def _sections(result, language, source, edited):
    if not isinstance(result, Mapping) or not result.get("blocks") or result.get("action") != "run":
        raise Diagnostic("E055", detail="archive_no_result")
    if not isinstance(source, str) or not isinstance(edited, (tuple, list)):
        raise Diagnostic("E052", detail="archive_options")
    if source and sha256(source.encode("utf-8")).hexdigest() != result.get("source_sha256"):
        raise Diagnostic("E041", detail="archive_source_changed")
    if len(edited) > 128:
        raise Diagnostic("E053", detail="archive_parts")
    blocks = result["blocks"]
    keys = tables.views(blocks)
    raw = report.as_text(result, language, details=True)
    content = []
    for key in keys:
        sheet = _checked(tables.snapshot(blocks, (), key, language))
        content.append((tr(language, key), sheet))
    content.extend(prediction_views.archive_sheets(blocks, language))
    additions = []
    for pair in edited:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2 or not isinstance(pair[0], str):
            raise Diagnostic("E052", detail="archive_edited_sheet")
        label, sheet = pair
        title = tr(language, "archive_edited") + " · " + " ".join(label.split())
        additions.append((title, _checked(sheet)))
    paragraphs = [(tr(language,"report"), raw)]
    if source:
        if len(blocks)==1 and any(b.get("title") for b in blocks):
            from .language import book_blocks
            parts = book_blocks(source)
            if len(parts)>1:
                source = parts[blocks[0]["index"]-1][1]
        paragraphs.append((tr(language,"model_source"), source))
    return tr(language,"archive_title"), paragraphs, content, additions


def _text(title, paragraphs, content, additions):
    pieces = [title]
    for header, value in paragraphs:
        pieces.extend((header, value))
    for header, sheet in (*content, *additions):
        pieces.extend((header, tables.delimited(sheet).removesuffix("\r\n")))
    return ("\r\n\r\n".join(pieces) + "\r\n").encode("utf-8-sig")


def save_result(path, result, *, language="zh_CN", source="", images=(), edited_sheets=(),
                overwrite=False, expected_digest=None):
    """Write one explicit local archive. Opening its location is a separate UI action."""
    started = perf_counter()
    with documents._operation("result archive"):
        target = documents._local(path, set(FORMATS))
        kind = target.suffix.casefold()
        if not isinstance(images, (tuple, list)):
            raise Diagnostic("E052", detail="archive_images")
        try:
            parts = _sections(result, language, source, edited_sheets)
            if kind == ".txt":
                data = _text(*parts)
            else:
                data = build_office(kind, *parts, images=images, chart_title=tr(language, "plot"))
        except (KeyError, TypeError, ValueError, IndexError, OverflowError) as exc:
            raise Diagnostic("E052", detail="archive_structure") from exc
        documents._commit(target, data, expected_digest, overwrite)
    log.info("result archive saved format=%s blocks=%d edited=%d bytes=%d elapsed=%.4f",
             kind,len(result["blocks"]),len(edited_sheets),len(data),perf_counter()-started)
    return target


def open_containing_folder(path, *, launcher=None):
    """Open only the existing local directory. Failure never invalidates a saved file."""
    started = perf_counter()
    log.debug("opening export folder")
    try:
        if not path:
            return False
        source = Path(path)
        raw = str(source)
        if raw.startswith(("\\\\", "//")) or ":" in raw[len(source.drive):] or "\0" in raw:
            return False
        source = source.absolute()
        if any(parent.is_symlink() or parent.is_junction() for parent in reversed(source.parents)):
            return False
        if source.is_symlink() or source.is_junction():
            return False
        folder = source if source.is_dir() else source.parent
        if not folder.is_dir():
            return False
        if launcher is not None:
            if launcher(folder) is False:
                return False
        elif os.name == "nt":
            os.startfile(str(folder))
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)],
                             shell=False, close_fds=True)
    except Exception:
        log.warning("opening export folder failed elapsed=%.4f", perf_counter()-started, exc_info=True)
        return False
    log.debug("opened export folder elapsed=%.4f",perf_counter()-started)
    return True
