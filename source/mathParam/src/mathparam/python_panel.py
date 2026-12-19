"""Designer-owned Python workspace. File operations never start a user program."""
from dataclasses import dataclass
import gc
from pathlib import Path
from queue import Empty, SimpleQueue
import threading
from time import perf_counter
from tkinter import BooleanVar, filedialog, messagebox

from app_paths import user_data_path

from . import python_env, python_process, report
from .logging_api import get_logger
from .model import Diagnostic
from .panels import Panel

log = get_logger(__name__)

_SCRIPT = """import numpy as np
from scipy.optimize import minimize

def loss(point):
    x, y = point
    return (x - 2)**2 + (y + 3)**2

result = minimize(loss, np.zeros(2), method="Powell")
print(result.x)
print(result.fun)
"""

_CUSTOM = """from scipy.optimize import minimize

def optimize(objective, *, x0, bounds, max_fe, seed):
    print(objective.names, x0)
    return minimize(
        objective, x0, method="Powell", bounds=bounds,
        options={"maxfev": max_fe},
    )
"""
_SAMPLES = (_SCRIPT, _CUSTOM)
_TOOLS = ("uv", "pip")
_KEYS = ("运行方式", "示例按钮", "新建脚本", "打开脚本", "保存脚本", "另存脚本", "信任代码",
         "包名文本", "安装工具", "超时秒数", "清空按钮")
_RUNTIME_KEYS = ("离线安装", "在线安装", "查看包")


@dataclass
class _Buffer:
    text: str
    baseline: str
    path: Path | None = None
    digest: str | None = None


def _work(events, cancel, action, env, options):
    """Only serializable values, a queue, a cancel flag and the verified profile cross threads."""
    started = perf_counter()
    last = 0.0

    def progress(used, _point):
        nonlocal last
        now = perf_counter()
        if now - last >= .10:
            last = now
            events.put(("progress", used))

    log.info("Python workspace start action=%s", action)
    try:
        if action == "environment":
            value = python_env.prepare_environment(user_data_path() / "Python")
        elif action == "list":
            value = python_env.list_packages(env)
        elif action == "install":
            value = python_env.install_package(env, cancel=cancel, **options)
        elif action == "algorithm":
            from .python_algorithm import run_algorithm
            from .toolbox_profile import disabled_toolboxes
            value = run_algorithm(env, cancel=cancel, progress=progress,
                                  disabled_toolboxes=disabled_toolboxes(), **options)
        else:
            value = python_process.run_script(env, cancel=cancel, **options)
        result = (action, value)
    except Diagnostic as exc:
        log.warning("Python workspace rejected action=%s code=%s", action, exc.code)
        result = ("error", (exc.code, exc.detail))
    except Exception:
        log.exception("Python workspace operation failed action=%s", action)
        result = ("error", ("E057", action))
    log.info("Python workspace end action=%s state=%s elapsed=%.4f", action, result[0], perf_counter()-started)
    events.put(result)


