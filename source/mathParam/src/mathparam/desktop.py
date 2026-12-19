"""Orchestrate the designer-owned main form. Numerical work never touches Tk."""
from functools import partial
import gc
from queue import Empty, SimpleQueue
import threading
from time import perf_counter
import tkinter as tk
from tkinter import messagebox
from tkinter import font as tkfont

from ttkbootstrap import Style

from . import chart, recent, report, _service as sdk, toolbox_profile
from pathlib import Path
from .help_view import HelpView
from .desktop_files import FileActions
from .editing import Editor, current_block
from .editor_actions import edit_comments, format_source, insert_parameter_code
from .hover import HoverHelp
from .examples import SAMPLES
from .i18n import LANGUAGES, choose_font, tr, verify_catalogs
from .logging_api import get_logger
from .model import Diagnostic
from .navigation import Navigator
from .editor_view import ScriptView
from .workbench_menu import Commands
from .session_log import SessionLog
from . import launch_book, interactive_export, live_results
from .search_editor import SearchEditor
from .report_edit import ReportEditor, reserve_scrollbars
from .column_edit import ColumnEditor
from .update_ui import UpdateController


log = get_logger(__name__)

_LABELS = {
    "保存本次结果按钮": "save_result", "保存所有结果按钮": "save_all",
    "向导按钮": "wizard", "分析按钮": "analysis",
    "新建按钮": "new", "打开按钮": "open", "保存按钮": "save", "另存按钮": "save_as",
    "撤销按钮": "undo", "重做按钮": "redo", "导入按钮": "load_data", "粘贴按钮": "paste_data",
    "详情按钮": "details", "复制按钮": "copy", "导出按钮": "export", "帮助按钮": "help",
    "检查按钮": "check", "运行按钮": "run", "停止按钮": "stop",
    "预算提示": "budget", "种子提示": "seed",
    "算法提示": "algorithm", "自动按钮": "reset_budget",
    "工作区按钮": "work_area", "实验按钮": "experiments", "结果表按钮": "variables_table",
}
_METHODS = ("auto", "oscillatory", "de", "annealing", "direct_search", "powell",
            "nelder_mead", "lbfgsb", "slsqp", "trf", "roots", "grid", "mixed", "profile", "mixed_de",
            "milp", "lattice", "root_once", "scout", "trf_scaled", "mpde",
            "jso", "lshade", "shade", "nl_shade_lbc", "l_srtde", "cma_es_ipop", "python")
_HINTS = {
    "代码块选择": "nav_help", "代码块标签": "nav_help", "代码块计数": "nav_help",
    "上块按钮": "previous_block", "下块按钮": "next_block",
    "工作区按钮": "overview_hint",
    "实验按钮": "experiment_hint", "结果表按钮": "table_hint",
    "新建按钮": "tip_new", "打开按钮": "tip_open", "保存按钮": "tip_save", "另存按钮": "tip_save_as",
    "向导按钮": "tip_wizard", "分析按钮": "tip_analysis",
    "输入方式": "tip_mode", "模型文本": "tip_editor",
    "导入按钮": "tip_import", "粘贴按钮": "tip_paste", "缺失策略": "tip_missing",
    "范围选择": "tip_scope", "检查按钮": "tip_check", "运行按钮": "tip_run", "停止按钮": "tip_stop",
    "详情按钮": "tip_details", "复制按钮": "tip_copy", "导出按钮": "tip_export",
    "数据图表": "tip_plot", "报告文本": "tip_preview", "Python按钮": "tip_python",
    "预算提示": "budget_hint", "预算值": "budget_hint", "自动按钮": "default_budget",
    "种子提示": "seed_hint", "种子值": "seed_hint", "算法选择": "method_hint", "算法提示": "tip_algorithm",
}
_OPTIONS = {
    "输入方式": ("model", "calculate"),
    "范围选择": ("all_blocks", "current_block"),
    "缺失策略": ("missing_error", "drop_row", "mask_response"),
}
_MISSING = ("error", "drop_row", "mask_response")


