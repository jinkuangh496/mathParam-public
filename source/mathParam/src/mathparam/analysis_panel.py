"""Analysis controls operate on an immutable, already reviewed snapshot."""
import gc
from functools import partial
import json
import math
from queue import Empty, SimpleQueue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from ttkbootstrap import Style

from . import analysis_labels, analysis_view, documents, _service as sdk
from .analysis_controls import AnalysisTabs, ParameterGrid, size_results
from .analysis import DEFAULT_POINTS, MAX_POINTS, predictor_and_constants, regular_grid
from .discovery import discover
from .logging_api import get_logger
from .model import Diagnostic
from .panels import Panel
from .profile_panel import ProfileController, text as profile_text
from .report import number


log = get_logger(__name__)
_KINDS = ("predict", "sensitivity", "confidence", "slice", "surface", "discover",
          "parameter_sensitivity")
_GRID = ("横轴下限", "横轴上限", "取点个数")
_VECTORS = ("参数输入", "横坐标", "纵坐标")
_INPUTS = ("分析类型", "分析分块", "横变量", "纵变量", *_VECTORS, *_GRID)
_GRID_KINDS = ("predict", "slice", "surface")
_BASE_LABELS = {
    "分析标题": "analysis_title", "分块标签": "model", "开始分析": "run",
    "停止分析": "stop", "参数标签": "parameters", "候选标签": "candidates",
    "横变量提示": "x_axis", "纵变量提示": "y_axis", "横坐标提示": "x_values",
    "纵坐标提示": "y_values", "采用公式": "use_model",
    "横轴下限标签": "grid_low", "横轴上限标签": "grid_high", "取点个数标签": "grid_count",
    "导出分析": "export_data", "关闭分析": "close",
}


def _profile_requested(data):
    if not isinstance(data, dict):
        return False
    if data.get("parameter_profile"):
        return True
    payload = data.get("payload")
    return isinstance(payload, dict) and bool(payload.get("parameter_profile"))


def _initial_kind(data, row):
    if _profile_requested(data):
        return "parameter_sensitivity"
    return "predict" if row.get("task") == "fit" else "slice"


def _vector(value, limit=4096):
    from .documents import _finite_decimal
    if not value.strip():
        return []
    fields = value.split(",")
    if len(fields) > limit or len(value) > max(100_000, 28*limit):
        raise Diagnostic("E053")
    try:
        return [_finite_decimal(field.strip()) for field in fields]
    except (ArithmeticError, ValueError):
        raise Diagnostic("E034", detail="axis") from None


def _grid_values(low, high, count):
    if not count.strip().isascii() or not count.strip().isdecimal():
        raise Diagnostic("E052", detail="x_count")
    try:
        return regular_grid(documents._finite_decimal(low.strip()),
                            documents._finite_decimal(high.strip()), int(count.strip()))
    except (ValueError, ArithmeticError):
        raise Diagnostic("E052", detail="x_grid") from None


def _axis(domain, value):
    if domain["choices"]:
        return sorted(domain["choices"])[:30]
    if domain["kind"] == "binary":
        return [0, 1]
    if domain["kind"] in {"whole", "integer"}:
        start, stop = int(value)-5, int(value)+5
        if domain["lower"] is not None:
            start = max(start, math.ceil(domain["lower"]))
        if domain["upper"] is not None:
            stop = min(stop, math.floor(domain["upper"]))
        return list(range(start, stop+1))
    width = max(1.0, abs(value)*.5)
    a, b = value-width, value+width
    if domain["lower"] is not None:
        a = max(a, domain["lower"])
    if domain["upper"] is not None:
        b = min(b, domain["upper"])
    if not (math.isfinite(a) and math.isfinite(b) and a < b):
        return [value]
    return [a*(1-i/8)+b*(i/8) for i in range(9)]


