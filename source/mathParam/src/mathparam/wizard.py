"""Formula and parameter projection for the PY880 model wizard."""
from . import authoring, form_examples
from .logging_api import get_logger
from .model import Diagnostic
from .panels import Panel
from .report import number

log = get_logger(__name__)
_TASKS = ("fit", "minimize", "maximize", "solve", "calculate")
_FIELDS = ("下界值", "上界值", "初值")


class Wizard(Panel):
    def __init__(self, form):
        super().__init__(form, "向导提示", "wizard")
        self.source = self.data.get("source", "")
        self.mode = self.data.get("mode", "script")
        self.block = self.data.get("block", 1)
        self.missing = self.data.get("missing", "error")
        self.base_dir = self.data.get("base_dir")
        self.input = self.ui["原始文本"].text
        self.output = self.ui["预览文本"].text
        for w in (self.input, self.output):
            w.configure(font=(self.family, 10), padx=12, pady=10, wrap="word", spacing3=3)
        self.enable_find(self.output)
        self.labels({"向导标题": "wizard", "任务提示": "task", "观测提示": "output_column",
                     "公式提示": "formula", "公式预览": "formula", "参数提示": "parameters",
                     "下界提示": "lower", "上界提示": "upper", "初值提示": "initial",
                     "参数预览": "parameters", "表格标题": "source", "差异标题": "preview",
                     "固化按钮": "confirm_parameters", "数值提示": "field_hint", "重置按钮": "reset",
                     "拆分按钮": "split_shared",
                     "应用按钮": "apply_change", "关闭按钮": "close", "查看帮助": "fs_help"})
        self.dropdown("编辑方式", [self.t("editing"), self.t("new")],
                      int(not self.source or bool(self.data.get("candidate"))))
        self.dropdown("建模任务", [self.t(key) for key in _TASKS])
        labels, self._example_indices = form_examples.options("wizard", self.t, include_current=True)
        self.dropdown("示例选择", labels, 0)
        self.example_index = None
        self._example_snapshot = None
        self.change = self.proposal = self.view = None
        self.form.ui["公式预览"].configure(text=self.t("preview"))
        self.form.ui["参数预览"].configure(text=self.t("preview"))
        self.reset()

    def bind_actions(self):
        self.help_controls({"下界提示": "tip_bounds", "上界提示": "tip_bounds", "下界值": "tip_bounds",
                            "拆分按钮": "split_shared_hint",
                            "上界值": "tip_bounds", "初值": "field_hint", "编辑方式": "editing",
                            "建模任务": "task", "观测列": "output_column", "公式输入": "formula_hint",
                            "参数选择": "parameters", "原始文本": "source", "预览文本": "preview_change",
                            "中文按钮": "keywords", "英文按钮": "keywords", "应用按钮": "apply_change",
                            "示例选择": "form_example_hint", "查看帮助": "wizard_examples_help"})
        self.bind({"编辑方式": self.reset, "建模任务": self.update_task,
                   "拆分按钮": self.split_shared,
                   "参数选择": self.update_values, "重置按钮": self.reset,
                   "公式预览": self.formula, "参数预览": self.parameter,
                   "固化按钮": self.declare, "中文按钮": lambda: self.keywords(True),
                   "英文按钮": lambda: self.keywords(False),
                   "示例选择": self.load_example, "查看帮助": self.show_help,
                   "应用按钮": self.apply, "关闭按钮": self.form.关闭窗口})

    @property
    def new(self):
        return self.ui["编辑方式"].current() == 1

    @property
    def task(self):
        return _TASKS[self.ui["建模任务"].current()]

    def reset(self):
        self.view = self.change = self.proposal = None
        self.status.configure(text=self.t("formula_hint"))
        self.enable(["应用按钮"], False)
        self.write(self.output, "")
        if self.source:
            try:
                self.view = authoring.inspect_source(
                    self.source, self.mode, self.block, missing=self.missing,
                    base_dir=self.base_dir,
                )
            except Diagnostic:
                if not self.new:
                    self.status.configure(text=self.t("readonly"))
        usable = self.view is not None and self.view.task in _TASKS
        task = self.view.task if usable else "fit"
        self.dropdown("建模任务", [self.t(key) for key in _TASKS], _TASKS.index(task))
        self.enable(["建模任务"], self.new)
        self.enable(["公式输入", "观测列", *_FIELDS], True)
        self.ui["公式输入"].set(self.view.formula if usable else "")
        self.ui["观测列"].set(self.view.target if usable else "")
        self.ui["表格标题"].configure(text=self.t("data" if self.new else "source"))
        if self.new:
            self.write(self.input, self.view.table if usable else "", editable=True)
        else:
            self.write(self.input, self.source)
            if usable:
                self.input.see(f"{self.view.line}.0")
        self.enable(["中文按钮", "英文按钮"], not self.new and usable and self.mode == "script")
        self.enable(["固化按钮"], not self.new and usable and bool(self.view.inferred))
        self.enable(["拆分按钮"], not self.new and usable and bool(self.view.splittable))
        self.names = self.view.editable if usable and not self.new else ()
        self.dropdown("参数选择", self.names)
        self.enable(["参数选择", "参数预览"], bool(self.names))
        self.update_values()
        self.update_task()
        if self.data.get("candidate") and self.new:
            view = authoring.inspect_source(self.data["candidate"], base_dir=self.base_dir)
            self.dropdown("建模任务", [self.t(key) for key in _TASKS], 0)
            self.update_task()
            self.ui["公式输入"].set(view.formula)
            self.ui["观测列"].set(view.target)
            self.write(self.input, view.table, editable=True)
            self.formula()

    def load_example(self, *_args):
        self._example_snapshot = None
        index = self.ui["示例选择"].current()
        if index <= 0:
            self.example_index = None
            self.dropdown("编辑方式", [self.t("editing"), self.t("new")],
                          int(not self.source or bool(self.data.get("candidate"))))
            self.reset()
            log.info("wizard example restored current document")
            return
        if index - 1 >= len(self._example_indices):
            return
        sample_index = self._example_indices[index - 1]
        source = form_examples.source(sample_index, self.lang)
        try:
            view = authoring.inspect_source(source, base_dir=self.base_dir)
        except Diagnostic as issue:
            self.status.configure(text=issue.code + "    " + self.t(issue.code))
            log.warning("wizard example rejected index=%s code=%s", sample_index, issue.code)
            return
        self.example_index = sample_index
        self.dropdown("编辑方式", [self.t("editing"), self.t("new")], 1)
        self.reset()
        self.dropdown("建模任务", [self.t(key) for key in _TASKS], _TASKS.index(view.task))
        self.ui["公式输入"].set(view.formula)
        self.ui["观测列"].set(view.target)
        self.write(self.input, view.table, editable=True)
        self.update_task()
        # The editable fields show just one formula. Keep declarations, other
        # equations, answers and solver settings from the complete example.
        self._example_snapshot = self._values()
        self._preview(new_source=source)
        log.info("wizard example loaded index=%s task=%s", sample_index, view.task)

    def show_help(self):
        self.write(self.output, form_examples.guide(
            "wizard", self.t, self.lang, self.example_index))
        log.info("wizard example help shown index=%s", self.example_index)

    def update_task(self):
        self.proposal = self.change = None
        self.enable(["应用按钮"], False)
        editable = self.new or bool(self.view and self.view.formula_editable)
        self.enable(["公式输入", "公式预览"], editable)
        self.enable(["观测列"], editable and self.task == "fit")
        self.input.configure(state="normal" if self.new and self.task == "fit" else "disabled")
        if not editable:
            self.status.configure(text=self.t("readonly"))
        elif self.new and self.task == "fit":
            self.status.configure(text=self.t("paste_hint"))

    def update_values(self):
        self.enable(_FIELDS, True)
        current = (None, None, None)
        if self.names:
            key = self.names[self.ui["参数选择"].current()]
            p = next(p for p in self.view.parameters if p.name == key)
            current = p.lower, p.upper, p.start
        for field, value in zip(_FIELDS, current, strict=True):
            self.ui[field].set("" if value is None else repr(value))
        self.enable(_FIELDS, bool(self.names))

    def _values(self):
        return (self.new, self.task, self.ui["参数选择"].current(),
                *(self.ui[k].get() for k in ("公式输入", "观测列", *_FIELDS)),
                self.input.get("1.0", "end-1c") if self.new else None)

    def _preview(self, change=None, new_source=None):
        self.change = change
        self.proposal = change.source if change is not None else new_source
        self.snapshot = self._values()
        view = (change.view if change is not None
                else authoring.inspect_source(new_source, base_dir=self.base_dir))
        diff = [self.t("parameters") + "    " + str(len(view.model.parameter_names))]
        for p in view.parameters:
            low = "−∞" if p.lower is None else number(p.lower, 17)
            high = "+∞" if p.upper is None else number(p.upper, 17)
            diff.append(f"{p.name}     {low} … {high}   {self.t('initial')} {number(p.start, 17)}")
        diff += ["", self.t("preview_change"), self.proposal]
        self.write(self.output, "\n".join(diff))
        changed = self.proposal != self.source or (self.new and self.mode != "script")
        self.enable(["应用按钮"], changed)
        self.status.configure(text=self.t("preview_change" if changed else "no_change"))

    def show_error(self, issue):
        self.proposal = self.change = None
        self.enable(["应用按钮"], False)
        super().show_error(issue)

    def formula(self):
        if self.new and self.example_index is not None and self._values() == self._example_snapshot:
            self._preview(new_source=form_examples.source(self.example_index, self.lang))
            return
        formula = self.ui["公式输入"].get()
        target = self.ui["观测列"].get() if self.task == "fit" else ""
        if self.new:
            table = self.input.get("1.0", "end-1c") if self.task == "fit" else ""
            new = authoring.new_model(self.task, formula, target=target, table=table)
            self._preview(new_source=new)
        else:
            self._preview(authoring.preview_formula(self.source, formula, self.mode, self.block,
                                                    target=target or None, missing=self.missing,
                                                    expected_digest=self.view.digest,
                                                    base_dir=self.base_dir))

    def parameter(self):
        name = self.names[self.ui["参数选择"].current()]
        self._preview(authoring.preview_parameter(self.source, name, *(self.ui[k].get() for k in _FIELDS),
                                                mode=self.mode, block=self.block,
                                                missing=self.missing, expected_digest=self.view.digest,
                                                base_dir=self.base_dir))

    def declare(self):
        self._preview(authoring.preview_declarations(self.source, self.mode, self.block,
                                                   missing=self.missing,
                                                   expected_digest=self.view.digest,
                                                   base_dir=self.base_dir))

    def split_shared(self):
        self._preview(authoring.preview_split_declarations(
            self.source, self.mode, self.block, missing=self.missing,
            expected_digest=self.view.digest, base_dir=self.base_dir))

    def keywords(self, chinese):
        self._preview(authoring.preview_keywords(self.source, chinese, self.mode, self.block, missing=self.missing,
                                                expected_digest=self.view.digest,
                                                base_dir=self.base_dir))

    def apply(self):
        if self.proposal is None or self.snapshot != self._values():
            raise Diagnostic("E041")
        if self.change:
            authoring.apply_change(self.source, self.change)
        self.form._返回数据 = dict(source=self.source, mode=self.mode, change=self.change, proposal=self.proposal)
        self.form.关闭窗口()
