"""Controller for the mathParam quick formula-fit search window."""
from __future__ import annotations

import csv
import io
import math
from queue import Empty, SimpleQueue
from threading import Event, Thread
from time import perf_counter
import tkinter as tk
from tkinter import messagebox, simpledialog

from ttkbootstrap import Style

from . import formula_search, formula_search_data as data_api
from .algorithm_display import algorithm_list_label
from .formula_search_examples import FORMULA_EXAMPLES
from .formula_search_features import DEFAULT_OPERATORS
from .logging_api import get_logger
from .panels import Panel


log = get_logger(__name__)

_BUILTIN = formula_search.BUILTIN_ENGINE
_PYSR = formula_search.PYSR_ENGINE
_AI_FEYNMAN = formula_search.AI_FEYNMAN_ENGINE
_ENGINES = formula_search.FORMULA_ENGINES
_ENGINE_NAMES = {_BUILTIN: "", _PYSR: "PySR", _AI_FEYNMAN: "AI Feynman"}
_ALL_FUNCTIONS = "__all__"
_RESULT_LIMITS = ("12", "24", "40", "60", "100", "all")
_CANDIDATE_BUDGETS = ("40", "120", "240", "500", "1000", "2500", "5000", "10000")
_PYSR_ITERATIONS = ("80", "160", "320", "400", "800", "1200", "1600", "2000")
_AI_FEYNMAN_SECONDS = ("600", "900", "1200", "1500", "1800", "2700", "3600")
_ENGINE_BUDGETS = {
    _BUILTIN: _CANDIDATE_BUDGETS,
    _PYSR: _PYSR_ITERATIONS,
    _AI_FEYNMAN: _AI_FEYNMAN_SECONDS,
}
_DEFAULT_BUDGET = {_BUILTIN: "500", _PYSR: "800", _AI_FEYNMAN: "900"}
_PYSR_TIMEOUTS = (240.0, 480.0, 960.0, 1680.0, 2400.0)
_FEYNMAN_PRESETS = ((60, 3, 500), (60, 4, 500), (60, 5, 500), (90, 5, 500), (90, 5, 500))
_METRICS = (
    ("sse", False, "fs_metric_sse"), ("rmse", False, "fs_metric_rmse"),
    ("mae", False, "fs_metric_mae"), ("max_abs", False, "fs_metric_max"),
    ("r2", True, "fs_metric_r2"), ("r", True, "fs_metric_r"),
)
_METRIC_KEYS = tuple(item[2] for item in _METRICS)
_RESULT_HEADERS = (
    "fs_col_rank", "fs_col_formula", "fs_col_parameters", "fs_col_value_formula",
    "fs_col_sse", "fs_col_rmse", "fs_col_mae", "fs_col_max_abs",
    "fs_col_r2", "fs_col_r", "fs_col_complexity", "fs_col_fe",
)
_RESULT_WIDTHS = (58, 220, 180, 250, 84, 84, 84, 108, 76, 76, 76, 94)
_DIFFICULTY_NOTES = (
    (12, 192, 4096), (24, 320, 10240), (40, 512, 24576),
    (60, 768, 49152), (80, 1200, 96000),
)
_DIFFICULTY_RESULTS = ("12", "24", "40", "60", "100")
_DIFFICULTY_BUDGETS = {
    _BUILTIN: ("240", "500", "1000", "2500", "10000"),
    _PYSR: ("320", "800", "1200", "1600", "2000"),
    _AI_FEYNMAN: ("600", "900", "1200", "1500", "1800"),
}
_NUMERIC_COLUMNS = {0: "rank", 4: "sse", 5: "rmse", 6: "mae", 7: "max_abs",
                    8: "r2", 9: "r", 10: "complexity", 11: "fe"}
_ENGINE_ENV_ERRORS = {
    "invalid_python", "unsupported_python", "pysr_missing", "unsupported_pysr",
    "julia_unprepared", "startup_failed", "worker_missing", "runtime_unavailable",
    "runtime_download_failed", "runtime_integrity", "runtime_unsupported",
    "runtime_setup_failed", "runtime_start_failed", "unsupported_platform",
    "setup", "worker",
}
_OPERATOR_LABELS = {
    "power": "x^a", "reciprocal": "1/x", "logistic": "1/(1+exp(-x))",
    "ln": "log", "log": "log",
}


def optimizer_choices(language):
    """Return display text paired with the unchanged optimizer identifier."""
    return [
        (algorithm_list_label(optimizer, language) or optimizer, optimizer)
        for optimizer in formula_search.FORMULA_OPTIMIZERS
    ]


def _number(value, *, full_precision=False):
    if value is None or not math.isfinite(float(value)):
        return "" if full_precision else "—"
    return repr(float(value)) if full_precision else f"{float(value):.10g}"


def _formula_key(result):
    return result.formula, tuple(result.parameters.items())


def _result_row(rank, result, *, full_precision=False):
    parameters = ", ".join(
        f"{name} = {_number(value, full_precision=full_precision)}"
        for name, value in result.parameters.items()
    )
    metrics = [
        _number(result.metrics.get(key), full_precision=full_precision)
        for key in ("sse", "rmse", "mae", "max_abs", "r2", "r")
    ]
    fe = _number(result.fe, full_precision=full_precision) if result.fe else (
        "0" if full_precision else "—"
    )
    return (
        rank, result.formula, parameters, result.value_formula, *metrics,
        result.complexity, fe,
    )


def _worker(queue, cancel, rows, options):
    started = perf_counter()
    options = dict(options)
    engine = options.pop("engine", _BUILTIN)
    try:
        def progress(done, total):
            queue.put(("progress", done, total))

        def phase(value):
            queue.put(("phase", value))

        def partial(fit):
            queue.put(("partial", [fit]))

        def native_diagnostics(summary):
            queue.put(("native_fe", summary))

        result = formula_search.search_formulas_with_engine(
            rows, engine=engine, cancel_event=cancel, progress=progress,
            on_candidate=partial, on_phase=phase, on_diagnostics=native_diagnostics,
            **options,
        )
        queue.put(("done", result))
    except Exception as exc:
        code = getattr(exc, "code", None)
        elapsed = perf_counter() - started
        if code == "cancelled":
            log.info("formula search worker cancelled engine=%s elapsed=%.3fs", engine, elapsed)
            queue.put(("done", {
                "status": "cancelled", "results": [], "screened": 0, "fe": 0,
                "fe_limit": 0, "elapsed": elapsed, "algorithm": engine, "engine": engine,
                "cancelled": True, "diagnostics": None,
            }))
        elif code:
            log.exception(
                "formula search engine failed engine=%s code=%s elapsed=%.3fs",
                engine, code, elapsed,
            )
            detail = getattr(exc, "detail", "") or getattr(exc, "diagnostic", "")
            queue.put(("engine_error", engine, code, detail))
        else:
            log.exception("formula search worker failed engine=%s elapsed=%.3fs", engine, elapsed)
            queue.put(("error", str(exc)))