class AnalysisPanel(Panel):
    def t(self, key):
        value = profile_text(self.lang, key)
        return analysis_labels.label(self.lang, key) if value is None else value

    def __init__(self, form):
        super().__init__(form, "分析状态", "analysis_title")
        self.busy = self.closing = False
        self._queue = SimpleQueue()
        self._cancel = threading.Event()
        self.value = None
        self._setting = self._grid_error = False
        self._bar_offset = 0
        self._profile_labels = False
        # Keep form.ui as the designer's physical widget registry. The
        # controller has its own active-page mapping for shared operations.
        self.ui = dict(form.ui)
        self.parameters = ParameterGrid(self)
        self.tabs = AnalysisTabs(self,_KINDS)
        self.ui["分析类型"] = self.tabs
        self._fields = {"参数输入":self.parameters}
        for name in (*_VECTORS[1:], *_GRID):
            var = self._fields[name] = tk.StringVar(master=form.root)
            for mapping in self.tabs.pages.values():
                if name in mapping:
                    form.ui[mapping[name]].entry.configure(textvariable=var)
            var.trace_add("write", lambda *_, field=name: self._changed(field))
        size_results(self.ui["分析分栏"])
        self.colors = Style.get_instance().colors
        self.output = self.ui["分析文本"].text
        self.canvas = self.ui["分析图"]
        self.output.configure(wrap="word", padx=12, pady=12, font=(self.family, 10), spacing3=4)
        self.rows = self.data.get("blocks", [])
        self.profile = ProfileController(self)
        self.labels(_BASE_LABELS)
        self._headings()
        self.dropdown("分析分块", [f'{r["index"]}   {r["title"] or self.t(r["task"])}' for r in self.rows])
        self.dropdown("分析候选", [])
        self.reset()

    def _headings(self):
        self.labels({"图形标题":"plot","报告标题":"results","还原参数":"analysis_restore",
                     "区间说明":"analysis_confidence_help","灵敏度说明":"sens_tip","比较说明":"use_training"})
        self.ui["区间标题"].configure(text="95%   "+self.t("confidence_interval"),font=(self.family,11,"bold"))
        for name in ("灵敏度说明","区间说明","比较说明"):
            self.ui[name].configure(font=(self.family,9))

    def translate_analysis(self, lang, family):
        """Refresh captions and measured results in place, preserving edited values and axes."""
        self.lang,self.family = lang,family
        self.form.root.title("mathParam    ·    "+self.t("analysis_title"))
        self.output.configure(font=(family,10))
        self.status.configure(font=(family,10))
        self.tabs.translate()
        self.parameters.widget.headers([self.t("param_name"),self.t("point_values")])
        self.labels(_BASE_LABELS)
        self._headings()
        if not self.rows:
            self.status.configure(text=self.t("run_first"))
            return
        self.dropdown("分析分块",[f'{r["index"]}   {r["title"] or self.t(r["task"])}' for r in self.rows],
                      self.ui["分析分块"].current())
        self._hints()
        if self.kind=="parameter_sensitivity":
            self.profile.translate()
        else:
            if self.kind=="sensitivity":
                if self.value:
                    names=[f"{name} = {number(v)}" for name,v in
                           zip(self.value["parameter_names"],self.value["parameters"],strict=True)]
                    self.dropdown("分析候选",[self.t("sens_all"),*names],self.ui["分析候选"].current())
                    groups=[analysis_view.group_name(g) for g in self.value["sensitivity_groups"]]
                    if len(groups)>1:
                        self.dropdown("横变量",[self.t("all"),*groups],self.ui["横变量"].current())
                if not self._curve:
                    self.dropdown("纵变量",[self.t("sens_normal"),self.t("sens_absolute")],
                                  self.ui["纵变量"].current())
            elif self.kind=="predict" and self.tables:
                table,_=self._axis_pairs[self.ui["横变量"].current()]
                responses=[r["column"] for r in table["responses"]]
                if len(responses)>1:
                    self.dropdown("纵变量",[self.t("all"),*responses],self.ui["纵变量"].current())
            elif self.kind=="discover" and self.value:
                self.dropdown("分析候选",[self.t(r["family"]) for r in self.value["candidates"]],
                              self.ui["分析候选"].current())
            if self.value:
                self.display()
                self.status.configure(text=self.t("completed"))
            elif self._grid_error:
                self._grid_message()
            else:
                self._intro()
        if self.busy:
            self.status.configure(text=self.t("running"))
        self._buttons()
        log.debug("translated analysis panel lang=%s kind=%s",lang,self.kind)

    def _hints(self):
        if self.kind == "parameter_sensitivity":
            self.profile.hints()
            return
        if getattr(self, "_profile_labels", False):
            self.labels(_BASE_LABELS)
            self._profile_labels = False
        sensitivity = self.kind == "sensitivity"
        self.labels({"候选标签": "parameters" if sensitivity else "candidates",
                     "横变量提示": "sens_response" if sensitivity else "x_axis",
                     "纵变量提示": "sens_metric" if sensitivity else "y_axis"})
        self.help_controls({"分析类型": "analysis_hint", "分析分块": "model",
                            "分析候选": "sens_tip" if sensitivity else "candidates",
                            "参数输入": "point_values", "横变量": self._captions["横变量提示"],
                            "纵变量": self._captions["纵变量提示"],
                            "横坐标": "tip_prediction", "纵坐标": "y_values",
                            "分析图": "sens_tip" if sensitivity else "tip_plot",
                            "分析文本": "results", "停止分析": "tip_stop",
                            **{key: "grid_help" for key in _GRID}})

    def bind_actions(self):
        self._hints()
        self.bind({"还原参数":self.restore_parameters,"开始分析": self.start, "停止分析": self.stop, "关闭分析": self.form.关闭窗口,
                   "分析分块": self.reset, "分析类型": self.configure, "导出分析": self.export})
        actions = {"横变量":self._x_changed,"纵变量":self._y_changed,
                   "分析候选":self._choice_changed,"采用公式":self.use_candidate}
        for mapping in self.tabs.pages.values():
            for key,fn in actions.items():
                if key in mapping:
                    self.form.ui[mapping[key]].configure(command=partial(self.call,fn))
            for key in (*_GRID,*_VECTORS[1:]):
                if key in mapping:
                    self.form.ui[mapping[key]].entry.bind("<Return>",lambda e:self.call(self.start),add="+")
        self.canvas.bind("<Configure>", lambda e: self.paint(), add="+")
        self.canvas.bind("<MouseWheel>", self._scroll, add="+")

    def labels(self, keys):
        self._captions.update(keys)
        super().labels({k:v for k,v in keys.items() if k in self.ui})

    def help_controls(self, keys):
        if not hasattr(self,"tabs"):
            return super().help_controls(keys)
        items = {**self._captions,**keys,"还原参数":"analysis_restore_help",
                 "参数输入":"profile_center_help" if self.kind=="parameter_sensitivity" else "analysis_edit_help"}
        self.hints.set({self.tabs.mapping.get(k,k):self.t(v) for k,v in items.items() if k in self.ui},
                       self.family)

    def dropdown(self,name,values,selected=0):
        if name in self.ui:
            super().dropdown(name,values,selected)

    def enable(self,keys,on):
        for name in keys:
            if name not in self.ui:
                continue
            if name=="参数输入" and hasattr(self,"parameters"):
                self.parameters.enable(on)
                super().enable(["还原参数"],on and bool(self.parameters.names))
            else:
                super().enable([name],on)

    def restore_parameters(self):
        if not self.rows or self.busy or self.kind=="discover":
            return
        self.parameters.restore()
        self._changed("参数输入")
        self._buttons()
        self.status.configure(text=self.t("analysis_restore_help"))
        log.info("analysis original values restored block=%s", self.row["index"])

    def _changed(self, field):
        if self._setting or self.busy or not self.rows:
            return
        if self.kind == "parameter_sensitivity":
            self.profile.changed(field)
            return
        if self.value and self.fields() == self.snapshot:
            return
        self.clear_if_changed()
        if field=="参数输入" and not self._grid_error:
            self.status.configure(text=self.t("result_hint"))
        if field in _GRID:
            try:
                values = _grid_values(*(self._fields[name].get() for name in _GRID))
            except Diagnostic:
                # While typing, incomplete fields must not leave an old list runnable.
                values = []
            self._grid_error = not values
            self._setting = True
            try:
                self._fields["横坐标"].set(", ".join(map(str, values)))
            finally:
                self._setting = False
            self._grid_message()
            log.debug("analysis grid changed kind=%s count=%d", self.kind, len(values))
            self._buttons()
        elif field == "横坐标":
            self._grid_error = False
            self.status.configure(text=self.t("analysis_hint"))
            self.write(self.output, self.t("grid_manual"))
            self._buttons()

    def _grid_message(self):
        self.status.configure(text=self.t("invalid_input" if self._grid_error else "analysis_hint"))
        self.write(self.output, self.t("grid_error" if self._grid_error else "grid_help"))

    def _x_changed(self):
        if self.kind == "parameter_sensitivity":
            self.profile.method_changed()
            return
        if self.kind != "sensitivity":
            self.axes()
            return
        if self.value and self.ui["横变量"].current() == 0 and len(self.value["sensitivity_groups"]) > 1:
            self.ui["分析候选"].set_selected_indices([0], silent=True)
        self._choice_changed()

    def _y_changed(self):
        if self.kind == "parameter_sensitivity":
            self.profile.sampling_changed()
            return
        if self.kind in ("predict", "sensitivity"):
            self._choice_changed()
        else:
            self.axes()

    def _choice_changed(self):
        if self.kind == "parameter_sensitivity":
            self.profile.choice_changed()
            return
        if self.kind == "sensitivity" and self.value:
            choice = self.ui["分析候选"].current()
            groups = self.value["sensitivity_groups"]
            if choice > 0:
                if len(groups) > 1 and self.ui["横变量"].current() == 0:
                    self.ui["横变量"].set_selected_indices([1], silent=True)
                if not self._curve:
                    self._previous_metric = self.ui["纵变量"].current()
                response = groups[max(0, self.ui["横变量"].current()-1)]["response"]
                name = self.value["parameter_names"][choice-1]
                self.dropdown("纵变量", [f"∂{response} / ∂{name}"])
            elif self._curve:
                self.dropdown("纵变量", [self.t("sens_normal"), self.t("sens_absolute")], self._previous_metric)
            self._curve = choice > 0
            self._buttons()
        self._bar_offset = 0
        self.display()

    def _scroll(self, event):
        if self.kind == "parameter_sensitivity":
            return None
        if self.kind == "sensitivity" and self.value and self.ui["分析候选"].current() == 0:
            step = -1 if event.delta > 0 else 1
            capacity = analysis_view.bar_capacity(self.canvas)
            self._bar_offset = max(0, min(len(self.value["sensitivity"]) - capacity,
                                          self._bar_offset + step * max(1, capacity // 3)))
            self.paint()
            return "break"

    @property
    def kind(self):
        return _KINDS[self.ui["分析类型"].current()]

    @property
    def row(self):
        return self.rows[self.ui["分析分块"].current()]

    def reset(self):
        if not self.rows:
            self.status.configure(text=self.t("run_first"))
            self.enable((*_INPUTS, "分析候选", "开始分析", "停止分析", "采用公式", "导出分析"), False)
            return
        selected = _KINDS.index(_initial_kind(self.data, self.row))
        self._setting = True
        try:
            self.ui["分析类型"].set_selected_indices([selected], silent=True)
            if hasattr(self,"parameters"):
                self.parameters.load(self.row)
            else:
                self._fields["参数输入"].set(", ".join(repr(v) for v in self.row["point"]["parameters"]))
        finally:
            self._setting = False
        self.configure()

    def configure(self):
        log.info("configure analysis page kind=%s", self.kind)
        self.labels(_BASE_LABELS)
        if self.kind == "parameter_sensitivity":
            self.profile.configure()
            self._buttons()
            return
        self.profile.deactivate()
        self.canvas.delete("series")
        self._hints()
        self.tables = self.row.get("plot_tables", ())
        self._discovery_scope = None
        self.axis_names = tuple(self.row["columns"] if self.kind == "discover" else self.row["parameter_names"])
        if self.kind in ("predict", "discover") and self.tables:
            items = []
            self._axis_pairs = []
            for table in self.tables:
                title = table.get("name") or self.t("table")
                prefix = f'{table["index"]} · {title} · ' if len(self.tables) > 1 else ""
                columns = table["columns"]
                if self.kind == "predict":
                    used = {r[k] for r in table["responses"] for k in ("column", "weight_column")}
                    predictor, _ = predictor_and_constants(columns, table["rows"], used)
                    columns = [predictor or ""]
                for column in columns:
                    items.append(prefix + (column or "—"))
                    self._axis_pairs.append((table, column))
            self.dropdown("横变量",items)
        elif self.kind == "predict":
            self.dropdown("横变量", [(self.row.get("plot") or {}).get("x_name") or "—"])
            self.dropdown("纵变量", [", ".join(self.row["responses"]) or "—"])
        elif self.kind in ("confidence", "sensitivity"):
            self.dropdown("横变量", [])
            self.dropdown("纵变量", [])
        else:
            self.dropdown("横变量", self.axis_names)
            self.dropdown("纵变量", self.axis_names if self.kind != "slice" else (),
                          int(self.kind != "slice" and len(self.axis_names)>1))
        self.axes()

    def axes(self):
        self._setting = True
        self._grid_error = False
        try:
            self._set_axes()
        finally:
            self._setting = False
        self._buttons()

    def _set_axes(self):
        self.clear()
        for name in _GRID:
            self._fields[name].set("")
        row = self.row
        if self.kind in ("predict", "discover") and self.tables:
            table, key = self._axis_pairs[max(0,self.ui["横变量"].current())]
            if self._discovery_scope != table["index"]:
                self._discovery_scope = table["index"]
                if self.kind == "predict":
                    responses = [r["column"] for r in table["responses"]]
                    self.dropdown("纵变量", [self.t("all"), *responses] if len(responses)>1 else responses)
                else:
                    self.dropdown("纵变量", table["columns"], int(len(table["columns"])>1))
        if self.kind == "predict":
            if self.tables:
                col = table["columns"].index(key) if key else None
                values = [] if col is None else [r[col] for r in table["rows"] if r[col] is not None]
            else:
                values = (row.get("plot") or {}).get("x", [])
            if values:
                low, high = min(values), max(values)
                count = DEFAULT_POINTS if low != high else 1
                self._set_grid(low, high, count)
                try:
                    values = regular_grid(low, high, count)
                except Diagnostic:
                    self._grid_error = True
                    self._grid_message()
                    values = []
            self._fields["横坐标"].set(", ".join(map(str, values)))
            self._fields["纵坐标"].set("")
        else:
            for key in ("横", "纵"):
                if self.kind == "surface" or (key == "横" and self.kind == "slice"):
                    i = self.ui[key+"变量"].current()
                    if row["domains"]:
                        values = _axis(row["domains"][i], row["point"]["parameters"][i])
                        self._fields[key+"坐标"].set(", ".join(map(str, values)))
                        if key == "横" and values:
                            self._set_grid(values[0], values[-1], len(values))
                else:
                    self._fields[key+"坐标"].set("")

    def _set_grid(self, low, high, count):
        for name, value in zip(_GRID, (low, high, count), strict=True):
            self._fields[name].set(str(value))

    def clear(self):
        if self.kind == "parameter_sensitivity":
            self.profile.clear()
            return
        self.canvas.delete("series")
        self.value = None
        self.dropdown("分析候选", [])
        self._bar_offset = 0
        if self.kind == "sensitivity":
            self._curve = False
            self.dropdown("横变量", [])
            self.dropdown("纵变量", [self.t("sens_normal"), self.t("sens_absolute")])
        self._intro()

    def _intro(self):
        hint = {"discover":"use_training","sensitivity":"sens_tip",
                "confidence":"analysis_confidence_help"}.get(self.kind,"grid_help")
        self.status.configure(text=self.t("result_hint"))
        message = self.t(self.kind)+"\n\n"+self.t(hint)
        self.write(self.output, message)
        self.paint()

    def fields(self):
        values = tuple(self._fields[name].get() for name in (*_VECTORS, *_GRID))
        if self.kind == "parameter_sensitivity" and hasattr(self, "profile"):
            return (*values, self.profile.method_key, self.profile.sampling_key, self.profile.penalty)
        return values

    def clear_if_changed(self):
        if not self.busy and self.value and self.snapshot != self.fields():
            self.clear()
            self._buttons()

    def _buttons(self):
        self._update_buttons()
        if (not self.busy and self.kind!="discover" and hasattr(self,"parameters")
                and self.parameters.show_problem()):
            self.enable(["开始分析"],False)

    def _update_buttons(self):
        if self.kind == "parameter_sensitivity":
            self.profile.buttons()
            return
        self.enable(_INPUTS, not self.busy)
        self.enable(["开始分析"], not self.busy and not self._grid_error)
        self.enable(["停止分析"], self.busy)
        self.enable(["导出分析"], self.value is not None and not self.busy)
        candidates = bool(self.value and self.value.get("candidates"))
        sensitive = self.kind == "sensitivity" and bool(self.value)
        self.enable(["采用公式"], not self.busy and candidates)
        self.enable(["分析候选"], not self.busy and (sensitive or candidates))
        if not self.busy:
            self.enable(_GRID, self.kind in _GRID_KINDS)
            self.enable(["横变量"], self.kind in {"slice", "surface", "discover"}
                        or (self.kind == "predict" and len(self.tables) > 1)
                        or (sensitive and len(self.value["sensitivity_groups"]) > 1))
            self.enable(["纵变量"], self.kind in {"surface", "discover"}
                        or (sensitive and self.ui["分析候选"].current() == 0)
                        or (self.kind == "predict" and bool(self.tables)
                            and len(self._axis_pairs[self.ui["横变量"].current()][0]["responses"]) > 1))
            self.enable(["横坐标"], self.kind in {"surface", "slice", "predict"})
            self.enable(["纵坐标"], self.kind == "surface")
            self.enable(["参数输入"], self.kind != "discover")

    def start(self):
        if self.busy or not self.rows or not self.permitted("analysis"):
            return
        if hasattr(self,"parameters") and self.kind!="discover":
            self.parameters.commit()
            if not self.parameters.validate():
                self._buttons()
                i = next(iter(self.parameters.invalid))
                self.parameters.widget.select_cell(i,1)
                self.parameters.widget.see(i,1)
                return
        if self.kind == "parameter_sensitivity":
            self.profile.start()
            return
        if self._grid_error:
            self._grid_message()
            return
        self.clear()
        self._buttons()
        self.snapshot = self.fields()
        parameters, xs, ys = self.snapshot[:3]
        options = dict(kind=self.kind)
        if self.kind != "discover":
            options["parameters"] = _vector(parameters)
        if self.kind in ("predict", "slice", "surface"):
            options["x"] = _vector(xs, MAX_POINTS)
        if self.kind in ("predict", "discover") and self.tables:
            table, key = self._axis_pairs[self.ui["横变量"].current()]
            if len(self.tables) > 1:
                options["table"] = table["index"]
            if self.kind == "discover":
                options["x_parameter"] = key
                options["y_parameter"] = table["columns"][self.ui["纵变量"].current()]
            log.info("analysis target kind=%s table=%s", self.kind, table["index"])
        elif self.kind in ("slice", "surface", "discover"):
            if not self.axis_names:
                raise Diagnostic("E050")
            options["x_parameter"] = self.axis_names[self.ui["横变量"].current()]
        if self.kind == "surface" or (self.kind == "discover" and not self.tables):
            options["y_parameter"] = self.axis_names[self.ui["纵变量"].current()]
        if self.kind == "surface":
            options["y"] = _vector(ys)
        authorize = False
        if self.row.get("prediction") and self.kind != "discover":
            files = [f'{s.get("entry") or s.get("module")}   {s["filename"]}   ·   {s["sha256"][:16]}…'
                     for s in (*self.row["prediction"]["sources"],*self.row["prediction"].get("dependencies",()))]
            prompt = "\n".join([self.t("pred_trust"), self.t(self.kind), *files])
            if not messagebox.askyesno("mathParam · Python", prompt, parent=self.form.root, default="no"):
                return
            authorize = True
        self._launch(options, authorize)

    def _launch(self, options, authorize=False):
        self.busy = True
        self._buttons()
        self.status.configure(text=self.t("running"))
        self._cancel = threading.Event()
        payload = dict(self.data["payload"], block=self.row["index"])
        payload.pop("parameter_profile", None)
        plan = self.row["plan"]
        # Python supplies a measured point, never a script or an execution permission.
        expected = plan["checked_plan_id"] if plan["algorithm"] == "python.optimize" else self.row["plan_id"]
        payload.update(max_fe=plan["max_fe"], seed=plan["seed"])
        gc.collect()  # Release any orphaned dialog variables on the owning Tk thread.
        thread = threading.Thread(target=_analyze, args=(self._queue, payload, expected,
                                                       options, self._cancel, self.row.get("table_files"),
                                                       authorize), daemon=True)
        thread.start()
        self.form.after(25, self.poll)

    def poll(self):
        try:
            status, value, issue = self._queue.get_nowait()
        except Empty:
            self.form.after(25, self.poll)
            return
        self.busy = False
        if self.closing:
            self.form.关闭窗口()
            return
        if self.snapshot != self.fields():
            self.clear()
            self._buttons()
            self.status.configure(text=self.t("stale"))
            return
        self.value = value
        self.status.configure(text=self.t(issue["code"] if issue else status))
        if issue:
            self.show_error(issue)
        elif self.kind == "parameter_sensitivity":
            if value is not None:
                self.profile.accept(value)
                self.display()
        elif value:
            if "candidates" in value:
                self.dropdown("分析候选", [self.t(r["family"]) for r in value["candidates"]])
            elif self.kind == "sensitivity":
                names = [f"{name} = {number(v)}" for name, v in
                         zip(value["parameter_names"], value["parameters"], strict=True)]
                self.dropdown("分析候选", [self.t("sens_all"), *names])
                groups = [analysis_view.group_name(g) for g in value["sensitivity_groups"]]
                self.dropdown("横变量", [self.t("all"), *groups] if len(groups) > 1 else groups)
                if not any(row["rank"] for row in value["sensitivity"]):
                    self.ui["纵变量"].set_selected_indices([1], silent=True)
            self.display()
        if value and not issue:
            from .session_panels import publish
            publish(self,"analysis")
        self._buttons()

    def _view(self):
        def index(name):
            return max(0, self.ui[name].current()) if name in self.ui else 0
        if self.kind == "sensitivity":
            metric = self._previous_metric if self._curve else index("纵变量")
            return dict(choice=index("分析候选"), group=index("横变量"), metric=metric)
        return dict(choice=index("纵变量" if self.kind == "predict" else "分析候选"))

    def display(self):
        if self.kind == "parameter_sensitivity":
            if self.value is not None:
                self.profile.display()
            return
        if self.value is not None:
            self.write(self.output, "\n".join(analysis_view.summary(
                self.value, self.t, **self._view())))
            self.paint()

    def paint(self):
        if self.kind == "parameter_sensitivity":
            self.profile.paint()
            return
        analysis_view.plot(self.canvas, self.value, self.t, self.colors, self.family,
                           **self._view(), offset=self._bar_offset)

    def export(self):
        if hasattr(self,"parameters"):
            self.parameters.commit()
        self.clear_if_changed()
        if self.value is None or not self.permitted("export"):
            return
        if self.kind == "parameter_sensitivity":
            self.profile.export()
            return
        choices = [("JSON", "*.json")]
        if self.kind in ("slice", "surface", "predict", "sensitivity", "confidence"):
            choices.extend([("CSV", "*.csv"), ("TSV", "*.tsv")])
        path = filedialog.asksaveasfilename(parent=self.form.root, title=self.t("export_data"),
                                            filetypes=choices, defaultextension=".json", confirmoverwrite=True)
        if path:
            from .interactive_export import finish
            if path.casefold().endswith((".csv", ".tsv")):
                from . import tables
                tables.export(path, tables.samples(self.value, self.lang), overwrite=True)
                finish(self,path)
                return
            record = dict(version=1, plan_id=self.row["plan_id"], analysis=self.value)
            documents.atomic_write(path, json.dumps(record, allow_nan=False, ensure_ascii=False,
                                                     indent=2).encode("utf8"), overwrite=True)
            finish(self,path)

    def use_candidate(self):
        if self.kind == "parameter_sensitivity":
            self.profile.toggle_penalty()
            return
        if self.value and self.value.get("candidates"):
            choice = self.value["candidates"][self.ui["分析候选"].current()]
            self.form._返回数据 = dict(candidate=choice["model_source"])
            self.form.关闭窗口()

    def stop(self):
        self._cancel.set()
        self.status.configure(text=self.t("cancelled_request"))

    def close(self):
        if self.busy:
            self.closing = True
            self.stop()
            return False
        return True


def _analyze(queue, payload, expected, options, cancel, files=None, authorize=False):
    """A non-interactive host verifies the same plan as the visible solved block."""
    try:
        from .toolbox_profile import disabled_toolboxes
        disabled = disabled_toolboxes()
        if options["kind"] in ("predict", "slice", "surface"):
            payload.setdefault("max_analysis", MAX_POINTS)
        ready = sdk.request({**payload, "action": "check"}, disabled_toolboxes=disabled)
        if (not ready["ok"] or ready["blocks"][0]["plan_id"] != expected
                or ready["blocks"][0].get("table_files") != files):
            raise Diagnostic("E041")
        if options["kind"] == "discover":
            block = ready["blocks"][0]
            table = next((t for t in block.get("plot_tables", ()) if t["index"] == options.get("table", 1)), None)
            if (not table or "integrator" in block["plan"] or block.get("loss") != "sse"
                    or any(f.get("weight_column") for f in table["responses"])):
                raise Diagnostic("E050")
            data = documents.Table("T", tuple(table["columns"]), tuple(map(tuple,table["rows"])))
            result = discover(data, options["x_parameter"], options["y_parameter"],
                              max_fe=payload.get("max_fe", 128), seed=payload.get("seed", 17), cancel=cancel)
            queue.put((result["status"], result, None))
        else:
            response = sdk.request({**payload, "action": "analyze", "analysis": options,
                                    "confirm": ready["confirm"]}, cancel=cancel, disabled_toolboxes=disabled,
                                   trust_python=ready.get("python_digest") if authorize else None)
            result = response["blocks"][0].get("analysis_result") if response["blocks"] else None
            queue.put((response["status"], result, response.get("diagnostic")))
    except Diagnostic as issue:
        queue.put(("rejected", None, issue.as_dict()))
    except Exception:
        log.exception("analysis failed")
        queue.put(("failed", None, Diagnostic("E057").as_dict()))
