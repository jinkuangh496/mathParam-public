"""File actions on the desktop. The document codec never depends on Tk."""
from dataclasses import replace
import json
from pathlib import Path
from time import perf_counter
from tkinter import filedialog, messagebox

from app_paths import resource_path

from . import documents, recent, report
from .editing import current_block, original_endings, table_region, visible_text
from .examples import ADAPTIVE_BOOK, ADVANCED_BOOK, MULTI_BOOK, SAMPLES, sample, teaching_sample
from .language._expression import Names
from .language._lex import statements
from .language._syntax import Block, Statement
from .logging_api import get_logger
from .model import Diagnostic

log = get_logger(__name__)
CONTEST_BOOK = "resources/examples/示例代码本2-数学建模竞赛.mp"
CONCISE_BOOK = "resources/examples/启动-关键字精编.mp"


class FileActions:
    def __init__(self, window):
        self.window = window
        self.root = window.form.root
        self.doc = documents.Document("")
        self.path = None
        self.title_key = "new_model"
        self._last_record = None
        self._baseline = ("", "script")
        self._imported = {}

    def dirty(self):
        return (self.window.editor.read(), self.window.mode) != self._baseline

    def confirm_discard(self):
        return not self.dirty() or messagebox.askyesno(
            "mathParam", self.window.t("confirm_close"), parent=self.root, default="no")

    def display_name(self):
        return self.path.name if self.path else self.window.t(self.title_key)

    def _assign(self, doc, path=None, *, dirty=False, title_key="new_model"):
        w = self.window
        w.search.reset()
        w.experiment_cache = None
        w.commands.statements.reset()
        w.commands.navigation.reset()
        self.doc, self.path = doc, path
        self.title_key = title_key
        self._imported.clear()
        self._last_record = None
        self._baseline = ("", "script") if dirty else (visible_text(doc.source), doc.mode)
        w.editor.replace_all(doc.source)
        w.mode = doc.mode
        w.choose("输入方式", int(doc.mode == "expression"))
        w.choose("算法选择", 0)
        w._method = "auto"
        w.clear()
        text = w.editor.text
        if doc.view:
            text.mark_set("insert", f"1.0+{doc.view.cursor}c")
            a, b = doc.view.selection
            if b > a:
                text.tag_add("sel", f"1.0+{a}c", f"1.0+{b}c")
            text.see("insert")
        w.navigator.rebuild(opened=path is not None)
        w.file_label()
        w.set_busy(False)
        log.info("document applied type=%s chars=%d history=%d", doc.mode, len(doc.source), len(doc.history))

    def new(self):
        if self.confirm_discard():
            self.new_empty()

    def new_empty(self):
        self._assign(documents.Document(""))
        self.window.editor.text.focus_set()

    def output_folder(self):
        """Keep the editable bundled copy's exports out of the installation directory."""
        if self.path:
            return self.path.absolute().parent
        if self.title_key == "concise_book":
            from .toolbox_profile import profile_root
            return profile_root() / "Examples"
        return None

    def open_concise(self):
        """Open an editable copy, with no write target in the installed resources."""
        w = self.window
        if w.busy or not self.confirm_discard():
            return False
        started = perf_counter()
        log.info("opening compact examples")
        doc = documents.read_document(resource_path(CONCISE_BOOK))
        self._assign(doc, title_key="concise_book")
        w.choose("范围选择", 1)
        w.editor.text.focus_set()
        w.status("contest_hint")
        w.render()
        log.info("compact examples loaded questions=%d runs=0 elapsed=%.5f",
                 len(w.navigator.items), perf_counter()-started)
        return True

    def load_teaching(self, index, *, check=True):
        w = self.window
        if not w.busy and self.confirm_discard():
            started = perf_counter()
            log.info("teaching example load start index=%d check=%s", index, check)
            mode, text = teaching_sample(index, w.language)
            self._assign(documents.Document(text, mode), title_key=SAMPLES[index][0])
            w.choose("范围选择", 1)
            if check:
                w.check()
            log.info("teaching example load complete index=%d questions=%d check=%s elapsed=%.5f",
                     index, len(w.navigator.items), check, perf_counter()-started)
            return True
        return False

    def open_contest(self):
        if not self.window.busy and self.confirm_discard():
            self._contest_copy()

    def _contest_copy(self):
        """Start with an editable copy. Do not register the shipped file as a save target."""
        log.info("opening contest examples")
        doc = documents.read_document(resource_path(CONTEST_BOOK))
        w = self.window
        self._assign(doc, title_key="contest_title")
        w.choose("范围选择", 1)
        w.editor.text.focus_set()
        w.status("contest_hint")
        w.render()
        log.info("contest examples loaded questions=%d runs=0", len(w.navigator.items))

    def load_sample(self, index):
        w = self.window
        if index < 0 or not self.confirm_discard():
            return
        books = (ADVANCED_BOOK,MULTI_BOOK,ADAPTIVE_BOOK)
        if index >= len(SAMPLES)+len(books):
            from .prediction_examples import prediction_example_bundles
            from .prediction_desktop import open_example
            bundles = prediction_example_bundles(w.language)
            offset = index-len(SAMPLES)-len(books)
            item = bundles[offset]
            open_example(self, item)
            w.choose("范围选择", 1)
        elif len(SAMPLES) <= index < len(SAMPLES)+len(books):
            selected = books[index-len(SAMPLES)]
            self._assign(documents.Document(selected))
            w.choose("范围选择", 1)
        else:
            mode, source = sample(index)
            self._assign(documents.Document(source, mode))
            w.choose("范围选择", 0)
        w.check()

    def _types(self):
        t = self.window.t
        return [(t("model"), ("*.mp", "*.mparam")), (t("book"), "*.mpbook")]

    def open(self):
        if self.confirm_discard():
            name = filedialog.askopenfilename(parent=self.root, title=self.window.t("open_model"),
                                               filetypes=self._types())
            if name:
                self.load_path(name)

    def open_folder(self):
        """Open only the directory that owns the current on-disk document."""
        from .result_archive import open_containing_folder
        path = self.path
        if not path:
            return
        log.info("opening current script directory")
        if not open_containing_folder(path):
            self.window.status("script_folder_error")
            log.warning("current script directory unavailable")

    def load_path(self, path):
        doc = documents.read_document(path)
        self._assign(doc, Path(path))
        self.window.status("loaded")
        self.window.render()
        self.remember(path)

    def remember(self, path):
        try:
            self.window.refresh_recent(recent.update_recent("record", model=Path(path).absolute()))
        except Diagnostic as issue:
            log.warning("file opened or saved but recent list unavailable code=%s", issue.code)
            self.window.status("recent_unavailable")

    def open_recent(self, path):
        # Do not trust an item from a stale dropdown or from a previous profile.
        current = recent.read_recent()
        self.window.refresh_recent(current)
        if not current.enabled or path not in current.paths:
            raise Diagnostic("E041")
        if self.confirm_discard():
            self.load_path(path)

    def _as_book(self, doc):
        w = self.window
        tables = {t.name: t for t in doc.tables}
        tables.update(self._imported)
        doc = replace(doc, tables=tuple(tables.values()))
        cursor = w.editor.offset()
        text = w.editor.text
        selected = ((w.editor.offset("sel.first"), w.editor.offset("sel.last"))
                    if text.tag_ranges("sel") else (0, 0))
        try:
            index = current_block(w.editor.read(), int(text.index("insert").split(".")[0]))
        except Diagnostic:
            index = 1
        view = documents.View(cursor, selected, index, "results" if w.result else "editor")
        history = list(doc.history)
        if w.result and w.result["action"] == "run" and w.result is not self._last_record:
            for row in w.result["blocks"]:
                if row["status"] not in ("completed", "limit", "cancelled", "failed"):
                    continue
                point = row.get("point") or row.get("best_candidate")
                params = tuple(zip(row["parameter_names"], point["parameters"], strict=True)) if point else ()
                if len(history) >= documents.MAX_HISTORY:
                    raise Diagnostic("E053", detail="history")
                history.append(documents.Snapshot(doc.input_digest, row["plan"]["algorithm"],
                                                  row["status"], row["fe"], params,
                                                  point["objective"] if point else None, row["index"]))
        return replace(doc, view=view, history=tuple(history))

    def save_path(self, path, *, overwrite=False):
        w = self.window
        path = Path(path)
        same = path == self.path
        source = original_endings(self.doc.source, w.editor.read())
        doc = replace(self.doc, source=source, mode=w.mode, view=documents.View())
        if path.suffix.lower() == ".mpbook":
            doc = self._as_book(doc)
        elif self.doc.view != documents.View() or doc.history or doc.tables:
            raise Diagnostic("E035", detail="book_required")
        saved = documents.save_document(path, doc, expected_digest=self.doc.digest if same else None,
                                        overwrite=overwrite and not same)
        self.path, self.doc = path, saved
        self._baseline = (visible_text(source), doc.mode)
        if path.suffix.lower() == ".mpbook":
            self._last_record = w.result
        w.file_label()
        w.commands.sync()
        w.status("saved")
        self.remember(path)
        return saved

    def save(self, save_as=False):
        w = self.window
        path = self.path
        book = w.mode == "expression" or bool(self.doc.history or self.doc.tables)
        if save_as or not path or (book and path.suffix.lower() != ".mpbook"):
            types = self._types()
            name = filedialog.asksaveasfilename(parent=self.root, title=w.t("save_model"),
                filetypes=types[1:] if book else types, defaultextension=".mpbook" if book else ".mp",
                confirmoverwrite=True)
            if not name:
                return
            path = Path(name)
        self.save_path(path, overwrite=True)

    def insert_table(self, statement, name=None):
        w = self.window
        source = w.editor.read()
        start, end = table_region(source, int(w.editor.text.index("insert").split(".")[0]))
        if name:
            # Read only the newly validated inline statement, not the rest of the editor.
            block = Block(Names("P4"))
            Statement(next(statements(statement)), block).read(first=True)
            existing = {t.name for t in self.doc.tables} | set(self._imported)
            stem, n = name[:110], 1
            label = stem
            while label in existing:
                n += 1
                label = f"{stem} ({n})"
            imported = documents.Table(label, tuple(block.columns), tuple(block.rows))
        if start != end:
            if not messagebox.askyesno("mathParam", w.t("replace_table"), parent=self.root, default="no"):
                return
        else:
            if start > 0 and source[start-1] != "\n":
                statement = "\n" + statement
            if end < len(source):
                statement += "\n"
        w.editor.change(start, end, statement)
        if name:
            self._imported[imported.name] = imported
        w.invalidate()

    def import_data(self):
        name = filedialog.askopenfilename(parent=self.root, title=self.window.t("load_data"),
                                         filetypes=[("CSV", "*.csv"), ("TSV", "*.tsv"), ("XLSX", "*.xlsx")])
        if name:
            self.import_path(Path(name))

    def import_path(self, path):
        path = Path(path)
        if path.suffix.lower() == ".xlsx":
            from .xlsx_values import import_sheet, sheet_names
            names = sheet_names(path)

            def insert(selected):
                self.insert_table(import_sheet(path, selected), selected)

            self.window.editor.offer_choices(names, insert)
        else:
            self.insert_table(documents.import_table(path), path.stem)

    def stored_tables(self):
        if self.window.busy or self.window.mode != "script":
            return
        sheets = {table.name: table for table in self.doc.tables}
        sheets.update(self._imported)
        if not sheets:
            self.window.status("no_result")
            return

        def insert(selected):
            table = sheets[selected]
            headers = ", ".join(chr(96) + name + chr(96) for name in table.columns)
            rows = [",".join("" if v is None else str(v) for v in row) for row in table.rows]
            self.insert_table("\n".join([f"table ({headers}) [", *rows, "]"]))

        self.window.editor.offer_choices(sheets, insert)

    def paste_table(self):
        self.insert_table(documents.parse_table(self.root.clipboard_get()), self.window.t("table"))

    def copy(self):
        w = self.window
        current = w.journal.selected()
        if not current:
            return
        value = report.as_text(current, w.language)
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        w.status("copied")
        log.info("copied result chars=%d", len(value))

    def export_path(self, path, *, overwrite=False):
        w = self.window
        if not w.access.allow("export"):
            return False
        self._write_report(path, overwrite=overwrite)
        return True

    def _write_report(self, path, *, overwrite=False):
        w = self.window
        current = w.journal.selected()
        if not current:
            raise Diagnostic("E055")
        if Path(path).suffix.lower() == ".txt":
            value = report.as_text(current, w.language)
        else:
            value = json.dumps(current if w.journal.index or current.get("session_only") else w.result, allow_nan=False, ensure_ascii=False, indent=2)
        documents.atomic_write(path, (value + "\n").encode("utf-8"), overwrite=overwrite)
        w.status("saved")

    def export(self):
        if self.window.journal.selected() and self.window.access.allow("export"):
            name = filedialog.asksaveasfilename(parent=self.root, title=self.window.t("save_report"),
                       filetypes=[("JSON", "*.json"), ("TXT", "*.txt")], defaultextension=".json",
                       confirmoverwrite=True)
            if name:
                self._write_report(name, overwrite=True)
                from .interactive_export import finish
                finish(self.window,name)
