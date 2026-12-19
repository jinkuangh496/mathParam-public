"""User-initiated management of recent paths and the built-in toolbox registration."""
from pathlib import Path
from tkinter import BooleanVar, messagebox

from . import form_examples, recent, toolbox_profile as toolbox
from .logging_api import get_logger
from .model import Diagnostic
from .panels import Panel
from .worksheet import Grid

log = get_logger(__name__)


class WorkspacePanel(Panel):
    def __init__(self, form):
        super().__init__(form, "管理状态", "work_area")
        self.history = Grid(self,"近期列表")
        self.history.set_details_columns([dict(key="model", title=self.t("model"), width=305),
                                          dict(key="kind", title=self.t("format"), width=135)])
        self.output = self.ui["扩展说明"].text
        self.path = self.ui["文件路径"].text
        for w in (self.output, self.path):
            w.configure(wrap="word", font=(self.family, 10), padx=10, pady=8, spacing3=2)
        self.enable_find(self.output)
        self.labels({"管理标题": "work_area", "刷新管理": "refresh", "近期标题": "recent_files",
                     "扩展标题": "toolboxes", "打开最近": "open", "移除最近": "remove_recent",
                     "清空最近": "clear_recent", "安装工具箱": "tb_install", "移除工具箱": "tb_uninstall",
                     "切换工具箱": "tb_disable", "修复工具箱": "restore_default",
                     "载入示范": "form_load_example", "查看帮助": "fs_help", "关闭管理": "close"})
        self.enabled = BooleanVar(master=form.root)
        self.ui["记住模型"].configure(text=self.t("remember_recent"), variable=self.enabled)
        self.dropdown("工具箱列表", ["calibration  ·  1"])
        self.ui["工具箱列表"].configure(state="disabled")
        labels, self._example_indices = form_examples.options("workspace", self.t)
        default_index = next((i for i, value in enumerate(self._example_indices)
                              if form_examples.source(value, self.lang).find("drift_reading") >= 0), 0)
        self.dropdown("示例选择", labels, default_index)
        self.example_index = self._example_indices[default_index]
        self.model = self.profile = self.damaged = None
        self.form._返回数据 = {"workspace": True}
        self.reload()

    def bind_actions(self):
        self.help_controls({"记住模型": "recent_hint", "近期列表": "recent_open_hint",
                            "文件路径": "recent_open_hint", "工具箱状态": "toolbox_change_hint",
                            "扩展说明": "toolbox_explain", "工具箱列表": "toolbox_explain",
                            "示例选择": "form_example_hint", "查看帮助": "workspace_examples_help",
                            "切换工具箱": "toolbox_change_hint", "打开最近": "recent_open_hint",
                            "修复工具箱": "toolbox_change_hint", "移除工具箱": "uninstall_confirm", **self.history.hints})
        self.bind({"刷新管理": self.reload, "记住模型": self.toggle_memory, "关闭管理": self.form.关闭窗口,
                   "示例选择": self.example_changed, "查看帮助": self.show_help,
                   "打开最近": self.open, "移除最近": lambda: self.recent_change("remove"),
                   "清空最近": lambda: self.recent_change("clear"), "安装工具箱": lambda: self.change("install"),
                   "切换工具箱": self.toggle, "移除工具箱": lambda: self.change("uninstall"),
                   "修复工具箱": self.restore, "载入示范": self.sample})
        self.history.callback = self.select

    def show_error(self, issue):
        self.reload()
        code = issue["code"]
        key = "file_conflict" if code == "E041" else code
        self.status.configure(text=code + "    " + self.t(key))

    def reload(self):
        self.status.configure(text=self.t("overview_hint"))
        try:
            self.model = recent.read_recent()
        except Diagnostic as error:
            self.model = None
            log.warning("recent history rejected code=%s", error.code)
            self.status.configure(text=self.t("recent_unavailable"))
        self._list()
        self._registration()

    def _list(self):
        paths = self.model.paths if self.model else ()
        self.enabled.set(bool(self.model and self.model.enabled))
        self.enable(["记住模型"], self.model is not None)
        self.enable(["清空最近"], bool(paths))
        self.history.set_items([dict(model=Path(p).name, kind=Path(p).suffix) for p in paths])
        if paths:
            self.history.select_index(0)
        self.select()

    def selected_path(self):
        selection = self.history.get_selected_indices()
        if self.model and selection and 0 <= selection[0] < len(self.model.paths):
            return self.model.paths[selection[0]]
        return None

    def select(self):
        path = self.selected_path()
        self.enable(["打开最近", "移除最近"], bool(path))
        self.write(self.path, path or self.t("recent_hint"))

    def toggle_memory(self):
        self.recent_change("enable" if self.enabled.get() else "disable")

    def recent_change(self, action):
        if not self.model:
            return
        path = self.selected_path()
        if action == "remove" and not path:
            return
        self.model = recent.update_recent(action, expected=self.model.digest, model=path)
        self._list()
        self.status.configure(text=self.t("saved"))

    def open(self):
        path = self.selected_path()
        if path:
            self.form._返回数据["recent_file"] = path
            self.form.关闭窗口()

    def _registration(self):
        self.damaged = None
        try:
            self.profile = toolbox.read_profile()
        except Diagnostic as issue:
            log.warning("toolbox registration rejected code=%s", issue.code)
            self.profile = None
            if issue.detail == "toolbox_profile_damaged":
                try:
                    self.damaged = toolbox.recovery_digest()
                except Diagnostic:
                    log.warning("cannot safely recover registration")
        state = self.profile.state if self.profile else None
        actions = self.profile.actions if self.profile else ()
        active = bool(self.profile and self.profile.enabled)
        self.enable(["安装工具箱"], "install" in actions)
        self.enable(["切换工具箱"], "enable" in actions or "disable" in actions)
        self.enable(["移除工具箱"], "uninstall" in actions)
        self.enable(["修复工具箱"], "restore" in actions or bool(self.damaged))
        needs_toolbox = (self.example_index is not None
                         and "drift_reading" in form_examples.source(self.example_index, self.lang))
        self.enable(["载入示范"], active if needs_toolbox else self.example_index is not None)
        self.ui["切换工具箱"].configure(text=self.t("tb_disable" if active else "tb_enable"))
        self.ui["修复工具箱"].configure(text=self.t("recover_profile" if self.damaged else "restore_default"))
        self.ui["工具箱状态"].configure(text=self.t("tb_"+state if state else "invalid_input"),
                                 font=(self.family, 9), bootstyle="success" if active else "danger")
        text = [self.t("toolbox_explain"), "drift_reading(x, dt, gain, zero, drift)",
                "gain × x + zero + drift × dt", self.t("toolbox_change_hint")]
        if not self.profile:
            text.insert(0, self.t("profile_error"))
        text.extend(("", form_examples.preview(self.example_index, self.t, self.lang)))
        self.write(self.output, "\n\n".join(text))

    def example_changed(self, *_args):
        index = self.ui["示例选择"].current()
        if 0 <= index < len(self._example_indices):
            self.example_index = self._example_indices[index]
        else:
            self.example_index = None
        self._registration()
        self.status.configure(text=self.t("overview_hint"))
        log.info("workspace example selected index=%s", self.example_index)

    def show_help(self):
        self.write(self.output, form_examples.guide(
            "workspace", self.t, self.lang, self.example_index))
        self.status.configure(text=self.t("work_area"))
        log.info("workspace example help shown index=%s", self.example_index)

    def _confirm(self, key):
        return messagebox.askyesno(self.t("toolboxes"), self.t(key), default="no", parent=self.form.root)

    def change(self, action):
        if not self.profile or action not in self.profile.actions:
            return
        if action == "uninstall" and not self._confirm("uninstall_confirm"):
            return
        toolbox.update_profile(action, expected_digest=self.profile.digest)
        self._registration()
        self.status.configure(text=self.t("saved"))

    def toggle(self):
        if self.profile:
            self.change("disable" if self.profile.enabled else "enable")

    def restore(self):
        if self.damaged:
            if self._confirm("recover_confirm"):
                toolbox.recover_profile(expected_digest=self.damaged, confirmed=True)
                self._registration()
                self.status.configure(text=self.t("saved"))
        else:
            self.change("restore")

    def sample(self):
        if self.example_index is None:
            return
        drift = "drift_reading" in form_examples.source(self.example_index, self.lang)
        if drift and not (self.profile and self.profile.enabled):
            self.status.configure(text=self.t("toolbox_missing"))
            return
        self.form._返回数据["workspace_sample"] = self.example_index
        if drift:
            self.form._返回数据["sample_drift"] = True
        log.info("workspace example accepted index=%s drift=%s", self.example_index, drift)
        self.form.关闭窗口()

    def close(self):
        self.hints.dismiss()
        return True
