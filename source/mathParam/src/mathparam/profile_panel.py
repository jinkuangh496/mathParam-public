"""Parameter-sensitivity controls and figure rendering for the existing analysis form.

Public interface: ``ProfileController`` delegates the new analysis kind from
``analysis_panel.AnalysisPanel``. ``text`` supplies its ten-language labels.
"""
from __future__ import annotations

import csv
from io import StringIO
import json
import math
from pathlib import Path
from tkinter import filedialog, messagebox

from . import analysis_summary, documents, figure_render, prediction_views, tables
from .i18n import LANGUAGES, tr
from .model import Diagnostic
from .plot_data import PlotIssue
from .logging_api import get_logger


log = get_logger(__name__)

METHODS = ("css", "partial", "morris", "sobol", "scipysobol", "salibmorris")
SAMPLINGS = ("continuous", "quantized")
PLOT_KEYS = ("ranking", "individual", "combined", "sampleerror")
_SALIB_MORRIS_PLOTS = ("ranking", "sampleerror")
_METHOD_LABEL_KEYS = (
    "profile_method_css",
    "profile_method_partial",
    "profile_method_morris",
    "profile_method_sobol",
    "profile_method_scipysobol",
    "profile_method_salibmorris",
)
_SAMPLING_LABEL_KEYS = (
    "profile_sampling_continuous",
    "profile_sampling_quantized",
)
_SAMPLE_DEFAULTS = {
    "css": "20",
    "partial": "20",
    "morris": "20",
    "sobol": "256",
    "scipysobol": "256",
    "salibmorris": "20",
}
_MIN_SAMPLES = 2
_MAX_SAMPLES = 100000
_ALLOWED_TASKS = frozenset(("fit", "minimize", "maximize"))

_KEYS = """
    parameter_sensitivity profile_sampling profile_center profile_figures
    profile_lower profile_upper profile_samples profile_plots
    profile_all_plots profile_penalty profile_penalty_on profile_penalty_off
    profile_method_css profile_method_partial profile_method_morris profile_method_sobol
    profile_method_scipysobol profile_method_salibmorris profile_trajectories
    profile_sampling_continuous profile_sampling_quantized profile_ready
    profile_hint profile_ineligible profile_invalid_center profile_invalid_range
    profile_invalid_samples profile_method_help profile_sampling_help profile_range_help
    profile_samples_help profile_morris_help profile_center_help profile_figures_help
    profile_penalty_help
""".split()
MESSAGES = {lang: {key: tr(lang, key) for key in _KEYS} for lang in LANGUAGES}


def text(lang, key):
    """Return a profile-panel label, or None when the key belongs to another catalog."""
    messages = MESSAGES.get(lang, MESSAGES["en_US"])
    return messages.get(key)


def eligible(row):
    """Whether the row is a global real-parameter fit, minimize or maximize result."""
    if not isinstance(row, dict) or row.get("task") not in _ALLOWED_TASKS:
        return False
    domains = row.get("domains")
    names = row.get("parameter_names")
    if not isinstance(domains, (list, tuple)) or not domains:
        return False
    if not isinstance(names, (list, tuple)) or len(names) != len(domains):
        return False
    if any(not isinstance(d, dict) or d.get("kind") != "real" for d in domains):
        return False
    if any("@" in str(name) for name in names):
        return False
    plan = row.get("plan")
    if isinstance(plan, dict) and "integrator" in plan:
        return False
    return isinstance(row.get("point"), dict)


def _finite(text_value, *, field, code="E052"):
    value = str(text_value).strip()
    if not value:
        raise Diagnostic(code, detail=field)
    try:
        number = float(documents._finite_decimal(value))
    except (ArithmeticError, ValueError):
        raise Diagnostic(code, detail=field) from None
    if not math.isfinite(number):
        raise Diagnostic(code, detail=field)
    return number


def parse_center(row, value):
    text_value = str(value).strip()
    if not text_value:
        raise Diagnostic("E026", detail="parameters")
    fields = text_value.split(",")
    if len(fields) > 4096 or len(text_value) > max(100_000, 28 * len(fields)):
        raise Diagnostic("E053")
    center = [_finite(field, field="parameters", code="E026") for field in fields]
    names = row.get("parameter_names") or row.get("domains") or ()
    if len(center) != len(names):
        raise Diagnostic("E026", detail="parameters")
    return center


