"""Interactive exports only. Machine callers never launch a folder or a window."""
from pathlib import Path
from tkinter import StringVar, filedialog, messagebox

from . import result_archive
from .logging_api import get_logger
from .model import Diagnostic

log = get_logger(__name__)


def finish(owner, path):
    owner.last_saved_path = Path(path).absolute()
    key = "saved" if result_archive.open_containing_folder(path) else "folder_failed"
    if callable(owner.status):
        owner.status(key)
    else:
        owner.status.configure(text=owner.t(key))
    log.info("interactive export finished kind=%s status=%s", Path(path).suffix, key)


def capture(work):
    from .archive_images import snapshot
    selected = work.journal.selected()
    if not selected or selected.get("action")!="run":
        return {}
    return dict(result=selected, source=work.journal.sources.get(id(selected), ""),
                displayed=snapshot(work.plot, selected["blocks"]))


def save_dialog(owner, captured, *, edits=()):
    lang = owner.t
    language = getattr(owner,"language",None) or owner.lang
    if not captured:
        raise Diagnostic("E055")
    parent = owner.form.root
    name = result_archive.suggested_name(captured["result"],language)
    selected = StringVar(master=parent,value="Excel")
    path = filedialog.asksaveasfilename(parent=parent,title=lang("save_result"),initialfile=name,
        filetypes=[("Excel","*.xlsx"),("Word","*.docx"),("TXT","*.txt")],
        typevariable=selected,confirmoverwrite=True)
    if not path:
        log.debug("save result cancelled")
        return None
    choice = selected.get().lower()
    ext = "docx" if "word" in choice else "txt" if "txt" in choice else "xlsx"
    target = result_archive.with_suffix(path,ext,initial_name=name)
    if Path(path)!=target and target.exists():
        if not messagebox.askyesno(lang("save_result"),lang("overwrite_result")+"\n"+target.name,
                                   parent=parent,default="no"):
            return None
    images = ()
    if target.suffix.casefold() != ".txt":
        from .archive_images import collect
        images = collect(captured["result"]["blocks"], language, captured.get("displayed"))
    saved = result_archive.save_result(target, result=captured["result"], language=language,
                                       source=captured["source"], images=images,
                                       edited_sheets=edits, overwrite=True)
    finish(owner,saved)
    return saved


def save_session_dialog(work):
    """Prompt on the UI thread and write one immutable snapshot on a background thread."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime
    from .session_archive import save_session_documents

    title = work.t("save_all")
    path = filedialog.asksaveasfilename(parent=work.form.root, title=title,
        initialfile=f'mathParam {datetime.now():%Y-%m-%d %H%M%S}.docx',
        defaultextension=".docx", filetypes=[("Word", "*.docx")], confirmoverwrite=True)
    if not path:
        log.debug("save session cancelled")
        return
    target = result_archive.with_suffix(path, "docx")
    if target.suffix.casefold() != ".docx":
        raise Diagnostic("E035", detail="archive_format")
    overwrite = target.exists()
    if Path(path) != target and overwrite and not messagebox.askyesno(
            title, work.t("overwrite_result")+"\n"+target.name, parent=work.form.root, default="no"):
        return
    records = work.journal.records()
    log.info("starting session export entries=%d", len(records))
    work._saving_all = True
    work.set_busy(work.busy)
    work.status("session_saving")
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mathParam-session")
    job = executor.submit(save_session_documents, target, records, language=work.language,
                          family=work.family, overwrite=overwrite)
    executor.shutdown(wait=False)

    def complete():
        if not job.done():
            work.form.after(60, complete)
            return
        work._saving_all = False
        work.set_busy(work.busy)
        try:
            paths = job.result()
        except Diagnostic as issue:
            log.exception("session export rejected code=%s", issue.code)
            work.status(issue.code)
        except Exception:
            log.exception("session export failed")
            work.status("E054")
        else:
            log.info("session export complete entries=%d", len(records))
            finish(work, paths[0])
            if len(paths)>1:
                work.status(work._status[0], f"    ·    {len(paths)} × DOCX")
    work.form.after(60, complete)
