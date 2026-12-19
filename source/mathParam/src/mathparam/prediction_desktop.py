"""Main-window actions for explicit predictions. Only the UI thread asks for consent."""
from difflib import unified_diff
from pathlib import Path
from tkinter import filedialog, messagebox

from . import documents
from .editing import current_block
from .logging_api import get_logger
from .model import Diagnostic

log = get_logger(__name__)


def consent(work, preview):
    t = work.t
    lines = [t("pred_trust"), "", "mathParam Python   ·   SHA-256", preview["python_digest"]]
    for row in preview["blocks"]:
        prediction = row.get("prediction")
        if not prediction or row.get("status") != "ready":
            continue
        mode = row.get("requested_probe")
        title = t("pred_" + mode) if mode else t("run")
        budget = {"once": 1, "step": 2}.get(mode, row["plan"]["max_fe"])
        if preview.get("analysis_title"):
            from .statement_workspace import label
            lines.append(f'\n{label(work.language,"sa_menu")}   ·   {preview["analysis_title"]}   ·   0 FE')
        else:
            lines.append(f'\n{title}   ·   {row["index"]}  {row["title"]}   ·   {budget} FE')
        for item in prediction["sources"]:
            lines.append(f'{item["filename"]}   →   {item["entry"]}   ·   {item["sha256"][:16]}…')
        for item in prediction.get("dependencies", ()):
            lines.append(f'{item["filename"]}   →   {item["module"]}   ·   {item["sha256"][:16]}…')
        tables = prediction["tables"]
        lines.append(t("table") + "   " + ", ".join(
            f'{tab["name"] or tab["id"]} ({tab["input_rows"]})' for tab in tables[:12]))
        if len(tables) > 12:
            lines.append(f'…  Σ {len(tables)}')
        if mode:
            values = work.requested.get("trial_at", row["plan"]["initial"])
            lines.append(", ".join(f"{k}={v:.9g}" for k,v in zip(row["parameter_names"],values))[:360])
    if len(lines) > 18:
        lines = lines[:17] + ["…   F4   ·   " + t("details")]
    return messagebox.askyesno("mathParam · Python", "\n".join(lines), parent=work.form.root, default="no")


def open_example(files, item):
    if not item.files:
        files._assign(documents.Document(item.script))
        return
    from app_paths import user_data_path
    from hashlib import sha256
    key = sha256(repr((item.script, item.files)).encode()).hexdigest()[:16]
    folder = user_data_path() / "Examples" / key
    folder.mkdir(parents=True, exist_ok=True)
    # Never overwrite a modified example or point an example at code changed on disk.
    for name, source in (*item.files, (item.model_name, item.script)):
        path = folder / name
        data = source.encode("utf-8")
        if path.exists():
            if documents._read(documents._local(path, {path.suffix})) != data:
                raise Diagnostic("E041", detail=str(path))
        elif path.suffix == ".py":
            from .python_process import save_script
            save_script(path, source)
        else:
            documents.save_document(path, documents.Document(source))
    path = folder / item.model_name
    files._assign(documents.read_document(path), path)
    log.info("prediction example opened files=%d", len(item.files))


def scaffold(work):
    """Apply only the new lines so the remainder keeps its view and undo history."""
    from .prediction_assistant import generate
    from .language import book_blocks
    source = work.editor.read()
    line = int(work.editor.text.index("insert").split(".")[0])
    block = current_block(source, line)
    updated = generate(source, block, language=work.language)
    if source == updated:
        work.status("mp_draft")
        return
    parts = book_blocks(source)
    start = sum(len(s) for _,s in parts[:block-1])
    stop = start + len(parts[block-1][1])
    replacement = updated[start:stop+len(updated)-len(source)]
    work.editor.change(start, stop, replacement)
    placeholder = "raise NotImplementedError"
    position = replacement.find(placeholder)
    if position >= 0:
        text = work.editor.text
        target = f"1.0+{start+position}c"
        text.tag_remove("sel", "1.0", "end")
        text.tag_add("sel", target, f"{target}+{len(placeholder)}c")
        text.mark_set("insert", target)
        text.see("insert")
    work.form.after_idle(lambda: work.status("mp_fill"))
    log.info("model skeleton inserted block=%d size=%d", block, len(replacement))


def edit_prediction(work, key):
    from .prediction_editor import complete_declarations, move_to_file
    from . import _service, toolbox_profile
    editor = work.editor
    source = editor.read()
    pos = int(editor.text.index("insert").split(".")[0])
    index = current_block(source, pos)
    if key == "pred_complete":
        payload = dict(work._payload(), action="check", block=index)
        preview = _service.request(payload, disabled_toolboxes=toolbox_profile.disabled_toolboxes())
        if not preview["ok"]:
            issue = preview["diagnostic"]
            editor.mark(issue)
            work.status(issue["code"])
            return
        updated = complete_declarations(source, index, preview["blocks"][0])
        if source == updated:
            return work.status("pred_nochange")
        changes = [line for line in unified_diff(source.splitlines(), updated.splitlines(), n=0)
                   if line.startswith("+") and not line.startswith("+++")]
        prompt = work.t("pred_apply") + "\n\n" + "\n".join(changes)[:1200]
        if not messagebox.askyesno(work.t(key), prompt, parent=work.form.root, default="no"):
            return
    else:
        regions = editor.python_folds()
        region = next((r for r in regions if r.header_line <= pos <= r.close_line), None)
        if region is None:
            matches = [r for r in regions if current_block(source, r.header_line) == index]
            if len(matches) == 1:
                region = matches[0]
        if region is None:
            return work.status("pred_fence")
        if key == "pred_fold":
            editor.toggle_python_fold(region.header_line)
            return
        name = filedialog.asksaveasfilename(parent=work.form.root, initialfile=region.entry+".py",
                                            initialdir=str(work.files.path.parent) if work.files.path else None,
                                            defaultextension=".py", filetypes=[("Python", "*.py")])
        if not name:
            return
        try:
            path = documents._local(Path(name), {".py"})
            updated = move_to_file(source, index, path, entry=region.entry,
                                   source_path=work.files.path).source
        except (OSError, ValueError) as exc:
            raise Diagnostic("E054", detail="python_file") from exc
    editor.change(0, len(source), updated)
    editor.text.mark_set("insert", f"{pos}.0")
    editor.text.see("insert")
    work.form.after_idle(work.check)
    log.info("prediction edit applied key=%s block=%d", key, index)