def parse_range(lower_text, upper_text):
    lower = _finite(lower_text, field="range")
    upper = _finite(upper_text, field="range")
    if not lower < 0 < upper:
        raise Diagnostic("E052", detail="range")
    return lower, upper


def parse_samples(value):
    raw = str(value).strip()
    if not raw.isascii() or not raw.isdecimal():
        raise Diagnostic("E052", detail="samples")
    count = int(raw)
    if not _MIN_SAMPLES <= count <= _MAX_SAMPLES:
        raise Diagnostic("E052", detail="samples")
    return count


def _validate_samples(row, method, samples):
    if method == "scipysobol" and samples & (samples - 1):
        raise Diagnostic("E052", detail="samples")
    dimension = len(row.get("parameter_names") or row.get("domains") or ())
    if samples * (dimension + 2) * dimension > 4_000_000:
        raise Diagnostic("E053", detail="samples")
    return samples


def build_analysis(row, center_text, lower_text, upper_text, samples_text,
                   method, sampling, penalty):
    """Build the exact analysis payload consumed by the parameter-sensitivity backend."""
    if not eligible(row):
        raise Diagnostic("E050", detail="parameter_sensitivity")
    center = parse_center(row, center_text)
    lower, upper = parse_range(lower_text, upper_text)
    if method not in METHODS:
        raise Diagnostic("E052", detail="method")
    if sampling not in SAMPLINGS:
        raise Diagnostic("E052", detail="sampling")
    if method == "salibmorris":
        sampling = "continuous"
    samples = _validate_samples(row, method, parse_samples(samples_text))
    metric = "mre" if row.get("task") == "fit" else "objective"
    plots = _SALIB_MORRIS_PLOTS if method == "salibmorris" else PLOT_KEYS
    return {
        "kind": "parameter_sensitivity",
        "parameters": center,
        "options": {
            "method": method,
            "lowerpercent": lower,
            "upperpercent": upper,
            "samples": samples,
            "sampling": sampling,
            "penalty": bool(penalty),
            "metric": metric,
            "plots": list(plots),
        },
    }


def _sheet_from_tsv(content):
    rows = list(csv.reader(StringIO(content), delimiter="\t"))
    if not rows:
        raise PlotIssue("plot_no_data")
    headers = tuple(rows[0])
    values = []
    for row in rows[1:]:
        converted = []
        for cell in row:
            if cell == "":
                converted.append(None)
                continue
            try:
                converted.append(float(cell))
            except ValueError:
                converted.append(cell)
        values.append(tuple(converted))
    return tables.Sheet(headers, tuple(values))