class PythonPanel(Panel):
    def __init__(self, form):
        super().__init__(form, "脚本状态", "python_workspace")
        self.source = self.ui["脚本代码"].text
        self.output = self.ui["输出文本"].text
        self.source.configure(undo=True, maxundo=200, wrap="none", font=("Consolas", 11),
                              padx=12, pady=10, spacing3=2, tabs=("2c",))
        self.output.configure(wrap="word", font=(self.family, 10), padx=12, pady=10, spacing3=2)
        self.buffers = [_Buffer(s, s) for s in _SAMPLES]
        self.mode = int(bool(self.data.get("custom")))
        self.env = self.trusted = self.result = None
        self.busy = self.closing = self.adopt = False
        self.events = SimpleQueue()
        self.labels({"脚本标题": "python_workspace", "示例按钮": "python_preset",
                     "新建脚本": "new", "打开脚本": "open", "保存脚本": "save", "另存脚本": "save_as",
                     "权限提示": "python_warning", "超时标签": "timeout_seconds",
                     "输出标签": "python_output", "清空按钮": "python_clear", "包名提示": "python_package",
                     "离线安装": "install_offline", "在线安装": "install_online", "查看包": "package_list",
                     "停止脚本": "stop", "采用结果": "use_custom", "关闭脚本": "close"})
        # The native ttk checkbutton gets its font from the theme, not a widget option.
        self.consent = BooleanVar(master=form.root, value=False)
        self.ui["信任代码"].configure(text=self.t("trust_code"), variable=self.consent)
        self.ui["权限提示"].configure(wraplength=740, justify="left")
        self.dropdown("运行方式", (self.t("python_script"), self.t("custom_method")), self.mode)
        self.dropdown("安装工具", _TOOLS)
        self._display()
        self.help_controls({"运行方式": "custom_hint", "脚本代码": "tip_python_source", "信任代码": "python_warning",
                            "脚本文件": "python_file", "超时秒数": "tip_timeout", "超时标签": "tip_timeout",
                            "运行脚本": "tip_python_run", "停止脚本": "python_stop", "输出文本": "python_output",
                            "包名文本": "package_hint", "包名提示": "package_hint", "安装工具": "install_tool",
                            "离线安装": "tip_python_install", "在线安装": "install_confirm",
                            "采用结果": "algorithm_contract", "查看包": "python_packages"})

    def bind_actions(self):
        self.bind({"运行方式": self.switch, "示例按钮": self.sample, "新建脚本": self.new,
                   "打开脚本": self.open, "保存脚本": self.save, "另存脚本": lambda: self.save(True),
                   "信任代码": self.trust, "清空按钮": lambda: self.write(self.output, ""),
                   "离线安装": lambda: self.install(False), "在线安装": lambda: self.install(True),
                   "查看包": self.packages, "停止脚本": self.stop, "运行脚本": self.run,
                   "采用结果": self.accept, "关闭脚本": self.form.关闭窗口})
        self.source.bind("<<Modified>>", self._modified, add="+")
        self.source.bind("<Tab>", self._indent)
        for key, name in (("<Control-s>", "保存脚本"), ("<Control-o>", "打开脚本"), ("<Control-n>", "新建脚本")):
            self.form.root.bind(key, lambda event, button=name: self._shortcut(button), add="+")
        self._start("environment")

    def _shortcut(self, button):
        if not self.busy:
            self.ui[button].invoke()
        return "break"

    def _indent(self, event):
        if not self.busy:
            self.source.insert("insert", " " * 4)
        return "break"

    def read(self):
        return self.source.get("1.0", "end-1c")

    def _dirty(self):
        return self.read() != self.buffers[self.mode].baseline

    def _discard(self):
        return messagebox.askyesno(self.t("python_workspace"), self.t("confirm_close"),
                                   parent=self.form.root, default="no")

    def _title(self):
        item = self.buffers[self.mode]
        name = item.path.name if item.path else self.t("new_script")
        self.ui["脚本文件"].configure(text=("* " if self._dirty() else "") + name,
                                     font=(self.family, 10, "bold"))

    def _revoke(self):
        self.trusted = None
        self.consent.set(False)

    def _modified(self, event=None):
        if not self.source.edit_modified():
            return
        self.source.edit_modified(False)
        trusted = self.trusted is not None
        self._revoke()
        self.result = None
        self._title()
        self._enable()
        if trusted:
            self.status.configure(text=self.t("script_changed"))

    def _display(self):
        item = self.buffers[self.mode]
        self._revoke()
        self.result = None
        self.write(self.source, item.text, editable=True)
        self.source.mark_set("insert", "1.0")
        self.source.edit_reset()
        self.source.edit_modified(False)
        self._title()
        self.ui["运行脚本"].configure(text=self.t("run_custom" if self.mode else "run_script"),
                                      font=(self.family, 10))
        self._instructions()
        self._enable()

    def _instructions(self):
        rows = []
        if self.env:
            versions = python_env.VERSIONS
            rows.append("    ·    ".join(f"{name} {versions[name.lower()]}" for name in ("Python", "uv", "pip")))
            rows.append(self.t("python_home") + "\n" + str(self.env.cwd))
        if self.mode:
            rows.extend([self.t("custom_hint"), self.t("algorithm_contract")])
            model = self.data.get("model", ())
            if len(model) != 1:
                rows.append(self.t("algorithm_required"))
            else:
                row = model[0]
                plan = row["plan"]
                rows.append(self.t(row["task"]) + "    ·    " + ", ".join(row["parameter_names"]))
                rows.append(f'{self.t("budget")}    {plan["max_fe"]}      {self.t("seed")}    {plan["seed"]}')
        else:
            rows.append(self.t("python_warning"))
        rows.append(self.t("package_hint"))
        self.write(self.output, "\n\n".join(rows))

    def _enable(self):
        idle = not self.busy
        ready = idle and self.env is not None
        self.enable(_KEYS, idle)
        self.enable(_RUNTIME_KEYS, ready)
        self.enable(["运行脚本"], ready and self.trusted is not None)
        self.enable(["采用结果"], idle and self.result is not None and self.mode == 1)
        self.enable(["停止脚本"], not idle and self.env is not None)
        self.source.configure(state="normal" if idle else "disabled")

    def new(self):
        if not self._dirty() or self._discard():
            self.buffers[self.mode] = _Buffer("", "")
            self._display()
            self.status.configure(text=self.t("new_script"))

    def sample(self):
        if not self._dirty() or self._discard():
            code = _SAMPLES[self.mode]
            self.buffers[self.mode] = _Buffer(code, code)
            self._display()
            self.status.configure(text=self.t("algorithm_example" if self.mode else "python_example"))

    def switch(self):
        index = self.ui["运行方式"].current()
        if index in (0, 1) and self.mode != index and not self.busy:
            self.buffers[self.mode].text = self.read()
            self.mode = index
            self._display()
            self.status.configure(text=self.t("python_loaded"))

    def _dialog(self, key):
        dialog = dict(parent=self.form.root, title=self.t(key),
                      filetypes=[(self.t("python_file"), "*.py")], defaultextension=".py")
        if self.env:
            dialog["initialdir"] = str(self.env.cwd)
        return dialog

    def open(self):
        if self._dirty() and not self._discard():
            return
        name = filedialog.askopenfilename(**self._dialog("open"))
        if name:
            source, digest = python_process.open_script(name)
            source = source.replace("\r\n", "\n").replace("\r", "\n")
            self.buffers[self.mode] = _Buffer(source, source, Path(name), digest)
            self._display()
            self.status.configure(text=self.t("python_loaded"))

    def save(self, another=False):
        item = self.buffers[self.mode]
        path = item.path
        if another or not path:
            selection = filedialog.asksaveasfilename(**self._dialog("save_as"), confirmoverwrite=True)
            if not selection:
                return
            path = Path(selection)
        source = self.read()
        digest = python_process.save_script(path, source,
            expected_digest=item.digest if path == item.path else None, overwrite=path != item.path)
        self.buffers[self.mode] = _Buffer(source, source, path, digest)
        self._title()
        self.status.configure(text=self.t("saved"))

    def trust(self):
        if self.consent.get():
            try:
                self.trusted = python_process.script_digest(self.read())
            except Diagnostic:
                self._revoke()
                raise
        else:
            self._revoke()
        self._enable()

    def run(self):
        if self.busy or not self.env or not self.permitted("python"):
            return
        source = self.read()
        if not self.trusted or self.trusted != python_process.script_digest(source):
            self._revoke()
            self._enable()
            self.status.configure(text=self.t("trust_code"))
            return
        raw = self.ui["超时秒数"].get().strip()
        if not (raw.isascii() and raw.isdigit() and len(raw) <= 4 and 1 <= int(raw) <= 3600):
            self.status.configure(text=self.t("timeout_seconds") + "    1 … 3600")
            return
        options = dict(source=source, trusted=self.trusted, timeout=int(raw))
        if self.mode:
            if len(self.data.get("model", ())) != 1 or not self.data.get("confirmed"):
                self.status.configure(text=self.t("algorithm_required"))
                return
            options.update(payload=self.data["payload"], confirmed=self.data["confirmed"])
        self.result = None
        self._start("algorithm" if self.mode else "script", options)

    def packages(self):
        self._start("list")

    def install(self, online):
        name = self.ui["包名文本"].get().strip()
        tool = _TOOLS[self.ui["安装工具"].current()]
        try:
            python_env._request(name)
        except Diagnostic:
            self.status.configure(text=self.t("invalid_package"))
            return
        if online and not messagebox.askyesno(self.t("install_online"),
                f'{tool}    ·    {name}\n\n{self.t("install_confirm")}\n\n{self.t("python_warning")}',
                parent=self.form.root, default="no"):
            return
        self._revoke()
        self.result = None
        self._start("install", dict(requirement=name, tool=tool, online=online))

    def _start(self, action, options=None):
        if self.busy:
            return
        self.busy = True
        self.cancel = threading.Event()
        self._enable()
        self.status.configure(text=self.t("runtime_check" if action == "environment" else "running") + " …")
        gc.collect()
        worker = threading.Thread(target=_work,
                                  args=(self.events, self.cancel, action, self.env, options or {}),
                                  name="mathParam-python", daemon=True)
        worker.start()
        self.form.after(35, self._poll)

    def stop(self):
        if self.busy:
            self.cancel.set()
            self.status.configure(text=self.t("stop_requested"))
            log.info("Python workspace stop requested")

    def _poll(self):
        try:
            event, value = self.events.get_nowait()
        except Empty:
            self.form.after(35, self._poll)
            return
        if event == "progress":
            if not self.cancel.is_set():
                self.status.configure(text=f'{self.t("running")}    ·    {self.t("evaluations")} {value}')
            self.form.after_idle(self._poll)
            return
        self.busy = False
        self.call(self._finish, event, value)
        self._enable()
        if self.closing:
            self.form.after_idle(self.form.关闭窗口)

    def _finish(self, event, value):
        if event == "environment":
            self.env = value
            self._instructions()
            key = "python_ready"
        elif event == "error":
            code, detail = value
            key = {"continuous_only": "algorithm_required", "single_block": "algorithm_required",
                   "toolbox_disabled": "toolbox_missing",
                   "python_consent": "script_changed", "python_requirement": "invalid_package"}.get(detail, code)
            if not self.env:
                key = "python_missing"
            self.write(self.output, code + "    " + self.t(key))
        elif event == "list":
            key = "python_packages"
            self.write(self.output, "\n".join(f"{name}=={version}" for name, version in value.items()))
        elif event == "install":
            key = "timed_out" if value["status"] == "timeout" else value["status"]
            package = value["tool"] + "    ·    " + value["requirement"]
            self.write(self.output, "\n".join([package, self.t(key), *value["packages"], value["output"]]))
        else:
            self.result = value.model_result
            key = value.status
            logs = [self.t(key) + f'    ·    {self.t("elapsed")}    {value.elapsed:.3f} s']
            if self.result is not None:
                logs.append(report.as_text(self.result, self.lang, details=False))
            if value.output:
                # Tk's Text widget only interprets LF as a line break.
                logs.append(value.output.replace("\r\n", "\n").replace("\r", "\n"))
            self.write(self.output, "\n\n".join(logs))
            from .session_panels import publish
            publish(self,"python","\n\n".join(logs))
        self.status.configure(text=self.t(key))

    def accept(self):
        if self.result and not self.busy and self.mode:
            self.adopt = True
            self.form.关闭窗口()

    def close(self):
        self.hints.dismiss()
        if self.busy:
            self.closing = True
            self.stop()
            return False
        self.closing = False
        self.buffers[self.mode].text = self.read()
        if any(b.text != b.baseline for b in self.buffers) and not self._discard():
            self.adopt = False
            return False
        if self.adopt and self.result:
            self.form._返回数据 = dict(python_result=self.result, payload=self.data["payload"])
        return True