class Workbench:
    _debug_channel = None

    def __init__(self, form):
        self.form, self.ui = form, form.ui
        self.access = form.access
        self.language = "zh_CN"
        self.mode = "script"
        self.busy = False
        self.details = self.helping = False
        self.result = self.checked = self.requested = None
        self._closing = False
        self.child = None
        self.children = {}
        self.last_saved_path = None
        self._saving_all = False
        self._closing_children = False
        self._run_id = 0
        self._debug_breakpoints = {}
        self._edited_settings = set()
        self._suggested = {"预算值": str(sdk.DEFAULT_FE), "种子值": str(sdk.DEFAULT_SEED)}
        self._settings = {}
        self._setting_defaults = False
        self._method = "auto"
        self._custom_pending = False
        self.experiment_cache = None
        self._recent = None
        self._status = ("inspect_hint", "")
        self._chart_pending = None
        self._messages = SimpleQueue()
        self._cancel = threading.Event()
        self._repair = None
        self._live = self._snapshot = None
        self.colors = Style.get_instance().colors
        self.out = self.ui["报告文本"].text
        for key in ("报告文本", "模型文本"):
            reserve_scrollbars(self.ui[key])
        self.out.configure(wrap="none", padx=14, pady=9, spacing1=2, spacing3=2)
        self.canvas = self.ui["数据图表"]
        self.editor = Editor(self, self.ui["模型文本"].text, self.out, self.colors)
        self.navigator = Navigator(self)
        self.files = FileActions(self)
        self.updater = UpdateController(self)
        from .hint_settings import HintPolicy
        self.hint_policy = HintPolicy()
        self.hints = HoverHelp(form,policy=self.hint_policy)
        verify_catalogs()
        self._fonts = tkfont.families(root=form.root)
        self.family = choose_font(self.language,self._fonts)
        self.code_view = ScriptView(self)
        self.columns = ColumnEditor(self)
        self.report_editor = ReportEditor(self)
        self.search = SearchEditor(self)
        self._setup_panes()
        self.journal = SessionLog(self)
        self._help_content = self._topic_source = ""
        self._help_block = ""
        self._line_help = None
        self.help_view = HelpView(self)
        self._topic = "help"
        self._load_startup_settings()
        self.plot = chart.PlotController(self.canvas,self.language,self.family,self.colors,
                                         on_change=self._plot_update,on_error=self.status)
        self.plot.hint_policy = self.hint_policy
        self.commands = Commands(self)
        self.refresh_recent()
        self.switch_language(self.language)
        self.set_busy(False)

    def _setup_panes(self):
        from .pane_resize import install
        install(self)

    def _editor_selection(self):
        text = self.editor.text
        if text.tag_ranges("sel"):
            return self.editor.offset("sel.first"), self.editor.offset("sel.last")
        cursor = self.editor.offset()
        return cursor, cursor

    def comment_lines(self, comment=True):
        if self.busy:
            return False
        started = perf_counter()
        source = self.editor.read()
        start, stop = self._editor_selection()
        edit = edit_comments(source, start, stop, comment=comment)
        log.info("editor comment start add=%s selected=%s count=%d", comment, start != stop, edit.changed_lines)
        if not edit.changed_lines:
            self.status("comment_none")
            return False
        self.editor.change(edit.start, edit.stop, edit.after)
        self.invalidate()
        self.status("comment_done", f"   ·   {edit.changed_lines}")
        log.info("editor comment end added=%s lines=%d elapsed=%.6f",
                 comment, edit.changed_lines, perf_counter() - started)
        return True

    def format_editor(self):
        if self.busy:
            return False
        started = perf_counter()
        source = self.editor.read()
        result = format_source(source)
        log.info("editor format start chars=%d changed=%s skipped=%d",
                 len(source), result.changed, len(result.skipped_lines))
        if result.changed:
            self.editor.change(0, len(source), result.source)
            self.invalidate()
        skipped = ""
        if result.skipped_lines:
            skipped = ("   ·   " + self.t("format_skipped") + " " +
                       ", ".join(str(number) for number in result.skipped_lines))
        self.status("format_done" if result.changed else "format_unchanged", skipped)
        log.info("editor format end changed=%s skipped=%s elapsed=%.6f",
                 result.changed, list(result.skipped_lines), perf_counter() - started)
        return result.changed

    def insert_parameters(self):
        if self.busy or self.mode != "script":
            return False
        from F_参数插入.参数插入 import 参数插入
        source = self.editor.read()
        cursor = self.editor.offset()
        log.info("parameter dialog open chars=%d cursor=%d", len(source), cursor)
        self._param_dialog = 参数插入.显示(
            父窗口=self.form.root, 模态=True,
            输入数据=dict(language=self.language, source=source, cursor=cursor),
            回调函数=self._parameter_result,
        )
        return True

    def _parameter_result(self, message):
        data = message.get("数据") if isinstance(message, dict) else None
        log.info("parameter dialog closed accepted=%s", bool(data))
        if not data or self.busy:
            return
        source = self.editor.read()
        if source != data.get("source"):
            log.warning("parameter insert rejected: source changed")
            self.status("file_conflict")
            return
        edit, found = insert_parameter_code(source, int(data["cursor"]), list(data["lines"]))
        self.editor.change(edit.start, edit.stop, edit.after)
        self.invalidate()
        if not found:
            self.status("params_inserted_cursor")
            messagebox.showinfo(self.t("insert_params"), self.t("no_question_block"), parent=self.form.root)
        else:
            self.status("params_inserted", f"   ·   {len(data['lines'])}")
        log.info("parameter insert complete lines=%d under_question=%s", len(data["lines"]), found)

    def t(self, key):
        return tr(self.language, key)

    def _call(self, handler, *args):
        start = perf_counter()
        name = getattr(handler, "__name__", "control")
        log.debug("ui action start name=%s", name)
        try:
            return handler(*args)
        except Diagnostic as issue:
            log.warning("ui action rejected name=%s code=%s", name, issue.code)
            self.status("bound_table" if issue.detail == "bound_table" else
                        "file_conflict" if issue.code == "E041" else issue.code)
        except tk.TclError:
            log.exception("Tk action failed name=%s", name)
            self.status("paste_hint" if name == "paste_table" else "E057")
        except Exception:
            log.exception("ui action failed name=%s", name)
            self.status("E057")
        finally:
            log.debug("ui action end name=%s elapsed=%.5f", name, perf_counter()-start)

    def bind(self):
        f = self.files
        actions = {"保存所有结果按钮": self.save_all, "保存本次结果按钮": self.save_result, "新建按钮": f.new, "打开按钮": f.open, "保存按钮": f.save,
                   "向导按钮": self.wizard, "分析按钮": self.analysis,
                   "Python按钮": self.python_workspace, "自动按钮": self.reset_budget,
                   "工作区按钮": self.workspace, "实验按钮": self.experiment, "结果表按钮": self.table,
                   "另存按钮": partial(f.save, True), "撤销按钮": partial(self.editor.history, True),
                   "重做按钮": partial(self.editor.history, False), "导入按钮": f.import_data,
                   "粘贴按钮": f.paste_table, "详情按钮": self.toggle_details,
                   "复制按钮": f.copy, "导出按钮": f.export, "帮助按钮": self.toggle_help,
                   "检查按钮": self.check, "运行按钮": self.run, "停止按钮": self.stop}
        self.actions = actions
        for name, handler in actions.items():
            if name in self.ui:
                self.ui[name].configure(command=partial(self._call, handler))
        for key in (*_OPTIONS, "算法选择"):
            self.ui[key].configure(command=partial(self._call, self._select, key))
        self.editor.bind()
        self.navigator.bind()
        self.form.root.bind("<Control-Shift-I>", lambda e: self._call(f.stored_tables), add="+")
        self.form.root.bind("<Control-Shift-R>", lambda e: self._call(self.prepare_restart), add="+")
        self.form.root.bind("<Control-Shift-E>", lambda e: self._shortcut("实验按钮"), add="+")
        self.form.root.bind("<Control-Shift-O>", lambda e: self._shortcut("工作区按钮"), add="+")
        for name in ("预算值", "种子值"):
            field = self.ui[name].entry
            var = self._settings[name] = tk.StringVar(master=self.form.root, value=field.get())
            field.configure(textvariable=var)
            var.trace_add("write", lambda *args, key=name: self._manual_setting(key))
        for key, name in (("<Control-n>", "新建按钮"), ("<Control-o>", "打开按钮"),
                          ("<Control-s>", "保存按钮"), ("<F5>", "运行按钮"),
                          ("<F4>", "检查按钮"), ("<F1>", "帮助按钮")):
            self.form.root.bind(key, lambda e, n=name: self._shortcut(n), add="+")
        self.form.root.bind("<Alt-F4>", self._close_shortcut)
        # PlotController already coalesces Configure events. A second resize
        # handler here would rebind the result and refresh menus on every drag.

    def _close_shortcut(self, event):
        self.form.关闭窗口()
        return "break"

    def _shortcut(self, name):
        if name in self.ui:
            self.ui[name].invoke()
        elif not self.busy:
            self._call(self.actions[name])
        return "break"

    def choose(self, name, index):
        self.ui[name].set_selected_indices([index], silent=True)

    def _select(self, name):
        index = self.ui[name].current()
        if index < 0:
            return
        if not self.busy:
            if name == "输入方式":
                self.mode = ("script", "expression")[index]
                self.navigator.rebuild()
                self.choose("算法选择", 0)
                self._method = "auto"
                self.invalidate()
                self.set_busy(False)
            elif name == "算法选择":
                selected = _METHODS[index]
                if selected == "python":
                    self.choose(name, _METHODS.index(self._method))
                    self.python_workspace(custom=True)
                elif selected != self._method:
                    self._method = selected
                    self.invalidate()
                    self.check()
            else:
                self.invalidate()

    def switch_language(self, code):
        self._translate(code)

    def _translate(self, code):
        begin = perf_counter()
        self.language = code
        self.family = choose_font(code, self._fonts)
        for child in tuple(self.children):
            if getattr(child, "panel", None) is not None and hasattr(child.panel, "set_language"):
                child.panel.set_language(code)
            if getattr(child,"hint_dialog",False):
                child.panel.translate(code)
            for handler in ("translate_workbook", "translate_analysis", "translate_results", "translate_cards"):
                update = getattr(getattr(child, "panel", None), handler, None)
                if update:
                    update(code, self.family)
        for name, keys in _OPTIONS.items():
            control = self.ui[name]
            selected = max(0, control.current())
            labels = [self.t(k) for k in keys]
            control.set_items(labels, silent=True)
            self.choose(name, selected)
        for name, key in _LABELS.items():
            if name not in self.ui:
                continue
            text = self.t(key)
            size = 10 if len(text) <= 10 else 9
            self.ui[name].configure(text=text, font=(self.family, size))
        for name in _OPTIONS:
            self.ui[name].configure(font=(self.family, 10))
        menu = self.ui["算法选择"]
        menu.configure(font=(self.family, 10))
        menu.set_items([dict(text=report.method_title(k, self.language) + (" · Python" if k == "python" else ""),
                             user_data=k) for k in _METHODS], silent=True)
        self.choose("算法选择", _METHODS.index(self._method))
        hints = {name: self.t(key) for name, key in {**_LABELS, **_HINTS}.items()}
        hints["预算提示"] = hints["预算值"] = self.t("budget_hint") + "\n" + self.t("budget_examples")
        hints["算法选择"] += "\n" + self.t("tip_algorithm") + "\n" + self.t("custom_hint")
        hints["帮助按钮"] += "   F1"
        hints["撤销按钮"] += "   Ctrl+Z"
        hints["重做按钮"] += "   Ctrl+Y"
        hints["工作区按钮"] += "   Ctrl+Shift+O"
        hints["实验按钮"] += "   Ctrl+Shift+E"
        hints.update({"行号画布":self.t("nav_help"),"编辑位置":self.t("nav_help"),
                      "图面选择":self.t("plot_panel"),"图横列":self.t("plot_x_axis"),
                      "图纵列":self.t("plot_y_axis"),"报告选择":self.t("history_hint"),
                      "数据图表":self.t("plot_tip")})
        self.hints.set({name:value for name,value in hints.items() if name in self.ui}, self.family)
        self.navigator.translate()
        self.ui["使用提示"].configure(font=(self.family, 10))
        self.code_view.style()
        self.search.translate()
        self.commands.translate()
        if self.helping and self._topic == "help_topic" and self._line_help:
            self._help_content = self.help_view.explanation(self._topic_source, self._help_block, **self._line_help)
        elif self.helping and self._topic_source and self._topic in ("help_topic", "data_help"):
            self._help_content = self.help_view.explanation(self._topic_source, self._help_block)
        if self.helping and self._topic in ("pred_brief", "pred_full"):
            from .prediction_help import handbook
            self._help_content = handbook(code, self._topic == "pred_full")
        self.out.configure(font=(self.family, 10))
        for tag, size, bold, fg in (
            ("heading", 12, True, self.colors.fg), ("answer", 13, True, self.colors.primary),
            ("body", 10, False, self.colors.fg), ("formula", 10, True, self.colors.info),
            ("muted", 10, False, self.colors.secondary),
            ("error", 10, True, self.colors.danger)):
            self.out.tag_configure(tag, foreground=fg, font=(self.family, size, "bold" if bold else "normal"),
                                   spacing1=5 if bold else 1, spacing3=4 if bold else 2)
        self.report_editor.set_size(self.report_editor.size)
        self.file_label()
        if getattr(self.form,"workbench",None) is self:
            self.access.display()
        self.status(*self._status)
        self.render()
        log.info("desktop locale=%s elapsed=%.5f", code, perf_counter() - begin)

    def status(self, key, suffix=""):
        self._status = (key, suffix)
        if isinstance(suffix, int):
            suffix = f'   ·   {self.t("evaluations")} {suffix}'
        self.ui["使用提示"].configure(text=self.t(key)+suffix)

    def file_label(self, *, changed=None):
        dirty = self.files.dirty() if changed is None else changed
        title = ("* " if dirty else "") + self.files.display_name()
        if getattr(self,"document_title",None) != title:
            self.document_title = title
            if getattr(self.form, "workbench", None) is self:
                self.access.display()

    def _load_startup_settings(self):
        self._startup_error = None
        try:
            self.startup = launch_book.settings()
        except Diagnostic as issue:
            self._startup_error = issue
            self.startup = launch_book.Startup()
            log.exception("unable to read startup preference")

    def _open_default_starter(self):
        try:
            self.files.open_concise()
            return True
        except (OSError, Diagnostic):
            log.exception("bundled concise starter unavailable; using teaching fallback")
            try:
                self.files.load_teaching(0, check=False)
            except (OSError, Diagnostic):
                log.exception("teaching fallback unavailable")
            return False

    def _startup_failed(self):
        if not self._open_default_starter():
            log.error("startup fallback used the teaching example because the bundled starter is unavailable")
        self.status("start_missing")

    def initial(self):
        started = perf_counter()
        self.updater.start()
        log.info("desktop startup selection start configured=%s enabled=%s error=%s",
                 self.startup.configured, self.startup.enabled, self._startup_error is not None)
        if self._startup_error is not None:
            log.warning("startup preference rejected code=%s detail=%s",
                        self._startup_error.code, self._startup_error.detail)
            self._startup_failed()
        elif not self.startup.configured:
            log.info("startup preference absent; opening bundled concise copy")
            if not self._open_default_starter():
                self.status("start_missing")
        elif not self.startup.enabled:
            log.info("startup preference explicitly disabled; loading teaching example")
            self.files.load_teaching(0)
        elif launch_book.is_legacy_default_617(self.startup):
            log.info("legacy built-in 617 default adapted in memory; original left unchanged")
            if not self._open_default_starter():
                self.status("start_missing")
        else:
            try:
                self.load_startup(self.startup.script)
            except (OSError, Diagnostic):
                log.exception("configured startup file unavailable path=%s", self.startup.script)
                self._startup_failed()
        self.editor.text.focus_set()
        status = getattr(self, "_status", ("", ""))[0]
        log.info("desktop startup selection end status=%s questions=%d elapsed=%.5f",
                 status, len(self.navigator.items), perf_counter()-started)

    def load_startup(self, path):
        from .documents import read_document
        # Opening a book only reads the text; external tables wait for F4/F5.
        doc = read_document(path)
        # Use the revised teaching text only for the pristine, application-owned
        # previous edition. No user file or startup preference is overwritten.
        if (doc.digest in {
                "b8be0ae6a563a9015da8d2df9ebbf3702fe3f63b6931c69c13b6fec9fa316436",
                "0c331e486e15df3c01e5a03d5f283da3a1b5bad0693a84508c7bbd2b1c063ea4",
                "4bd0da810c1c7b38dc0484c5a5031ced68fbfb92bd57eaaf32e8ec68e0e6a5cb",
                "25efef3b4f8b32d998c8e177bd6c2cd77239545b1e9168ae459f4d74ca4f84da",
                "3bd72b3a0355b9642d241ca1401db7d735baaa6717f8d522976cb9550687b78d",
                "56a1b1a4622dcfb1be2e9c162c00269c0a4191dec9083e0325fc56971fc6d907",
                "75cd5fa452b007893c1bd6e9c609a727251eadb92d28cca8e42822356b3a9467",
            }
                and Path(path).resolve() == (toolbox_profile.profile_root()/"Examples"/"启动-关键字精编.mp").resolve()):
            self.files.open_concise()
            log.info("opened updated bundled book in place of the unchanged previous edition")
            return
        self.files._assign(doc, Path(path))
        self.status("loaded")
        self.render()
        log.info("loaded startup text questions=%d runs=0",len(self.navigator.items))

    def open_suite(self):
        if self.startup.suite and self.files.confirm_discard():
            self.load_startup(self.startup.suite)

    def editor_changed(self):
        if self.busy:
            return
        if self.result and self.commands.statements.preserve():
            self.checked = None
            self.file_label()
            self.code_view.refresh()
            return
        # Never reconfigure the toolbar or rebuild the result pane on every letter.
        if self.result is not None or self.helping or self.checked is not None or self.journal.index:
            self.invalidate()
        else:
            # The outline refresh will compare the full text once after typing pauses.
            self.file_label(changed=True if self.mode=="script" else None)
            self.status("check_again")
        self.code_view.refresh()

    def can_analyze(self):
        return not self.journal.index and bool(self.result and any(
            (r.get("point") or r.get("best_feasible")) and r.get("status") in ("completed","limit")
            and r.get("task") in {"fit","minimize","maximize","solve"}
            and "integrator" not in r.get("plan",{}) for r in self.result["blocks"]))

    def set_busy(self, busy):
        self.busy = busy
        if busy:
            self.columns.clear()
        self.search.enable(busy)
        state = "disabled" if busy else "normal"
        control = self.editor.text
        if str(control.cget("state")) != state:
            control.configure(state=state)
        for name in (*_OPTIONS, "预算值", "种子值", "算法选择", "报告选择"):
            if name == "范围选择":
                continue
            allowed = not busy and (self.mode=="script" or name not in ("算法选择","缺失策略"))
            if name in ("种子值","预算值","Python按钮"):
                self.ui[name].configure(state=state)
            else:
                self.navigator._state(name,allowed)
        for name in _LABELS:
            if not name.endswith("按钮") or name not in self.ui:
                continue
            enabled = not busy
            if name == "停止按钮":
                enabled = busy
            elif name == "详情按钮":
                enabled = not busy and self.journal.selected() is not None
            elif name == "保存所有结果按钮":
                enabled = not busy and bool(self.journal.entries) and not self._saving_all
            elif name == "保存本次结果按钮":
                selected = self.journal.selected() or {}
                enabled = not busy and selected.get("action")=="run" and bool(selected.get("blocks"))
            elif name == "结果表按钮":
                enabled = not busy and bool((self.journal.selected() or {}).get("blocks") or self.files.doc.history)
            self.ui[name].configure(state="normal" if enabled else "disabled")
        self.navigator.enable()
        self.commands.sync_plot()

    def refresh_recent(self, state=None):
        try:
            self._recent = state if state is not None else recent.read_recent()
        except Diagnostic as exc:
            log.warning("recent list unavailable code=%s", exc.code)
            self._recent = None

    def clear(self):
        self.result = self.checked = self.requested = None
        self.journal.clear_current()
        self._restart = None
        self.details = self.helping = False
        self.editor.mark(None)
        self.status("inspect_hint")
        self.render()

    def invalidate(self):
        if self.busy:
            return
        self.file_label()
        was_result = self.result is not None and self.result.get("action") == "run"
        self.clear()
        self.set_busy(False)
        self.status("stale" if was_result else "check_again")

    def _manual_setting(self, name):
        # A deliberate entry equal to the old default must survive a method switch.
        if not self._setting_defaults:
            self._edited_settings.add(name)
            self.form.after_idle(self._settings_changed)

    def _settings_changed(self):
        if self.requested and not self.busy:
            try:
                if self._payload() == self.requested:
                    return
            except Diagnostic:
                pass
            self.invalidate()

    def _show_settings(self, result):
        for name, key in (("预算值", "max_fe"), ("种子值", "seed")):
            if name not in self._edited_settings and key not in (self.requested or {}) and key in result:
                self._automatic_setting(name, result[key])

    def _automatic_setting(self, name, value):
        self._setting_defaults = True
        try:
            self._suggested[name] = str(value)
            self.ui[name].set(self._suggested[name])
        finally:
            self._setting_defaults = False

    def reset_budget(self):
        if not self.busy:
            self._edited_settings.discard("预算值")
            self._automatic_setting("预算值", self._suggested["预算值"])
            self.invalidate()
            if self.editor.read().strip():
                self.check()

    def _payload(self):
        self.navigator.flush()
        source = self.editor.read()
        options = {"version": 1, "source": source, "mode": self.mode}
        for key, name in (("max_fe", "预算值"), ("seed", "种子值")):
            value = self.ui[name].get().strip()
            if not value.isascii() or not value.isdigit() or len(value) > 16:
                raise Diagnostic("E052", detail=key)
            # Panel defaults do not override declared model controls.
            if value != self._suggested[name] or name in self._edited_settings:
                options[key] = int(value)
        if self.mode == "script":
            from .tablefile import has_tables
            if self.files.path and (has_tables(source) or "predict" in source.lower() or "预测入口" in source):
                options["base_dir"] = str(self.files.path.absolute().parent)
            if self._method != "auto":
                options["method"] = self._method
            options["missing"] = _MISSING[max(self.ui["缺失策略"].current(), 0)]
            if self.ui["范围选择"].current() == 1:
                if self.navigator.valid and self.navigator.items and source == self.navigator.source:
                    options["block"] = self.navigator.position() + 1
                else:
                    line = int(self.editor.text.index("insert").split(".")[0])
                    options["block"] = current_block(source, line)
        if getattr(self, "_restart", None) is not None:
            options["restart"] = self._restart
        return options

    def prepare_restart(self):
        if self.busy or not self.result or len(self.result["blocks"]) != 1:
            self.status("run_first")
            return
        row = self.result["blocks"][0]
        from .strategy import METHODS
        if row.get("plan", {}).get("algorithm") not in {
                METHODS[k] for k in ("mpde", "trf", "trf_scaled", "slsqp", "de", "annealing", "direct_search",
                                     "powell", "nelder_mead", "lbfgsb", "oscillatory",
                                     "jso", "lshade", "shade", "nl_shade_lbc", "l_srtde", "cma_es_ipop")}:
            self.status("restart_unsupported")
            return
        self._restart = sdk.restart_from(row)
        self.check()

    def save_all(self):
        from .interactive_export import save_session_dialog
        if not self.busy and not self._saving_all and self.journal.entries and self.access.allow("export"):
            return save_session_dialog(self)

    def save_result(self):
        if not self.access.allow("export"):
            return
        capture = interactive_export.capture(self)
        copies, panels = [], []
        for child in self.children:
            panel = child.panel
            if capture and getattr(panel, "capture", {}).get("result") is capture["result"]:
                copies.extend(panel.edits())
                panels.append(panel)
        saved = interactive_export.save_dialog(self,capture,edits=tuple(copies))
        if saved:
            for panel in panels:
                panel.mark_saved()
        return saved

    def hint_settings(self):
        from F_提示设定.提示设定 import 提示设定
        for child in self.children:
            if getattr(child,"hint_dialog",False):
                child.root.deiconify()
                child.root.lift()
                child.root.focus_set()
                return
        self._open_child(提示设定,dict(owner=self,language=self.language))

    def _open_child(self, cls, payload):
        # Each non-modal child owns a snapshot. Different windows can be closed in any order.
        ticket = (self.files.doc, self._run_id, self.mode, self.editor.read(), self.journal.selection_key())
        child = cls.显示(父窗口=self.form.root, 模态=False, 输入数据=dict(payload,access=self.access,session_log=self.journal,
                                                   hint_policy=self.hint_policy),
                       回调函数=self._returned)
        self.children[child] = ticket
        self.child = child
        log.info("opened nonmodal form=%s count=%d", cls.__name__,len(self.children))

    def wizard(self, candidate=None):
        if self.busy:
            return
        from F_模型向导.模型向导 import 模型向导
        source = self.editor.read()
        try:
            block = current_block(source, int(self.editor.text.index("insert").split(".")[0]))
        except Diagnostic:
            block = 1
        payload = dict(language=self.language, source=source, mode=self.mode, block=block,
                       candidate=candidate, missing=_MISSING[max(0, self.ui["缺失策略"].current())])
        if self.files.path:
            payload["base_dir"] = str(self.files.path.absolute().parent)
        self._open_child(模型向导, payload)

    def formula_search(self):
        if self.busy:
            return
        from F_快速公式拟合搜索.快速公式拟合搜索 import 快速公式拟合搜索
        source = self.editor.read()
        try:
            block = current_block(source, int(self.editor.text.index("insert").split(".")[0]))
        except Diagnostic:
            block = 1
        payload = dict(language=self.language, source=source, mode=self.mode, block=block,
                       missing=_MISSING[max(0, self.ui["缺失策略"].current())],
                       append_script=self.append_formula_script)
        self._open_child(快速公式拟合搜索, payload)

    def append_formula_script(self, script):
        """Append a complete native formula-refinement block without running it."""
        started = perf_counter()
        if not isinstance(script, str) or not script.strip():
            raise ValueError("append_formula_script requires a non-empty script")
        try:
            source = self.editor.read()
            separator = "" if not source else ("\n" if source.endswith("\n") else "\n\n")
            if source.endswith("\n\n"):
                separator = ""
            offset = self.editor.offset("end-1c")
            self.editor.change(offset, offset, separator + script, focus=True)
            log.info(
                "formula refinement appended chars=%d total=%d elapsed=%.4f",
                len(script), len(self.editor.read()), perf_counter() - started,
            )
            return True
        except Exception:
            log.exception("formula refinement append failed elapsed=%.4f", perf_counter() - started)
            raise

    def analysis(self):
        if self.busy:
            return
        if not self.result or not self.requested or self._payload() != self.requested:
            self.status("run_first")
            return
        rows = [dict(r, point=r.get("point") or r.get("best_feasible")) for r in self.result["blocks"]
                if (r.get("point") or r.get("best_feasible")) and r["status"] in ("completed","limit")
                and r.get("task") in {"fit", "minimize", "maximize", "solve"}
                and "integrator" not in r.get("plan", {})]
        if not rows:
            self.status("run_first")
            return
        self.open_analysis(rows, self.requested)

    def open_analysis(self, rows, request, *, parameter_profile=False):
        from F_结果分析.结果分析 import 结果分析
        payload = dict(language=self.language, blocks=rows, payload=request,
                       parameter_profile=parameter_profile)
        self._open_child(结果分析, payload)

    def python_workspace(self, custom=False):
        if self.busy:
            return
        from .python_env import default_runtime_dir
        if not (default_runtime_dir() / "runtime.json").is_file():
            log.info("optional Python runtime missing")
            messagebox.showinfo(self.t("parts_python"), self.t("parts_missing"), parent=self.form.root)
            return
        reviewed = (self.checked and self.requested and self.result and self.result.get("ok")
                    and self._payload() == self.requested)
        if custom and not reviewed:
            self._custom_pending = True
            self.check()
            return
        from F_Python工作区.Python工作区 import Python工作区
        data = dict(language=self.language, custom=custom)
        if reviewed:
            data.update(payload=self.requested, confirmed=self.checked, model=self.result["blocks"])
        self._open_child(Python工作区, data)

    def workspace(self):
        if self.busy:
            return
        from F_工作区管理.工作区管理 import 工作区管理
        self._open_child(工作区管理, dict(language=self.language))

    def table(self, view=None):
        if self.busy:
            return
        from F_结果表.结果表 import 结果表
        entry = self.journal.selected_entry()
        data = dict(language=self.language, view=view, capture=interactive_export.capture(self),
                    session_sheets=entry.sheets if entry else (),
                    blocks=(self.journal.selected() or {}).get("blocks", ()),
                    history=self.files.doc.history,
                    digest="" if self.files.dirty() else self.files.doc.input_digest)
        self._open_child(结果表, data)

    def experiment(self):
        if self.busy or self.mode != "script":
            return
        from F_算法实验.算法实验 import 算法实验
        payload = self._payload()
        if "restart" in payload:
            self.status("check_again")
            return
        locked = toolbox_profile.disabled_toolboxes()
        cache = self.experiment_cache
        if cache and (cache["source"] != payload["source"] or cache["missing"] != payload["missing"]
                      or cache["result"].get("table_files")
                      or cache["disabled"] != locked):
            cache = self.experiment_cache = None
        data = dict(language=self.language, payload=payload, cache=cache,
                    limit=self.ui["预算值"].get(), seed=self.ui["种子值"].get())
        self._open_child(算法实验, data)

    def _returned(self, message):
        ticket = self.children.pop(message["子窗口"],None)
        self.child = next(reversed(self.children),None)
        self.form.after_idle(gc.collect)
        data = message.get("数据")
        log.info("closed nonmodal form remaining=%d", len(self.children))
        if not data or self._closing_children or self._closing:
            return
        if (not ticket or self.busy or ticket[0] is not self.files.doc or
                ticket[1:] != (self._run_id,self.mode,self.editor.read(),self.journal.selection_key())):
            if data.get("workspace") and not self.busy:
                self._call(self._workspace_return,{})
            self.status("stale_child")
            return
        if data and data.get("workspace"):
            self._call(self._workspace_return, data)
        elif data and "experiment" in data:
            self.experiment_cache = data["experiment"]
            if "selected" in data:
                self._call(self._accept_trial, data["selected"])
        elif data and "python_result" in data:
            self._call(self._accept_python, data)
        elif data:
            self._call(self._accept_edit, data)

    def _workspace_return(self, data):
        self.refresh_recent()
        disabled = toolbox_profile.disabled_toolboxes()
        if any((row.get("plan", {}).get("toolbox") in disabled or
                (row.get("diagnostic", {}).get("detail") == "toolbox_disabled" and not disabled))
               for row in (self.result or {}).get("blocks", ())):
            self.invalidate()
        if data.get("recent_file"):
            self.files.open_recent(data["recent_file"])
        elif data.get("workspace_sample") is not None:
            self.files.load_teaching(int(data["workspace_sample"]))
        elif data.get("sample_drift"):
            self.files.load_teaching(next(i for i, sample in enumerate(SAMPLES) if sample[0] == "sample_drift"))

    def _accept_trial(self, trial):
        from .experiments import attach_result
        from .language import book_blocks
        payload = trial["payload"]
        source = self.editor.read()
        if (self.mode != "script" or not trial["converged"]
                or not trial["feasible"] or self.experiment_cache["disabled"] != toolbox_profile.disabled_toolboxes()):
            raise Diagnostic("E041")
        result = attach_result(source, trial, self.experiment_cache["result"], self._payload().get("base_dir"))
        index = payload["block"]
        blocks = book_blocks(source)
        if len(blocks) > 1:
            self.editor.text.mark_set("insert", f"{blocks[index-1][0]}.0")
            self.editor.text.see("insert")
        self.choose("范围选择", int(len(blocks) > 1))
        self._method = payload["method"]
        self.choose("算法选择", _METHODS.index(self._method))
        self.ui["预算值"].set(str(payload["max_fe"]))
        self.ui["种子值"].set(str(payload["seed"]))
        self._restart = None
        self.requested = self._payload()
        self.checked = None
        self.result = result
        self.commands.statements.remember(result, self.requested)
        elapsed = self.experiment_cache["timings"].get(trial["index"])
        self.journal.update({index:elapsed} if elapsed is not None else {}, record=False)
        self.details = self.helping = False
        self.editor.mark(None)
        self.set_busy(False)
        self.render()
        self.status("selected_trial", self.result["fe"])

    def _accept_python(self, data):
        if self.requested != data["payload"] or self._payload() != self.requested:
            raise Diagnostic("E041")
        self.result = data["python_result"]
        self.commands.statements.remember(self.result, self.requested)
        self.journal.update({}, record=False)
        self.checked = None  # F5 must preview the built-in plan again, never replay a script.
        self.details = self.helping = False
        self.set_busy(False)
        self.render()
        self.status("custom_result", self.result["fe"])

    def _accept_edit(self, data):
        from .authoring import apply_change
        if data.get("candidate"):
            self.form.after_idle(lambda: self._call(self.wizard, data["candidate"]))
            return
        old = self.editor.read()
        if old != data["source"] or self.mode != data["mode"]:
            raise Diagnostic("E041")
        change = data["change"]
        if change:
            apply_change(old, change)
            if not change.edits:
                return
            self.editor.change(change.start, change.end, change.after)
        else:
            if self.mode != "script" or self.files.path:
                if not self.files.confirm_discard():
                    return
                self.files.new_empty()
                old = ""
            self.editor.change(0, len(old), data["proposal"])
        self.invalidate()
        # Process Text's pending <<Modified>> before binding a fresh confirmation.
        self.form.after_idle(self.check)

    def check(self):
        if not self.busy:
            self._dispatch(False)

    def run(self):
        if not self.busy:
            self._dispatch(True)

    def _dispatch(self, run, *, probe=None, debug=False):
        try:
            payload = self._payload()
        except Diagnostic as exc:
            self._custom_pending = False
            self.clear()
            self.result = sdk.rejection(exc)
            self.status(exc.code)
            self.render()
            return
        if run and not self.access.allow("solve"):
            return
        if run and not probe and not debug and any(k in payload["source"].casefold() for k in
                ("saveresult", "savetable", "saveplot", "保存结果", "保存图形", "保存表格")):
            if not self.access.allow("export"):
                return
        if probe:
            payload["probe"] = probe
            payload["block"] = current_block(payload["source"], int(self.editor.text.index("insert").split(".")[0]))
            if self.result and self.requested and self.requested["source"] == payload["source"]:
                for row in self.result.get("blocks", []):
                    if row.get("index") == payload["block"] and row.get("prediction"):
                        point = row.get("point") or row.get("best_feasible")
                        if point:
                            payload["trial_at"] = point["parameters"]
        prior = self.checked if self.requested == payload else None
        self.requested = payload
        args = dict(payload, action="run" if run else "check")
        if run and prior:
            args["confirm"] = prior
        self._live = live_results.LiveResults() if run else None
        self._snapshot = None
        self.helping = self.details = False
        self.editor.items = []
        self.editor.mark(None)
        self.set_busy(True)
        self.status("running" if run else "check", " …")
        if run:
            self.render()
        self._run_id += 1
        self._cancel = threading.Event()
        if debug:
            from .debug_channel import DebugChannel
            self._debug_channel = DebugChannel(self._cancel, self._debug_breakpoints)
        # A caller can retain a modal after it closes. Collect cycles again when
        # handing over to the worker, never from a numerical callback.
        gc.collect()
        log.info("desktop request start id=%d action=%s", self._run_id, args["action"])
        thread = threading.Thread(target=_worker,
                                  args=(self._messages, self._run_id, args, self._cancel, self._live,
                                        self._debug_channel, self.language,
                                        self.files.output_folder()),
                                  name=f"mathParam-{self._run_id}", daemon=True)
        thread.start()
        self.form.after(20, self._poll)

    def stop(self):
        if self.busy:
            self._cancel.set()
            self.status("cancelled_request")
            log.info("desktop cancellation id=%d", self._run_id)

    def _poll(self):
        while True:
            try:
                serial, kind, data = self._messages.get_nowait()
            except Empty:
                break
            if serial != self._run_id:
                continue
            if kind == "analysis_progress":
                from .statement_workspace import label
                self.status("running", f'{label(self.language,"sa_menu")}  {data}')
                continue
            if kind == "trust":
                from .prediction_desktop import consent
                preview, response, ready = data
                try:
                    if not self._cancel.is_set() and not self._closing:
                        approved = bool(self._call(consent, self, preview))
                        if approved:
                            self.journal.freeze_files(preview)
                        if approved and self._debug_channel:
                            approved = bool(self._call(self._open_debug))
                        response.append(approved)
                except (OSError, Diagnostic):
                    log.exception("prediction source changed before approval")
                    self.status("file_conflict")
                    response.append(False)
                finally:
                    ready.set()
                continue
            self._live = self._snapshot = None
            memory = self.commands.statements
            if memory.pending:
                memory.complete(data[0])
                return
            self.result, times = data
            data = self.result
            memory.display = None
            memory.remember(data, self.requested)
            if self._debug_channel:
                summary = (report.describe_issue(data["diagnostic"], self.language) if data.get("diagnostic")
                           else self.t(report.reason_key(data["status"])) + f'    {data["fe"]} FE')
                self._debug_channel.finish(summary)
                self._debug_channel = None
            self.journal.update(times)
            self.checked = data.get("confirm")
            if data["status"] == "ready" or data.get("action") == "run":
                self._show_settings(data)
            self.set_busy(False)
            self.editor.mark(data.get("diagnostic"))
            self.render()
            if data["status"] == "ready":
                self.status("run_to_confirm" if data["requires_confirmation"] else "ready_to_run")
            else:
                self.status(report.reason_key(data["status"]), data["fe"])
            log.info("desktop request end id=%d state=%s fe=%d", serial, data["status"], data["fe"])
            if self._closing:
                self.form.after_idle(self.form.关闭窗口)
            elif self._custom_pending:
                self._custom_pending = False
                if data["status"] == "ready" and data.get("ok") and self.checked:
                    self._call(self.python_workspace, True)
            return
        if self.busy:
            if self._live is not None and not self._cancel.is_set():
                fresh = self._live.take()
                if fresh is not None:
                    self._snapshot = fresh
                    started = perf_counter()
                    try:
                        if self._suggested["预算值"] != str(fresh["limit"]) and "预算值" not in self._edited_settings:
                            self._automatic_setting("预算值",fresh["limit"])
                        self.status("running", fresh["fe"])
                        self.render()
                        if self._chart_pending is not None:
                            self.canvas.after_cancel(self._chart_pending)
                            self._paint()
                        # Keep the rendering duty cycle low even for expensive multi-panel plots.
                        self._live.interval = max(live_results.INTERVAL,min(4.,10*(perf_counter()-started)))
                    except Exception:
                        self._live.disabled = True
                        self._snapshot = None
                        log.exception("preview rendering stopped; solver remains active")
            self.form.after(50, self._poll)

    def _open_debug(self):
        from F_Python模型调试.Python模型调试 import Python模型调试
        self._open_child(Python模型调试, dict(language=self.language, channel=self._debug_channel))
        return True

    def _schedule_chart(self):
        if self._chart_pending is None:
            self._chart_pending = self.canvas.after_idle(self._paint)

    def _plot_update(self):
        if hasattr(self, "commands"):
            self.commands.sync_plot()

    def _paint(self):
        self._chart_pending = None
        result=self.journal.selected()
        row = next((r for r in result["blocks"] if not r.get("diagnostic")),None) if result else None
        if self._live is not None:
            row = self._snapshot["chart"] if self._snapshot else None
        elif self.commands.statements.display and not self.journal.index and result:
            selected = self.commands.statements.display
            row = next((r for r in result["blocks"] if r["index"]==selected["index"]),row)
        if row and row.get("presentation") and row.get("curve_data"):
            from .presentation import figures
            figures(row, self.language)
        changed = row is not self.plot._row
        entry = self.journal.selected_entry() if self._live is None else None
        image = entry.images[0] if entry and entry.images and not row.get("figures") else None
        self.plot.set_result(row,lang=self.language,family=self.family,colors=self.colors,preview=image)
        if row and changed and row.get("session_focus"):
            self.commands.statements.focus(row["session_focus"])
        self.commands.sync_plot()

    def toggle_details(self):
        if self.helping:
            self.search.open(False)
            return
        self.helping = False
        self.details = not self.details
        self.render()

    def display_help(self, text, key="help"):
        self._topic = key
        self._help_content = text
        self.helping = True
        self.render()

    def open_manual(self):
        from app_paths import resource_path
        import webbrowser
        path = resource_path("resources/help/zh_CN/index.html")
        log.info("opening local Chinese manual")
        try:
            if not path.is_file() or not webbrowser.open(path.resolve().as_uri(), new=2):
                self.status("manual_error")
                log.warning("manual or local viewer unavailable")
                return False
        except (OSError, webbrowser.Error):
            log.exception("manual open failed")
            self.status("manual_error")
            return False
        log.info("manual opened")
        return True

    def show_help(self, key="help_topic", *, position="insert"):
        self.help_view.location = None
        self._line_help = None
        self._help_block = ""
        if key in ("pred_brief", "pred_full"):
            from .prediction_help import handbook
            self._topic_source = ""
            self.display_help(handbook(self.language, key == "pred_full"), key)
            return
        editor = self.editor.text
        chosen = editor.get("sel.first","sel.last") if editor.tag_ranges("sel") else ""
        self._topic_source = ""
        if key == "help_topic":
            if chosen.strip() and (position == "insert" or
                    (editor.compare(position, ">=", "sel.first") and editor.compare(position, "<=", "sel.last"))):
                position = "sel.first"
            else:
                chosen = ""
            self._topic_source = chosen[:8192]
            self._help_block = self.help_view.current_block(position)
            line = self.help_view.current_line(position)
            if line.strip() and "\n" not in chosen:
                line_number, column = map(int,editor.index(position).split("."))
                in_python = any(region.open_line < line_number < region.close_line
                                for region in self.editor.python_folds())
                self._line_help = dict(line=line, column=column, selection=self._topic_source,
                                       in_python=in_python)
                answer = self.help_view.explanation(self._topic_source, self._help_block, **self._line_help)
                if answer:
                    self.display_help(answer, key)
                    return
        elif key == "data_help":
            self._topic_source = "tablefile table range detect fitRows fitWhere missing loss groupPlot slotPlot"
        elif key == "api_help":
            self.display_help(
                'mathParam --check "questions.mp[3]"\nmathParam --run "questions.mp[3]" --confirm <token>\n'
                'mathParam --json -\nmathParam --jsonl -\n\n'
                'from mathparam import sdk\n'
                'from pathlib import Path\n'
                'p = Path("questions.mp")\n'
                's = p.read_text(encoding="utf-8-sig")\n'
                'check = sdk.check(s, block=3, base_dir=str(p.parent))\n'
                'if check["ok"]:\n'
                '    result = sdk.run(s, block=3, base_dir=str(p.parent), confirm=check["confirm"])\n'
                '    print(result["status"], result["fe"])',key)
            return
        if self._topic_source:
            response=self.help_view.explanation(self._topic_source,self._help_block)
            if response:
                self.display_help(response,key)
                return
        self.display_help("","guide")

    def toggle_help(self):
        line = self.help_view.current_line()
        same = (self._line_help and self._line_help["line"] == line and
                self._line_help["column"] == int(self.editor.text.index("insert").split(".")[1]))
        if self.helping and not self.editor.text.tag_ranges("sel") and (same or not line.strip()):
            self.helping=False
            self.render()
        else:
            self.show_help()

    def apply_repair(self, event=None):
        if self._repair and not self.busy:
            source, offset = self._repair
            if self.editor.read() == source:
                self._repair = None
                self.editor.change(offset, offset, "*")
                self.invalidate()
        return "break"

    def _repair_hint(self, issue):
        if not issue or issue["code"] != "E012" or self.busy:
            return
        source = self.editor.read()
        line = issue["line"] - 1
        lines = source.split("\n")
        if not 0 <= line < len(lines):
            return
        char = issue["column"] - 1
        old = lines[line]
        if not (0 < char < len(old)) or len(old) > 1024:
            return
        self._repair = (source, sum(len(s)+1 for s in lines[:line]) + char)
        self.out.insert("end", "\n" + self.t("insert_multiply") + "    Ctrl+.\n", "heading")
        self.out.insert("end", old[:char] + "*" + old[char:] + "\n", ("apply", "answer"))
        self.out.insert("end", self.t("repair_hint") + "\n", "muted")
        self.out.tag_configure("apply", underline=True)
        self.out.tag_bind("apply", "<Button-1>", self.apply_repair)

    def render(self):
        self._repair = None
        self.editor.items = []
        self.out.configure(state="normal")
        self.out.delete("1.0", "end")

        def put(text, tag="body"):
            self.out.insert("end", str(text) + "\n", tag)

        self.journal.update()
        current = self.journal.selected()
        title = "preview"
        if self.helping and self._live is None:
            self.help_view.header()
        if self._live is not None:
            title = "running"
            if self._snapshot is None:
                put(self.t("running")+" …","heading")
            else:
                for text,tag in live_results.lines(self._snapshot,self.t):
                    put(text,tag)
        elif self.commands.navigation.viewing:
            title = "model_source"
            self.commands.navigation.render_source()
        elif self.helping and self._help_content:
            title = self._topic
            if title in ("pred_brief", "pred_full"):
                code = False
                for line in self._help_content.splitlines():
                    if line.startswith("```"):
                        code = not code
                        continue
                    heading = line.startswith(("**", "# ", "【")) or "、" in line[:4] or (
                        line[:1].isdigit() and ". " in line[:5])
                    tag = "formula" if code else "heading" if heading else "body"
                    put(line if code else line.replace("**", "").replace("`", ""), tag)
            else:
                put(self._help_content,"body")
        elif self.helping:
            title = "help"
            self.help_view.index()
            put(self.t("instructions"), "heading")
            for key, command in (("Ctrl+F1", "manual"), ("F1", "help_topic"),
                                 ("F9", "statement_execute"), ("F12","definition"), ("Alt+←","code_back"),
                                 ("Ctrl+[", "code_fold"), ("Ctrl+Shift+V", "memory"), ("F4", "check"), ("F5", "run"), ("Ctrl+K", "shortcut_words"),
                                 ("Ctrl+G", "find_block"), ("Ctrl+PageUp", "previous_block"),
                                 ("Ctrl+PageDown", "next_block"),
                                 ("Ctrl+Shift+I", "sheets"), ("Ctrl+.", "insert_multiply"),
                                 ("Ctrl+Shift+R", "warm_start"),
                                 ("Ctrl+Shift+E", "experiments"), ("Ctrl+Shift+O", "work_area"),
                                 ("Ctrl+M", "shortcut_functions"), ("Ctrl+S", "save")):
                put(f"{key}    {self.t(command)}")
            for key in ("help_comment", "help_insert_params", "help_format"):
                put(self.t(key))
            put(self.t("fs_title"), "heading")
            put(self.t("fs_help_text"))
        elif current is not None:
            if current.get("session_only"):
                title = "statement_result"
            elif current["action"] == "run":
                title = "history" if self.journal.index else "results"
            for text, tag in report.lines(current,self.language,details=self.details):
                put(text,tag)
            if not self.journal.index:
                self._repair_hint((self.result or {}).get("diagnostic"))
        elif self.files.doc.history:
            title = "history"
            for snap in reversed(self.files.doc.history):
                put(f"{snap.recorded_at[:19]}     {self.t(snap.status)}", "heading")
                put(snap.algorithm + f'    {self.t("evaluations")} {snap.fe}', "muted")
                put("\n".join(f"{name} = {report.number(v)}" for name, v in snap.parameters))
                if self.files.dirty() or snap.input_digest != self.files.doc.input_digest:
                    put(self.t("stale"), "error")
        else:
            put(self.t("enter_formula" if self.mode == "expression" else "inspect_hint"), "muted")
        if current and self.journal.index and not self.helping and self._live is None:
            entry = self.journal.selected_entry()
            if entry.source:
                put(self.t("model_source"), "heading")
                put(entry.source, "body")
        self.report_editor.reset()
        self.out.configure(state="disabled" if self.helping or self._live is not None else "normal",
                           wrap="word" if self.helping and not self.commands.navigation.viewing else "none")
        self.out.xview_moveto(0)
        self.out.yview_moveto(0)
        nav = self.commands.navigation
        if nav.viewing:
            target = nav.current
            nav._highlight(self.out, target.line + nav.offset, target.column, target.end)
        self.search.content_changed()
        self.commands.sync()
        self._schedule_chart()

    def close(self):
        if self._saving_all:
            self.status("session_saving")
            return False
        self.hints.dismiss()
        if not self._closing and not self.files.confirm_discard():
            return False
        if self.busy:
            self._closing = True
            self.stop()
            return False
        self._closing_children = True
        try:
            for child in tuple(reversed(self.children)):
                if child.关闭窗口() is False:
                    self._closing = False
                    return False
        finally:
            self._closing_children = False
        if not self.updater.close():
            return False
        self.search.close()
        self.columns.clear()
        if self._chart_pending is not None:
            self.canvas.after_cancel(self._chart_pending)
            self._chart_pending = None
        self.navigator.close()
        self.code_view.close()
        self.plot.close()
        return True