class FormulaSearchPanel(Panel):
    def __init__(self, form):
        super().__init__(form, "搜索状态", "fs_title")
        self.root = form.root
        self.data_sheet = self.ui["拟合数据表"]
        self.result_sheet = self.ui["拟合结果表"]
        self.canvas = self.ui["拟合图容器"]
        self.help_text = self.ui["帮助文本"].text
        self.canvas.configure(highlightthickness=0)
        self.help_text.configure(wrap="word", font=(self.family, 10), padx=12, pady=10, spacing3=3)
        self.enable_find(self.help_text)
        self.source = self.data.get("source", "")
        self.block = self.data.get("block")
        self.append_script = self.data.get("append_script") or self.data.get("append_source")
        self.tables = []
        self.headers = ("x", "y")
        self.matrix = []
        self.results = []
        self.sorted_results = []
        self._all_filtered = []
        self._rank = {}
        self._filters = {}
        self._result_sort = None
        self._active_rows = []
        self._result_data = []
        self._active_headers = ("x", "y")
        self._result_source_label = ""
        self.busy = False
        self.closing = False
        self.cancel_event = None
        self.queue = SimpleQueue()
        self._after = None
        self._loading = True
        self._setting_difficulty = False
        self._last_result = None
        self._selected = None
        self._plotted_result = None
        self._column_plot = None
        self._result_limit = 24
        self._search_result_limit = 24
        self._engine = _BUILTIN
        self._budget_choices = dict(_DEFAULT_BUDGET)
        self._function_choices = {engine: (_ALL_FUNCTIONS,) for engine in _ENGINES}
        self._live_results = {}
        self._native_fe = None
        self._displayed_live_count = 0
        self._last_live_render = 0.0
        self._user_selection = False
        self._status_key = "fs_waiting"
        self._header_popup = None
        self._result_popup = None
        self.colors = Style.get_instance().colors
        self._configure_texts()
        self._configure_tables()
        self._configure_controls()
        self._install_result_menu()
        self._load_initial_table()
        self._loading = False
        self._set_running(False)
        log.info("formula search window initialized language=%s tables=%d", self.lang, len(self.tables))

    # ---------- localisation and initial configuration ----------
    def _configure_texts(self):
        self.root.title("mathParam    ·    " + self.t("fs_title"))
        self.labels({
            "模式标签": "fs_engine", "优化器标签": "fs_optimizer",
            "函数标签": "fs_functions", "数量标签": "fs_result_limit",
            "排序标签": "fs_sort_metric", "预算标签": "fs_budget",
            "难度标签": "fs_difficulty", "难度说明标签": "fs_difficulty_level",
        })
        buttons = {
            "开始搜索": "fs_start", "停止搜索": "fs_stop", "载入当前表格": "fs_load_current",
            "粘贴数据": "paste_data", "复制选中": "fs_copy_selected",
            "复制全部": "fs_copy_all", "查看帮助": "fs_help", "关闭": "close",
        }
        for name, key in buttons.items():
            self.ui[name].configure(text=self.t(key))
        for name, key in (("数据页", "fs_data_tab"), ("结果页", "fs_result_tab"), ("帮助页", "fs_help_tab")):
            try:
                self.ui["拟合选项卡"].tab(self.ui[name], text=self.t(key))
            except Exception:
                log.debug("formula search tab text update unavailable name=%s", name)
        self.ui["数据状态"].configure(text=self.t("fs_data_hint"), bootstyle="secondary")
        self.ui["选中公式"].configure(text=self.t("fs_select_formula"), bootstyle="secondary")
        self.write(self.help_text, self.t("fs_help_text"))
        self.help_controls({
            "开始搜索": "fs_data_hint", "停止搜索": "fs_progress_hint",
            "载入当前表格": "fs_data_hint", "粘贴数据": "fs_data_hint",
            "查看帮助": "fs_help_text", "示例选择": "fs_data_hint",
            "拟合数据表": "fs_data_hint", "拟合结果表": "fs_select_formula",
            "拟合图容器": "fs_select_formula", "搜索状态": "fs_waiting",
            "模式标签": "fs_engine_help", "搜索模式": "fs_engine_help",
            "优化器标签": "fs_optimizer_help", "参数优化算法": "fs_optimizer_help",
            "函数标签": "fs_functions_help", "函数范围": "fs_functions_help",
            "数量标签": "fs_result_limit_help", "公式数量": "fs_result_limit_help",
            "预算标签": "fs_budget_help", "候选预算": "fs_budget_help",
            "难度标签": "fs_difficulty_help", "搜索难度": "fs_difficulty_help",
            "难度说明": "fs_difficulty_help",
        })

    def _configure_tables(self):
        self.result_sheet.headers([self.t(key) for key in _RESULT_HEADERS], redraw=False)
        self.result_sheet.set_column_widths(self._scaled_widths(_RESULT_WIDTHS))
        self.result_sheet.bind("<<SheetSelect>>", self._result_selected, add="+")
        self.data_sheet.bind("<<SheetModified>>", self._data_edited, add="+")
        self.canvas.bind("<Configure>", lambda _event: self._draw_chart(), add="+")

    def _set_choices(self, name, items, selected=None, *, multiselect=False):
        control = self.ui[name]
        try:
            control.configure(font=(self.family, 10))
        except Exception:
            pass
        prepared = []
        selected_values = set(selected if isinstance(selected, (list, tuple, set)) else
                              (() if selected is None else (selected,)))
        for text, value in items:
            prepared.append({
                "text": str(text), "user_data": value,
                "selected": value in selected_values,
            })
        control.set_items(prepared, silent=True)
        if not multiselect and not selected_values and prepared:
            control.set_selected_indices([0], silent=True)

    def _populate_budget(self, engine):
        values = _ENGINE_BUDGETS[engine]
        items = []
        for value in values:
            if engine == _AI_FEYNMAN:
                items.append((str(int(value) // 60), value))
            else:
                items.append((value, value))
        selected = self._budget_choices.get(engine, _DEFAULT_BUDGET[engine])
        if selected not in values:
            selected = _DEFAULT_BUDGET[engine]
        self._set_choices("候选预算", items, selected)
        key = {"builtin": "fs_budget", "pysr": "fs_py_iterations",
               "ai_feynman": "fs_time_budget"}[engine]
        self.ui["预算标签"].configure(text=self.t(key), font=(self.family, 10))

    def _select_by_value(self, name, value):
        items = self.ui[name].get_items()
        for index, item in enumerate(items):
            if str(item.get("user_data")) == str(value):
                self.ui[name].set_selected_indices([index], silent=True)
                return True
        return False

    def _populate_functions(self, engine):
        items = [(self.t("fs_all_functions"), _ALL_FUNCTIONS)]
        if engine == _BUILTIN:
            operators = DEFAULT_OPERATORS
        elif engine == _PYSR:
            from .pysr_formula_backend import PYSR_OPERATORS
            operators = PYSR_OPERATORS
        else:
            operators = ()
        for operator in operators:
            items.append((_OPERATOR_LABELS.get(operator, operator), operator))
        chosen = self._function_choices.get(engine, (_ALL_FUNCTIONS,))
        valid = {value for _, value in items}
        chosen = tuple(value for value in chosen if value in valid) or (_ALL_FUNCTIONS,)
        self._function_choices[engine] = chosen
        self._set_choices("函数范围", items, list(chosen), multiselect=True)

    def _configure_controls(self):
        self._set_choices("搜索模式", [
            (self.t("fs_native"), _BUILTIN),
            (_ENGINE_NAMES[_PYSR], _PYSR),
            (_ENGINE_NAMES[_AI_FEYNMAN], _AI_FEYNMAN),
        ], _BUILTIN)
        self._set_choices("参数优化算法", optimizer_choices(self.lang), formula_search.ALGORITHM)
        self._populate_functions(_BUILTIN)
        self._set_choices("公式数量", [
            (self.t("fs_all_results") if value == "all" else value, value)
            for value in _RESULT_LIMITS
        ], "24")
        self._set_choices("排序指标", [
            (self.t(key), metric) for metric, _descending, key in _METRICS
        ], "sse")
        self._populate_budget(_BUILTIN)
        self._populate_examples()
        slider = self.ui["搜索难度"]
        self._setting_difficulty = True
        try:
            slider.configure(from_=0, to=4, command=self._difficulty_changed)
            slider.set(2)
        finally:
            self._setting_difficulty = False
        self._update_difficulty_note(2)
        self.ui["搜索进度"].configure(maximum=100, value=0)
        self.ui["搜索进度值"].configure(text="0 / 0")
        self._set_status("fs_waiting")

    def _populate_examples(self):
        labels = [self.t("fs_current_table")] + [self.t(example["label_key"]) for example in FORMULA_EXAMPLES]
        self.dropdown("示例选择", labels, 0)

    def _scaled_widths(self, widths):
        scale = self.root.winfo_fpixels("1i") / 96.0
        return [round(width * scale) for width in widths]

    def bind_actions(self):
        self.bind({
            "开始搜索": self.start, "停止搜索": self.stop,
            "载入当前表格": self.load_current_table, "粘贴数据": self.paste_data,
            "复制选中": self.copy_selected, "复制全部": self.copy_all,
            "查看帮助": self.show_help, "关闭": self.form.关闭窗口,
            "示例选择": self._example_changed, "排序指标": self._sort_changed,
        })
        self.ui["搜索难度"].configure(command=self._difficulty_changed)
        self.ui["搜索模式"].configure(on_selection_changed=self._mode_changed)
        self.ui["函数范围"].configure(on_selection_changed=self._function_scope_changed)
        self.ui["候选预算"].configure(on_selection_changed=self._budget_changed)
        self.ui["公式数量"].configure(on_selection_changed=self._limit_changed)

    # ---------- mode and option callbacks ----------
    def _mode_changed(self):
        if self._loading or self.busy:
            return
        backend = self.ui["搜索模式"].get_value() or _BUILTIN
        if backend not in _ENGINES:
            backend = _BUILTIN
        if backend == self._engine:
            self._set_engine_controls(False)
            return
        current_budget = self.ui["候选预算"].get_value()
        if current_budget is not None:
            self._budget_choices[self._engine] = current_budget
        self._function_choices[self._engine] = tuple(self.ui["函数范围"].get_selected_values())
        self._engine = backend
        self._populate_budget(backend)
        self._populate_functions(backend)
        self._set_engine_controls(self.busy)
        self._update_difficulty_note(self._difficulty_level())
        log.debug("formula search backend changed backend=%s", backend)

    def _function_scope_changed(self):
        if self._loading or self.busy:
            return
        selected = list(self.ui["函数范围"].get_selected_values())
        if not selected:
            selected = [_ALL_FUNCTIONS]
            self.ui["函数范围"].set(selected, silent=True)
        if _ALL_FUNCTIONS in selected and len(selected) > 1:
            previous = self._function_choices.get(self._engine, (_ALL_FUNCTIONS,))
            if _ALL_FUNCTIONS in previous:
                selected = [value for value in selected if value != _ALL_FUNCTIONS]
            else:
                selected = [_ALL_FUNCTIONS]
            self.ui["函数范围"].set(selected, silent=True)
        self._function_choices[self._engine] = tuple(selected)
        log.debug("formula search function scope engine=%s functions=%s", self._engine, selected)

    def _budget_changed(self):
        if self._loading or self.busy:
            return
        value = self.ui["候选预算"].get_value()
        if value is not None:
            self._budget_choices[self._engine] = value
        self._update_difficulty_note(self._difficulty_level())

    def _limit_changed(self):
        if self._loading or self.busy:
            return
        self._result_limit = self._selected_limit()
        if self.results:
            self._sort_results(preserve_selection=True)

    def _selected_limit(self):
        value = self.ui["公式数量"].get_value()
        if value in (None, ""):
            return self._result_limit
        return None if value == "all" else int(value)

    def _difficulty_level(self):
        try:
            return max(0, min(4, int(round(float(self.ui["搜索难度"].get())))))
        except (TypeError, ValueError):
            return 2

    # ---------- data loading ----------
    def _load_initial_table(self):
        self.tables = data_api.table_views(self.source, self.block) if self.source else []
        if not self.tables:
            self._put_matrix(("x", "y"), [], "")
            self._set_status("fs_no_table")
            return
        self._load_table_view(self.tables[0])

    def _load_table_view(self, view):
        source_label = view.get("name") or "table"
        try:
            numeric = data_api.numeric_view(view)
        except ValueError:
            log.warning("formula search table view unusable name=%s", source_label)
            self._put_matrix(("x", "y"), [], source_label)
            self._set_status("fs_bad_sheet")
            return False
        self._put_matrix(numeric["columns"], numeric["rows"], source_label)
        if numeric["dropped"]:
            log.info("formula search dropped non-finite rows=%d table=%s", numeric["dropped"], source_label)
        return True

    def load_current_table(self):
        if self.busy:
            return False
        self.dropdown("示例选择", [self.t("fs_current_table")]
                      + [self.t(example["label_key"]) for example in FORMULA_EXAMPLES], 0)
        self.tables = data_api.table_views(self.source, self.block) if self.source else []
        if not self.tables:
            self._put_matrix(("x", "y"), [], "")
            self._set_status("fs_no_table")
            return False
        ok = self._load_table_view(self.tables[0])
        log.info("formula search current table load ok=%s", ok)
        return ok

    def _example_changed(self, *_args):
        if self.busy or self._loading:
            return
        index = self.ui["示例选择"].current()
        if index <= 0:
            self.load_current_table()
            return
        if index - 1 >= len(FORMULA_EXAMPLES):
            return
        example = FORMULA_EXAMPLES[index - 1]
        self._put_matrix(example["headers"], example["rows"], self.t(example["label_key"]))
        self._set_status("fs_waiting")
        log.info("formula search example selected key=%s rows=%d", example["key"], len(example["rows"]))

    def _put_matrix(self, headers, rows, source_label):
        previous = self._loading
        self._loading = True
        try:
            self.data_sheet.close_text_editor(set_data=False)
            self.data_sheet.deselect(redraw=False)
            self.data_sheet.set_sheet_data([list(row) for row in rows], redraw=False)
            self.data_sheet.headers(list(headers), redraw=False)
            self.data_sheet.sheet_display_dimensions(
                total_rows=max(16, len(rows) + 1), total_columns=len(headers))
            self.data_sheet.set_column_widths(self._scaled_widths([140] * len(headers)))
            self.data_sheet.reset_undos()
            self.data_sheet.redraw()
            self.headers = tuple(headers)
            self.matrix = [list(row) for row in rows]
            self._active_rows = [list(row) for row in rows]
            self._active_headers = tuple(headers)
            self._result_source_label = source_label
            self.ui["数据状态"].configure(
                text=(f"{source_label or self.t('fs_current_table')} · {len(rows)} {self.t('rows')} · "
                      f"{max(0, len(headers) - 1)} {self.t('fs_predictors')} · "
                      f"{self.t('fs_response')} {headers[-1] if headers else 'y'}"),
                bootstyle="secondary")
            self._clear_results()
            self._progress(0, 0, 0)
            self._select_tab("数据页")
        finally:
            self._loading = previous

    def _data_edited(self, _event=None):
        if self._loading or self.busy:
            return
        self._clear_results()
        self.ui["数据状态"].configure(text=self.t("fs_data_hint"), bootstyle="secondary")
        self._set_status("fs_waiting")

    def paste_data(self):
        if self.busy:
            return False
        try:
            rows = data_api.parse_clipboard(self.root.clipboard_get())
        except (tk.TclError, ValueError):
            self._set_status("fs_clipboard_error")
            return False
        headers = ("x", "y") if len(rows[0]) == 2 else (
            tuple(f"x{i}" for i in range(1, len(rows[0]))) + ("y",))
        self.dropdown("示例选择", [self.t("fs_current_table")]
                      + [self.t(example["label_key"]) for example in FORMULA_EXAMPLES], 0)
        self._put_matrix(headers, rows, self.t("paste_data"))
        self._set_status("fs_waiting")
        log.info("formula search pasted rows=%d cols=%d", len(rows), len(headers))
        return True

    # ---------- searching ----------
    def _read_sheet(self):
        self.data_sheet.close_text_editor()
        raw = self.data_sheet.get_sheet_data()
        rows = []
        for row in raw:
            cells = ["" if cell is None else str(cell).strip() for cell in row]
            if any(cells):
                rows.append(cells)
        if not rows:
            raise ValueError("formula_search_rows")
        width = len(rows[0])
        if width < 2 or any(len(row) != width for row in rows):
            raise ValueError("formula_search_columns")
        rows = [row for row in rows if any(row)]
        if rows:
            try:
                [float(cell.replace("−", "-")) for cell in rows[0]]
            except ValueError:
                rows = rows[1:]
        if len(rows) < 2:
            raise ValueError("formula_search_rows")
        values = []
        for row in rows:
            try:
                values.append([float(cell.replace("−", "-")) for cell in row])
            except ValueError:
                raise ValueError("formula_search_number") from None
        if not all(math.isfinite(value) for row in values for value in row):
            raise ValueError("formula_search_number")
        return values

    def _selected_operators(self):
        selected = tuple(self.ui["函数范围"].get_selected_values())
        if not selected:
            raise ValueError("formula_search_scope")
        if _ALL_FUNCTIONS in selected:
            return None
        return selected

    def _engine_label(self):
        return _ENGINE_NAMES.get(self._engine, "") or self.t("fs_native")

    def _set_engine_status(self, mode):
        key = {
            "preparing": "fs_engine_preparing",
            "starting": "fs_engine_starting",
            "warming": "fs_engine_starting",
            "searching": "fs_engine_searching",
        }.get(mode, "fs_engine_searching")
        self._set_status(key)

    def start(self):
        if self.busy:
            return False
        try:
            rows = self._read_sheet()
        except ValueError:
            self._select_tab("数据页")
            self._set_status("fs_bad_sheet")
            log.warning("formula search start rejected invalid sheet")
            return False
        engine = self.ui["搜索模式"].get_value() or _BUILTIN
        if engine not in _ENGINES:
            engine = _BUILTIN
        if engine != _BUILTIN:
            from app_paths import resource_path
            from .update_parts import ANCHORS
            key = "pysr" if engine == _PYSR else "aifeynman"
            if not resource_path(ANCHORS[key]).is_file():
                log.info("optional formula engine missing engine=%s", engine)
                messagebox.showinfo(self.t("parts_"+key), self.t("parts_missing"), parent=self.root)
                return False
        try:
            budget_value = self.ui["候选预算"].get_value() or _DEFAULT_BUDGET[engine]
            budget = int(budget_value)
        except (TypeError, ValueError):
            self._set_status("fs_bad_sheet")
            return False
        difficulty = self._difficulty_level()
        limit = self._selected_limit()
        optimizer = self.ui["参数优化算法"].get_value() if engine == _BUILTIN else None
        if engine == _BUILTIN and optimizer not in formula_search.FORMULA_OPTIMIZERS:
            optimizer = formula_search.ALGORITHM
        try:
            operators = self._selected_operators() if engine != _AI_FEYNMAN else None
        except ValueError:
            self._set_status("fs_scope_required")
            return False
        if engine == _BUILTIN:
            options = dict(engine=engine, optimizer=optimizer, candidate_budget=budget,
                           operators=operators, difficulty=difficulty, seed=17, max_results=limit)
        elif engine == _PYSR:
            options = dict(engine=engine, budget=budget, operators=operators, max_results=limit,
                           timeout_seconds=_PYSR_TIMEOUTS[difficulty])
        else:
            bf_time, degree, epochs = _FEYNMAN_PRESETS[difficulty]
            options = dict(engine=engine, budget=budget, max_results=limit,
                           bf_try_time=bf_time, polyfit_deg=degree, nn_epochs=epochs)
        col_count = len(rows[0])
        headers = self.headers if len(self.headers) == col_count else (
            ("x", "y") if col_count == 2 else tuple(f"x{i}" for i in range(1, col_count)) + ("y",))
        self._active_rows = [list(row) for row in rows]
        self._result_data = [list(row) for row in rows]
        self._active_headers = tuple(headers)
        self._result_source_label = self._result_source_label or self.t("fs_current_table")
        self._search_result_limit = limit
        self._result_limit = limit
        self._live_results = {}
        self._native_fe = None
        self._displayed_live_count = 0
        self._last_live_render = 0.0
        self._user_selection = False
        self._clear_results()
        self._set_running(True)
        self._select_tab("结果页")
        self._progress(0, 0, 0)
        progress_widget = self.ui["搜索进度"]
        if engine == _BUILTIN:
            progress_widget.configure(mode="determinate", value=0)
            self._set_status("fs_preparing")
        else:
            progress_widget.configure(mode="indeterminate")
            progress_widget.start(15)
            self._set_engine_status("preparing")
        self.cancel_event = Event()
        log.info(
            "formula search start engine=%s optimizer=%s rows=%d cols=%d options=%s",
            engine, optimizer, len(rows), col_count, options,
        )
        Thread(
            target=_worker,
            args=(self.queue, self.cancel_event, rows, options),
            name="mathParam-formula-search",
            daemon=True,
        ).start()
        self._poll()
        return True

    def _poll(self):
        self._after = None
        if self.form.root.winfo_exists() is False:
            return
        live_changed = False
        while True:
            try:
                message = self.queue.get_nowait()
            except Empty:
                break
            kind = message[0]
            if kind == "progress":
                _, done, total = message
                if self._engine == _BUILTIN:
                    self._progress(done, total, 0)
                    if self.cancel_event is not None and not self.cancel_event.is_set():
                        self.status.configure(
                            text=f"{self.t('fs_progress')} {done}/{total}"
                            + (f" · {self.t('fs_optimizer')} {self._active_optimizer()}"
                               if self._active_optimizer() else ""))
                continue
            if kind == "phase":
                if self.cancel_event is not None and not self.cancel_event.is_set():
                    self._set_engine_status(message[1])
                continue
            if kind == "native_fe":
                self._native_fe = message[1]
                continue
            if kind == "partial":
                for fit in message[1]:
                    key = _formula_key(fit)
                    if key not in self._live_results:
                        self._live_results[key] = fit
                        live_changed = True
                continue
            if kind == "engine_error":
                self._finish_engine_error(*message[1:])
                return
            if kind == "error":
                self._finish_error(message[1])
                return
            if kind == "done":
                self._finish_search(message[1])
                return
        if live_changed and self._live_results:
            now = perf_counter()
            if now - self._last_live_render >= 0.15:
                self._publish_live()
        self._after = self.root.after(45, self._poll)

    def _active_optimizer(self):
        if self._engine != _BUILTIN:
            return ""
        return self.ui["参数优化算法"].get_value() or formula_search.ALGORITHM

    def _publish_live(self, *, force=False):
        if not self._live_results:
            return
        now = perf_counter()
        if not force and now - self._last_live_render < 0.15:
            return
        self._last_live_render = now
        self._displayed_live_count = len(self._live_results)
        self.results = list(self._live_results.values())
        self._sort_results(preserve_selection=not force)
        if self.cancel_event is not None and not self.cancel_event.is_set():
            best = min(
                (fit.metrics.get("rmse") for fit in self.results
                 if fit.metrics.get("rmse") is not None),
                default=None,
            )
            suffix = f" · RMSE {best:.6g}" if best is not None else ""
            self.status.configure(text=f"{self.t('fs_live_found')} {len(self.results)}{suffix}")

    def _finish_error(self, detail):
        self._stop_progress()
        self._set_running(False)
        self._set_status("fs_failed")
        log.warning("formula search failed detail=%s", detail)
        if self.closing:
            self.root.after_idle(self.form.关闭窗口)

    def _finish_engine_error(self, engine, code, detail=""):
        self._stop_progress()
        self._set_running(False)
        if code in ("timeout", "startup_timeout"):
            self._set_status("fs_engine_timeout")
        elif code == "invalid_data":
            self._set_status("fs_pysr_invalid_data" if engine == _PYSR else "fs_aif_invalid_data")
            self._select_tab("数据页")
        elif code in _ENGINE_ENV_ERRORS:
            self._set_status("fs_engine_unavailable")
        else:
            self._set_status("fs_engine_failed")
        log.warning("formula search engine error engine=%s code=%s detail=%s", engine, code, detail)
        if self.closing:
            self.root.after_idle(self.form.关闭窗口)

    def _finish_search(self, result):
        self._stop_progress()
        self._set_running(False)
        self._last_result = result
        final_results = list(result.get("results", ()))
        if final_results:
            # The completed payload is authoritative and ranked. Live batches
            # may have arrived in completion order, so never let their insertion
            # order become the visible result order after completion.
            self.results = sorted(
                final_results,
                key=lambda fit: (fit.metrics.get("sse", math.inf), fit.complexity),
            )
        elif result.get("cancelled") and self._live_results:
            self.results = sorted(
                self._live_results.values(),
                key=lambda fit: (fit.metrics.get("sse", math.inf), fit.complexity),
            )
        else:
            self.results = []
        self._result_data = [list(row) for row in self._active_rows]
        self._result_limit = self._search_result_limit
        self._sort_results(preserve_selection=False)
        self._progress(len(self.results), max(1, len(self.results)), 100)
        engine = result.get("engine", self._engine)
        if result.get("cancelled"):
            if self.results:
                self.status.configure(text=f"{self.t('fs_cancelled')} · {len(self.sorted_results)}")
            else:
                self._set_status("fs_cancelled")
        elif self.results:
            elapsed = result.get("elapsed", 0.0)
            text = f"{self.t('fs_completed')} · {len(self.sorted_results)}/{len(self.results)} · {elapsed:.2f} s"
            if engine == _BUILTIN:
                text += f" · FE {result.get('fe', 0)}/{result.get('fe_limit', 0)}"
            else:
                text += f" · {self._engine_label()}"
            self.status.configure(text=text)
        else:
            self._set_status("fs_no_result")
        if self.results:
            from .session_panels import publish
            publish(self,"formulas")
        log.info(
            "formula search finished engine=%s status=%s results=%d displayed=%d fe=%d elapsed=%.3f",
            engine, result.get("status"), len(self.results), len(self.sorted_results),
            result.get("fe", 0), result.get("elapsed", 0.0),
        )
        if self.closing:
            self.root.after_idle(self.form.关闭窗口)

    def _stop_progress(self):
        self.cancel_event = None
        progress = self.ui["搜索进度"]
        try:
            progress.stop()
            progress.configure(mode="determinate")
        except Exception:
            log.debug("formula search progress reset unavailable", exc_info=True)

    def stop(self):
        if self.busy and self.cancel_event is not None and not self.cancel_event.is_set():
            self.cancel_event.set()
            self._set_status("fs_cancelled")
            self.ui["停止搜索"].configure(state="disabled")
            log.info("formula search stop requested")

    def _progress(self, done, total, percent):
        if total > 0:
            value = min(100, round(100 * done / total))
        else:
            value = percent
        self.ui["搜索进度"].configure(value=value)
        self.ui["搜索进度值"].configure(text=f"{done} / {total}")

    def _set_running(self, running):
        self.busy = running
        self.ui["开始搜索"].configure(state="disabled" if running else "normal")
        self.ui["停止搜索"].configure(state="normal" if running else "disabled")
        for name in ("示例选择", "载入当前表格", "粘贴数据", "搜索模式",
                     "公式数量", "排序指标", "候选预算", "搜索难度"):
            self.ui[name].configure(state="disabled" if running else "normal")
        self._set_engine_controls(running)
        self._set_copy_state()

    def _set_engine_controls(self, running):
        optimizer_enabled = not running and self._engine == _BUILTIN
        functions_enabled = not running and self._engine != _AI_FEYNMAN
        self.ui["参数优化算法"].configure(state="normal" if optimizer_enabled else "disabled")
        self.ui["函数范围"].configure(state="normal" if functions_enabled else "disabled")

    def _set_copy_state(self):
        self.ui["复制全部"].configure(
            state="normal" if (not self.busy and self._all_filtered) else "disabled",
        )
        self.ui["复制选中"].configure(
            state="normal" if (not self.busy and self._selected is not None) else "disabled",
        )

    def _clear_results(self):
        self.results = []
        self.sorted_results = []
        self._all_filtered = []
        self._rank = {}
        self._live_results = {}
        self._displayed_live_count = 0
        self._native_fe = None
        self._selected = None
        self._plotted_result = None
        self._column_plot = None
        self._user_selection = False
        self.result_sheet.set_sheet_data([], redraw=False)
        self.ui["选中公式"].configure(text=self.t("fs_select_formula"), bootstyle="secondary")
        self._set_copy_state()
        self._draw_chart()

    # ---------- results and context menus ----------
    def _install_result_menu(self):
        sheet = self.result_sheet
        self._header_popup = tk.Menu(sheet, tearoff=False)
        self._result_popup = tk.Menu(sheet, tearoff=False)
        for widget, callback in ((sheet.CH, self._header_context), (sheet.MT, self._result_context)):
            tag = f"formula-context-{widget}"
            widget.bindtags((tag, *widget.bindtags()))
            binding = widget.bind_class(tag, "<Button-3>", callback)

            def release(_event, widget=widget, tag=tag, binding=binding):
                try:
                    widget.unbind_class(tag, "<Button-3>")
                    widget._root().deletecommand(binding)
                except Exception:
                    pass

            widget.bind("<Destroy>", release, add="+")

    def _popup(self, menu, event):
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def _header_context(self, event):
        column = self.result_sheet.identify_column(event, allow_end=False)
        if column is None or not 0 <= column < len(_RESULT_HEADERS):
            return None
        menu = self._header_popup
        menu.delete(0, "end")
        if column in _NUMERIC_COLUMNS:
            menu.add_command(label=self.t("fs_col_sort_asc"),
                             command=lambda: self._sort_column(column, False))
            menu.add_command(label=self.t("fs_col_sort_desc"),
                             command=lambda: self._sort_column(column, True))
            menu.add_command(label=self.t("fs_col_filter"),
                             command=lambda: self._set_column_filter(column))
            menu.add_command(label=self.t("fs_col_clear_filter"),
                             command=lambda: self._clear_column_filter(column),
                             state="normal" if column in self._filters else "disabled")
            menu.add_separator()
        menu.add_command(label=self.t("fs_col_copy"),
                         command=lambda: self._copy_column(column))
        if column in _NUMERIC_COLUMNS:
            menu.add_command(label=self.t("fs_plot_column"),
                             command=lambda: self._plot_result_column(column))
        return self._popup(menu, event)

    def _result_context(self, event):
        row = self.result_sheet.identify_row(event, allow_end=False)
        if row is None or not 0 <= row < len(self.sorted_results):
            return None
        self.result_sheet.select_cell(row, 1, run_binding_func=False)
        self._result_selected()
        menu = self._result_popup
        menu.delete(0, "end")
        menu.add_command(label=self.t("fs_copy_selected"), command=self.copy_selected)
        menu.add_command(label=self.t("fs_refine_title"), command=self._refine_selected,
                         state="normal" if self.append_script and self._selected is not None else "disabled")
        fit = self.sorted_results[row]
        if fit.diagnostics is not None:
            menu.add_command(label=self.t("fs_diag_title"),
                             command=lambda: self._show_fit_diagnostics(fit))
        return self._popup(menu, event)

    def _show_fit_diagnostics(self, fit):
        diagnostics = fit.diagnostics
        lines = [fit.formula, f"{self.t('fs_optimizer')}: {fit.algorithm}"]
        if diagnostics is None:
            return
        if diagnostics.nonlinear_parameters:
            before = _number(diagnostics.initial_rmse)
            after = _number(fit.metrics.get("rmse"))
            lines.extend([
                self.t("fs_diag_nonlinear"),
                f"RMSE: {before} → {after}",
                f"FE: {diagnostics.evaluations}/{diagnostics.fe_limit}",
            ])
        else:
            lines.extend([
                self.t("fs_diag_linear"),
                f"RMSE: {_number(fit.metrics.get('rmse'))}",
            ])
        if diagnostics.at_shape_bound:
            lines.append(f"{self.t('fs_diag_bound')}: {diagnostics.assessment}")
        messagebox.showinfo(self.t("fs_diag_title"), "\n".join(lines), parent=self.root)

    def _refine_selected(self):
        if self._selected is None or not callable(self.append_script):
            return False
        try:
            suffix = self.t("fs_refine_title")
            title = f"{self._selected.formula} · {suffix}"
            script = formula_search.build_formula_refinement_script(
                self._selected, self._result_data, title=title,
            )
            self.append_script(script)
            self._set_status("fs_refine_added")
            log.info("formula refinement appended formula=%s", self._selected.formula)
            return True
        except Exception:
            log.exception("formula refinement append failed")
            self._set_status("fs_refine_failed")
            return False

    def _sort_changed(self, *_args):
        if self.busy:
            return
        self._result_sort = None
        self._sort_results(preserve_selection=True)

    def _sort_column(self, column, descending):
        metric = _NUMERIC_COLUMNS.get(column)
        if metric is None:
            return
        self._result_sort = (metric, descending)
        self._sort_results(preserve_selection=True)

    def _set_column_filter(self, column):
        bounds = self._filters.get(column, (None, None))
        raw = simpledialog.askstring(
            self.t("fs_col_filter"),
            self.t("fs_filter_prompt"),
            initialvalue=", ".join("" if x is None else repr(x) for x in bounds),
            parent=self.root,
        )
        if raw is None:
            return
        try:
            parts = raw.replace("，", ",").split(",")
            if len(parts) != 2:
                raise ValueError(raw)
            lower, upper = (float(x.strip()) if x.strip() else None for x in parts)
            if (any(x is not None and not math.isfinite(x) for x in (lower, upper))
                    or lower is not None and upper is not None and lower > upper):
                raise ValueError(raw)
        except ValueError:
            self._set_status("fs_filter_invalid")
            return
        if lower is None and upper is None:
            self._filters.pop(column, None)
        else:
            self._filters[column] = (lower, upper)
        self._sort_results(preserve_selection=True)
        log.debug("formula search filter column=%s range=%s", column, self._filters.get(column))

    def _clear_column_filter(self, column):
        self._filters.pop(column, None)
        self._sort_results(preserve_selection=True)

    def _copy_column(self, column):
        if not _NUMERIC_COLUMNS.get(column) or not self._all_filtered:
            return False
        label = self.t(_RESULT_HEADERS[column])
        rows = (
            (_result_row(self._rank[_formula_key(fit)], fit, full_precision=True)[column],)
            for fit in self._all_filtered
        )
        return self._copy_table((label,), rows)

    def _plot_result_column(self, column):
        if column not in _NUMERIC_COLUMNS or not self._all_filtered:
            return False
        self._column_plot = column
        self._select_tab("结果页")
        self._draw_chart()
        log.info("formula search plotted result column=%s rows=%d",
                 _NUMERIC_COLUMNS[column], len(self._all_filtered))
        return True

    def _sort_results(self, *, preserve_selection=False):
        previous_key = _formula_key(self._selected) if (preserve_selection and self._selected) else None
        chosen = self._result_sort
        if chosen is None:
            metric = self.ui["排序指标"].get_value() or "sse"
            descending = next((desc for key, desc, _ in _METRICS if key == metric), False)
        else:
            metric, descending = chosen
        ranked = sorted(
            self.results,
            key=lambda fit: (fit.metrics.get("sse", math.inf), fit.complexity),
        )
        self._rank = {_formula_key(fit): index for index, fit in enumerate(ranked, 1)}

        def numeric(fit, field):
            if field == "rank":
                return self._rank[_formula_key(fit)]
            if field == "complexity":
                return fit.complexity
            if field == "fe":
                return fit.fe
            return fit.metrics.get(field)

        def key(fit):
            value = numeric(fit, metric)
            if value is None or not math.isfinite(float(value)):
                value = math.inf
            elif descending:
                value = -value
            return value, fit.complexity, fit.metrics.get("sse", math.inf)

        def passes(fit):
            for column, (lower, upper) in self._filters.items():
                value = numeric(fit, _NUMERIC_COLUMNS[column])
                if value is None or not math.isfinite(float(value)):
                    return False
                if lower is not None and value < lower or upper is not None and value > upper:
                    return False
            return True

        self._all_filtered = sorted(filter(passes, ranked), key=key)
        if self._result_limit is None:
            self.sorted_results = list(self._all_filtered)
        else:
            self.sorted_results = self._all_filtered[:max(0, int(self._result_limit))]
        rows = [
            list(_result_row(self._rank[_formula_key(fit)], fit))
            for fit in self.sorted_results
        ]
        self.result_sheet.deselect(redraw=False)
        self.result_sheet.set_sheet_data(rows, redraw=False)
        self.result_sheet.redraw()
        self._selected = None
        if self.sorted_results:
            index = next(
                (i for i, fit in enumerate(self.sorted_results)
                 if previous_key is not None and _formula_key(fit) == previous_key),
                0,
            )
            self.result_sheet.select_cell(index, 1, run_binding_func=False)
            self._result_selected()
        else:
            self.ui["选中公式"].configure(text=self.t("fs_select_formula"), bootstyle="secondary")
            self._set_copy_state()
            self._draw_chart()

    def _result_selected(self, _event=None):
        self._column_plot = None
        selection = self.result_sheet.get_currently_selected()
        row = selection.row if selection and 0 <= selection.row < len(self.sorted_results) else None
        self._selected = self.sorted_results[row] if row is not None else None
        if row is not None and self.busy:
            self._user_selection = True
        self.ui["选中公式"].configure(
            text=self._selected.formula if self._selected else self.t("fs_select_formula"),
            bootstyle="primary" if self._selected else "secondary",
        )
        self._set_copy_state()
        self._draw_chart()

    def _draw_chart(self):
        canvas = self.canvas
        canvas.delete("all")
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 120 or height < 80:
            return
        colors = self.colors
        canvas.configure(background=colors.bg)
        if self._column_plot is not None and self._all_filtered:
            self._draw_result_column_chart(canvas, width, height, colors)
            return
        if self._selected is None or not self._active_rows:
            canvas.create_text(width / 2, height / 2, text=self.t("fs_select_formula"),
                               fill=colors.secondary, font=(self.family, 10), width=max(120, width - 48))
            return
        rows = self._active_rows
        predicted = list(self._selected.predictions)
        if len(predicted) != len(rows):
            canvas.create_text(width / 2, height / 2, text=self.t("fs_select_formula"),
                               fill=colors.secondary, font=(self.family, 10))
            return
        observed = [row[-1] for row in rows]
        one = len(self._active_headers) == 2
        if one:
            points = sorted(zip((row[0] for row in rows), observed, predicted), key=lambda item: item[0])
            xs = [item[0] for item in points]
            obs = [item[1] for item in points]
            pred = [item[2] for item in points]
            x_label = self._active_headers[0]
        else:
            xs = list(range(1, len(rows) + 1))
            obs, pred = observed, predicted
            x_label = "i"
        y_all = obs + pred
        lo_x, hi_x = min(xs), max(xs)
        lo_y, hi_y = min(y_all), max(y_all)
        if hi_x == lo_x:
            hi_x = lo_x + 1
        if hi_y == lo_y:
            hi_y = lo_y + 1
        pad_x = (hi_x - lo_x) * 0.04
        pad_y = (hi_y - lo_y) * 0.1
        lo_x, hi_x = lo_x - pad_x, hi_x + pad_x
        lo_y, hi_y = lo_y - pad_y, hi_y + pad_y
        left, right, top, bottom = 58, width - 18, 28, height - 30

        def sx(value):
            return left + (right - left) * (value - lo_x) / (hi_x - lo_x)

        def sy(value):
            return bottom - (bottom - top) * (value - lo_y) / (hi_y - lo_y)

        for i in range(4):
            y = top + (bottom - top) * i / 3
            canvas.create_line(left, y, right, y, fill=colors.border)
            value = hi_y - (hi_y - lo_y) * i / 3
            canvas.create_text(left - 6, y, anchor="e", text=_number(value), fill=colors.secondary,
                               font=(self.family, 8))
        canvas.create_line(left, top, left, bottom, fill=colors.border)
        canvas.create_line(left, bottom, right, bottom, fill=colors.border)
        canvas.create_text((left + right) / 2, height - 10, text=x_label, fill=colors.secondary,
                           font=(self.family, 9))
        canvas.create_text(14, (top + bottom) / 2, text=self._active_headers[-1], fill=colors.secondary,
                           font=(self.family, 9), angle=90)
        if len(xs) > 1:
            canvas.create_line(
                *[coord for pair in zip(xs, pred) for coord in (sx(pair[0]), sy(pair[1]))],
                fill=colors.success, width=2, smooth=False,
            )
        for x, y in zip(xs, obs):
            canvas.create_oval(sx(x) - 3, sy(y) - 3, sx(x) + 3, sy(y) + 3,
                               fill=colors.primary, outline=colors.primary)
        canvas.create_line(18, 12, 38, 12, fill=colors.success, width=2)
        canvas.create_text(44, 12, anchor="w", text=self.t("predicted") + " / " + self.t("observed"),
                           fill=colors.secondary, font=(self.family, 9))

    def _draw_result_column_chart(self, canvas, width, height, colors):
        column = self._column_plot
        field = _NUMERIC_COLUMNS[column]
        points = []
        for rank, fit in enumerate(self._all_filtered, 1):
            if field == "rank":
                value = self._rank.get(_formula_key(fit), rank)
            elif field == "complexity":
                value = fit.complexity
            elif field == "fe":
                value = fit.fe
            else:
                value = fit.metrics.get(field)
            if value is not None and math.isfinite(float(value)):
                points.append((rank, float(value)))
        label = self.t(_RESULT_HEADERS[column])
        if not points:
            canvas.create_text(width / 2, height / 2, text=self.t("fs_no_result"),
                               fill=colors.secondary, font=(self.family, 10))
            return
        xs = [item[0] for item in points]
        ys = [item[1] for item in points]
        lo_x, hi_x = 1, max(2, len(self._all_filtered))
        lo_y, hi_y = min(ys), max(ys)
        if hi_y == lo_y:
            hi_y = lo_y + 1
        pad_y = (hi_y - lo_y) * 0.1
        lo_y, hi_y = lo_y - pad_y, hi_y + pad_y
        left, right, top, bottom = 62, width - 18, 28, height - 30

        def sx(value):
            return left + (right - left) * (value - lo_x) / (hi_x - lo_x)

        def sy(value):
            return bottom - (bottom - top) * (value - lo_y) / (hi_y - lo_y)

        for i in range(4):
            y = top + (bottom - top) * i / 3
            canvas.create_line(left, y, right, y, fill=colors.border)
            value = hi_y - (hi_y - lo_y) * i / 3
            canvas.create_text(left - 6, y, anchor="e", text=_number(value), fill=colors.secondary,
                               font=(self.family, 8))
        canvas.create_line(left, top, left, bottom, fill=colors.border)
        canvas.create_line(left, bottom, right, bottom, fill=colors.border)
        canvas.create_text((left + right) / 2, height - 10, text=self.t("fs_col_rank"),
                           fill=colors.secondary, font=(self.family, 9))
        canvas.create_text(15, (top + bottom) / 2, text=label, fill=colors.secondary,
                           font=(self.family, 9), angle=90)
        if len(points) > 1:
            canvas.create_line(
                *[coord for x_value, y_value in points for coord in (sx(x_value), sy(y_value))],
                fill=colors.success, width=2,
            )
        for x_value, y_value in points:
            canvas.create_oval(sx(x_value) - 3, sy(y_value) - 3, sx(x_value) + 3, sy(y_value) + 3,
                               fill=colors.primary, outline=colors.primary)

    # ---------- copy / help / lifecycle ----------
    def _copy_table(self, headers, rows):
        buffer = io.StringIO()
        writer = csv.writer(buffer, dialect="excel-tab", lineterminator="\n")
        writer.writerow(list(headers))
        count = 0
        try:
            for row in rows:
                writer.writerow(row)
                count += 1
            self.root.clipboard_clear()
            self.root.clipboard_append(buffer.getvalue())
        except tk.TclError:
            log.exception("formula search clipboard failed rows=%d", count)
            self._set_status("fs_clipboard_error")
            return False
        log.info("formula search copied rows=%d", count)
        return True

    def copy_selected(self):
        if self._selected is None:
            self._set_status("fs_nothing_selected")
            return False
        rank = self._rank.get(_formula_key(self._selected), 1)
        ok = self._copy_table(
            [self.t(key) for key in _RESULT_HEADERS],
            [_result_row(rank, self._selected, full_precision=True)],
        )
        if ok:
            self._set_status("fs_copied_selected")
        return ok

    def copy_all(self):
        if not self._all_filtered:
            self._set_status("fs_nothing_selected")
            return False
        rows = (
            _result_row(self._rank[_formula_key(fit)], fit, full_precision=True)
            for fit in self._all_filtered
        )
        ok = self._copy_table([self.t(key) for key in _RESULT_HEADERS], rows)
        if ok:
            self._set_status("fs_copied_all")
        return ok

    def show_help(self):
        self._select_tab("帮助页")
        self._set_status("fs_help")
        log.info("formula search help shown")

    def _select_tab(self, name):
        try:
            self.ui["拟合选项卡"].select(self.ui[name])
        except Exception:
            log.debug("formula search tab select failed name=%s", name)

    def _set_status(self, key, **fields):
        self._status_key = key
        try:
            self.status.configure(text=self.t(key, **fields))
            if self._selected is None:
                self.ui["选中公式"].configure(text=self.t(key, **fields), bootstyle="primary")
        except Exception:
            log.exception("formula search status failed key=%s", key)

    def _difficulty_changed(self, value=None):
        if self._setting_difficulty:
            return
        try:
            level = max(0, min(4, int(round(float(
                value if value is not None else self.ui["搜索难度"].get()
            )))))
        except (TypeError, ValueError):
            level = 2
        if not self.busy:
            result_limit = _DIFFICULTY_RESULTS[level]
            if self._select_by_value("公式数量", result_limit):
                self._result_limit = int(result_limit)
            budget = _DIFFICULTY_BUDGETS[self._engine][level]
            if self._select_by_value("候选预算", budget):
                self._budget_choices[self._engine] = budget
        self._update_difficulty_note(level)
        log.debug("formula search difficulty level=%d engine=%s", level, self._engine)

    def _update_difficulty_note(self, level):
        fit_target, per_fe, total_fe = _DIFFICULTY_NOTES[level]
        if self._engine == _BUILTIN:
            text = f"{level + 1}/5 · {fit_target} · FE {total_fe}"
        elif self._engine == _PYSR:
            text = f"{level + 1}/5 · {int(_PYSR_TIMEOUTS[level])} s"
        else:
            bf_time, degree, epochs = _FEYNMAN_PRESETS[level]
            text = f"{level + 1}/5 · deg {degree} · BF {bf_time}s"
        self.ui["难度说明"].configure(text=text)

    def close(self):
        self.hints.dismiss()
        if self.busy:
            self.closing = True
            self.stop()
            return False
        if self._after is not None:
            try:
                self.root.after_cancel(self._after)
            except Exception:
                pass
            self._after = None
        log.info("formula search window closed results=%d", len(self.results))
        return True