class ProfileController:
    """Own the parameter-sensitivity controls, recorded summary and figure view."""

    def __init__(self, panel):
        self.panel = panel
        self.method_key = METHODS[0]
        self.sampling_key = SAMPLINGS[0]
        self._saved_sampling = self.sampling_key
        self.penalty = False
        self.samples_by_method = dict(_SAMPLE_DEFAULTS)
        self.value = None
        self.figures = []
        self.views = ()
        self.active = 0
        self._eligible = False

    def _t(self, key):
        return prediction_views.text(self.panel.lang, key)

    def _eligible_now(self):
        return eligible(self.panel.row)

    def configure(self):
        panel = self.panel
        self._eligible = self._eligible_now()
        self.method_key = METHODS[0]
        self.sampling_key = SAMPLINGS[0]
        self._saved_sampling = self.sampling_key
        self.penalty = False
        self.samples_by_method = dict(_SAMPLE_DEFAULTS)
        self.value = None
        self.figures = []
        self.views = ()
        self.active = 0
        panel.value = None
        panel._bar_offset = 0
        panel._grid_error = False
        panel.snapshot = None
        self.hints()
        panel._setting = True
        try:
            panel._fields["横轴下限"].set("-10")
            panel._fields["横轴上限"].set("10")
            panel._fields["取点个数"].set(_SAMPLE_DEFAULTS[self.method_key])
            panel._fields["横坐标"].set("mre" if panel.row.get("task") == "fit" else "objective")
            panel._fields["纵坐标"].set(panel.t("profile_all_plots"))
        finally:
            panel._setting = False
        panel.dropdown("横变量", [panel.t(key) for key in _METHOD_LABEL_KEYS])
        panel.dropdown("纵变量", [panel.t(key) for key in _SAMPLING_LABEL_KEYS])
        panel.dropdown("分析候选", [])
        self.sync_penalty_label()
        self.clear_canvas()
        self.refresh_message()
        self.buttons()

    def hints(self):
        panel = self.panel
        salib_morris = self.method_key == "salibmorris"
        panel.labels({
            "参数标签": "profile_center",
            "候选标签": "profile_figures",
            "横变量提示": "method",
            "纵变量提示": "profile_sampling",
            "横坐标提示": "sens_metric",
            "纵坐标提示": "profile_plots",
            "横轴下限标签": "profile_lower",
            "横轴上限标签": "profile_upper",
            "取点个数标签": "profile_trajectories" if salib_morris else "profile_samples",
            "采用公式": "profile_penalty",
        })
        panel.help_controls({
            "分析类型": "profile_hint",
            "分析分块": "model",
            "分析候选": "profile_figures_help",
            "参数输入": "profile_center_help",
            "横变量": "profile_method_help",
            "纵变量": "profile_morris_help" if salib_morris else "profile_sampling_help",
            "横坐标": "profile_hint",
            "纵坐标": "profile_figures_help",
            "横轴下限": "profile_range_help",
            "横轴上限": "profile_range_help",
            "取点个数": "profile_morris_help" if salib_morris else "profile_samples_help",
            "分析图": "profile_figures_help",
            "分析文本": "profile_hint",
            "采用公式": "profile_penalty_help",
            "开始分析": "tip_run",
            "停止分析": "tip_stop",
        })
        panel._profile_labels = True

    def translate(self):
        """Refresh method labels and the current stored figure without running the model."""
        p = self.panel
        self.hints()
        p.dropdown("横变量", [p.t(k) for k in _METHOD_LABEL_KEYS], METHODS.index(self.method_key))
        p.dropdown("纵变量", [p.t(k) for k in _SAMPLING_LABEL_KEYS], SAMPLINGS.index(self.sampling_key))
        self.sync_penalty_label()
        if p.value:
            selected = self.active
            self.accept(p.value)
            self.active = min(selected,max(0,len(self.views)-1))
            p.ui["分析候选"].set_selected_indices([self.active],silent=True)
        self.refresh_message()
        self.buttons()

    def sync_penalty_label(self):
        panel = self.panel
        text_value = panel.t("profile_penalty_on" if self.penalty else "profile_penalty_off")
        panel.ui["采用公式"].configure(
            text=text_value,
            font=(panel.family, 9 if len(text_value) > 10 else 10),
        )

    def clear_canvas(self):
        canvas = self.panel.canvas
        canvas.delete("analysis")
        canvas.delete("series")

    def deactivate(self):
        self.value = None
        self.figures = []
        self.views = ()
        self.active = 0
        self.panel.canvas.delete("series")

    def _problem(self):
        panel = self.panel
        if not self._eligible_now():
            return "E050", "profile_ineligible"
        try:
            parse_center(panel.row, panel._fields["参数输入"].get())
        except Diagnostic:
            return "E026", "profile_invalid_center"
        try:
            parse_range(panel._fields["横轴下限"].get(), panel._fields["横轴上限"].get())
        except Diagnostic:
            return "E052", "profile_invalid_range"
        try:
            _validate_samples(
                panel.row,
                self.method_key,
                parse_samples(panel._fields["取点个数"].get()),
            )
        except Diagnostic as issue:
            return issue.code, "profile_invalid_samples"
        return None

    def analysis(self):
        panel = self.panel
        return build_analysis(
            panel.row,
            panel._fields["参数输入"].get(),
            panel._fields["横轴下限"].get(),
            panel._fields["横轴上限"].get(),
            panel._fields["取点个数"].get(),
            self.method_key,
            self.sampling_key,
            self.penalty,
        )

    def refresh_message(self):
        panel = self.panel
        if panel.value is not None:
            self.display()
            return
        problem = self._problem()
        if problem is not None:
            code, key = problem
            panel.status.configure(text=code)
            panel.write(panel.output, panel.t(key))
            return
        panel.status.configure(text=panel.t("profile_ready"))
        panel.write(panel.output, panel.t("profile_hint"))

    def clear(self):
        panel = self.panel
        self.value = None
        self.figures = []
        self.views = ()
        self.active = 0
        panel.value = None
        panel._bar_offset = 0
        panel.dropdown("分析候选", [])
        self.clear_canvas()
        self.refresh_message()
        self.buttons()

    def changed(self, field):
        panel = self.panel
        if panel._setting or panel.busy or not panel.rows:
            return
        if field == "取点个数":
            self.samples_by_method[self.method_key] = panel._fields["取点个数"].get()
        if panel.value is not None and panel.snapshot != panel.fields():
            panel.clear()
        else:
            self.refresh_message()
            self.buttons()

    def method_changed(self):
        panel = self.panel
        if panel.busy:
            return
        index = max(0, min(len(METHODS) - 1, panel.ui["横变量"].current()))
        method = METHODS[index]
        if method == self.method_key:
            return
        self.samples_by_method[self.method_key] = panel._fields["取点个数"].get()
        previous = self.method_key
        self.method_key = method
        panel._setting = True
        try:
            panel._fields["取点个数"].set(
                self.samples_by_method.get(method, _SAMPLE_DEFAULTS[method])
            )
            if method == "salibmorris":
                self._saved_sampling = self.sampling_key
                self.sampling_key = "continuous"
                panel.ui["纵变量"].set_selected_indices([0], silent=True)
            elif previous == "salibmorris":
                self.sampling_key = self._saved_sampling
                index = SAMPLINGS.index(self.sampling_key)
                panel.ui["纵变量"].set_selected_indices([index], silent=True)
        finally:
            panel._setting = False
        self.hints()
        if panel.value is not None:
            panel.clear()
        else:
            self.refresh_message()
            self.buttons()

    def sampling_changed(self):
        panel = self.panel
        if panel.busy:
            return
        if self.method_key == "salibmorris":
            panel._setting = True
            try:
                panel.ui["纵变量"].set_selected_indices([0], silent=True)
            finally:
                panel._setting = False
            return
        index = max(0, min(len(SAMPLINGS) - 1, panel.ui["纵变量"].current()))
        sampling = SAMPLINGS[index]
        if sampling == self.sampling_key:
            return
        self.sampling_key = sampling
        if panel.value is not None:
            panel.clear()
        else:
            self.refresh_message()
            self.buttons()

    def toggle_penalty(self):
        panel = self.panel
        if panel.busy or not self._eligible_now():
            return
        self.penalty = not self.penalty
        self.sync_penalty_label()
        if panel.value is not None:
            panel.clear()
        else:
            self.refresh_message()
            self.buttons()

    def choice_changed(self):
        panel = self.panel
        if not self.views:
            self.active = 0
        else:
            self.active = max(0, min(len(self.views) - 1, panel.ui["分析候选"].current()))
        self.buttons()
        self.paint()

    def buttons(self):
        panel = self.panel
        busy = panel.busy
        problem = self._problem()
        active = not busy and problem is None
        panel.enable(["分析类型", "分析分块"], not busy)
        panel.enable(["开始分析"], active)
        panel.enable(["停止分析"], busy)
        panel.enable(["导出分析"], not busy and panel.value is not None)
        panel.enable(["采用公式"], not busy and self._eligible_now())
        panel.enable(["分析候选"], not busy and bool(self.views))
        panel.enable(["横变量"], not busy and self._eligible_now())
        panel.enable(
            ["纵变量"],
            not busy and self._eligible_now() and self.method_key != "salibmorris",
        )
        panel.enable(["取点个数"], not busy and self._eligible_now())
        panel.enable(["横轴下限"], not busy and self._eligible_now())
        panel.enable(["横轴上限"], not busy and self._eligible_now())
        panel.enable(["参数输入"], not busy and self._eligible_now())
        panel.enable(["横坐标"], False)
        panel.enable(["纵坐标"], False)
        panel._grid_error = problem is not None

    def show_problem(self, issue):
        panel = self.panel
        key = {
            "parameter_sensitivity": "profile_ineligible",
            "parameters": "profile_invalid_center",
            "range": "profile_invalid_range",
            "samples": "profile_invalid_samples",
            "method": "profile_invalid_range",
            "sampling": "profile_invalid_range",
        }.get(str(issue.detail), "profile_invalid_center")
        panel.status.configure(text=issue.code)
        panel.write(panel.output, panel.t(key))

    def start(self):
        panel = self.panel
        if panel.busy or not panel.rows or not panel.permitted("analysis"):
            return
        problem = self._problem()
        if problem is not None:
            code, key = problem
            panel.status.configure(text=code)
            panel.write(panel.output, panel.t(key))
            return
        try:
            options = self.analysis()
        except Diagnostic as issue:
            self.show_problem(issue)
            return
        authorize = False
        if panel.row.get("prediction"):
            files = [
                f'{s.get("entry") or s.get("module")}   {s["filename"]}   ·   {s["sha256"][:16]}…'
                for s in (*panel.row["prediction"]["sources"],*panel.row["prediction"].get("dependencies",()))
            ]
            prompt = "\n".join([panel.t("pred_trust"), panel.t("parameter_sensitivity"), *files])
            if not messagebox.askyesno("mathParam · Python", prompt,
                                       parent=panel.form.root, default="no"):
                return
            authorize = True
        panel.clear()
        panel.snapshot = panel.fields()
        panel._launch(options, authorize)

    def accept(self, value):
        panel = self.panel
        self.value = value if isinstance(value, dict) else {}
        panel.value = self.value
        panel.snapshot = panel.fields()
        raw = self.value.get("figures")
        # Render built-in captions in the current UI language using the stored samples.
        if self.value.get("options") and self.value.get("title"):
            from .figure_builder import build
            raw = build({"presentation": [self.value["options"]],
                         "sensitivities": {self.value["title"]: self.value}}, panel.lang)
        self.figures = list(raw) if isinstance(raw, (list, tuple)) else []
        self.views = tuple(figure_render.normalize_figures(self.figures))
        self.active = 0
        names = [view.title(self._t, index, len(self.views) > 1)
                 for index, view in enumerate(self.views)]
        panel.dropdown("分析候选", names or ["—"])

    def summary_text(self):
        panel = self.panel
        if not isinstance(self.value, dict):
            return panel.t("profile_hint")
        title = str(self.value.get("title") or panel.t("parameter_sensitivity"))
        row = {"sensitivities": {title: self.value}}
        lines = [line for line, _tag in analysis_summary.lines(row, panel.lang, True)]
        return "\n".join(lines) or panel.t("profile_hint")

    def display(self):
        panel = self.panel
        panel.write(panel.output, self.summary_text())
        self.paint()

    def paint(self):
        panel = self.panel
        canvas = panel.canvas
        canvas.delete("analysis")
        canvas.delete("series")
        if self.value is None and not self.views:
            return
        scene, _frames = figure_render.render(
            canvas, self.views, self.active, panel.family, panel.colors, self._t,
        )
        if scene is not None:
            scene.draw(canvas)

    def export(self):
        panel = self.panel
        panel.clear_if_changed()
        if panel.value is None or panel.busy or not panel.permitted("export"):
            return
        path = filedialog.asksaveasfilename(
            parent=panel.form.root,
            title=panel.t("export_data"),
            filetypes=[("JSON", "*.json"), ("CSV", "*.csv"), ("TSV", "*.tsv")],
            defaultextension=".json",
            confirmoverwrite=True,
        )
        if not path:
            return
        suffix = Path(path).suffix.casefold()
        from .interactive_export import finish
        if suffix in (".csv", ".tsv"):
            if not self.views:
                panel.status.configure(text=panel.t("plot_no_data"))
                return
            try:
                content = figure_render.tsv(self.views, self._t)
                sheet = _sheet_from_tsv(content)
            except PlotIssue as issue:
                panel.status.configure(text=panel.t(issue.key))
                return
            tables.export(path, sheet, overwrite=True)
        else:
            record = dict(version=1, plan_id=panel.row["plan_id"], analysis=panel.value)
            documents.atomic_write(
                path,
                json.dumps(record, allow_nan=False, ensure_ascii=False, indent=2).encode("utf8"),
                overwrite=True,
            )
        finish(panel, path)