def _worker(messages, serial, payload, cancel, live, debug=None, language="zh_CN", output_dir=None):
    """Only the UI thread reads or writes Tk. Throttle display events, not evaluations."""
    active = None
    started = 0.
    times = {}

    def progress(event):
        nonlocal active, started
        if event["event"] == "analysis":
            messages.put((serial, "analysis_progress", event["analysis_count"]))
        if event["event"] in ("running","terminal"):
            now=perf_counter()
            if active is not None:
                times[active] = now-started
            active = event.get("block")
            started = now

    try:
        from .toolbox_profile import disabled_toolboxes
        disabled = disabled_toolboxes()
        source = payload["source"]
        result = None
        trust = None
        if payload["action"] in ("run","analyze") and ("predict" in source.lower() or "预测入口" in source):
            check = dict(payload, action="check")
            analysis = check.pop("analysis", None)
            preview = sdk.request(check, cancel=cancel,
                                  disabled_toolboxes=disabled, desktop_selection=True)
            if preview.get("requires_python"):
                if analysis:
                    preview["analysis_title"] = analysis["title"]
                response, ready = [], threading.Event()
                messages.put((serial, "trust", (preview, response, ready)))
                while not ready.wait(.1) and not cancel.is_set():
                    pass
                if response and response[0] and not cancel.is_set():
                    trust = preview["python_digest"]
                    payload.setdefault("confirm", preview["confirm"])
                else:
                    result = preview
                    log.info("desktop Python run declined id=%d", serial)
        if result is None:
            result = sdk.request(payload, cancel=cancel, notify=progress, disabled_toolboxes=disabled,
                                 desktop_run=live, trust_python=trust, debug=debug, desktop_selection=True,
                                 output_dir=output_dir, output_language=language, allow_absolute_output=True)
    except Exception:
        log.exception("worker failed id=%d", serial)
        result = sdk.rejection(Diagnostic("E057"))
    messages.put((serial,"terminal",(result,times)))
