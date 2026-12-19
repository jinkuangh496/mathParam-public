# 业务代码只在首次保存时创建，后续保存窗体不会覆盖。
import sys
from pathlib import Path

# 单独运行或作为模块导入时，都能静态导入 src 下的其他 F_窗体模块。
for _parent in Path(__file__).resolve().parents:
    if _parent.name == 'src':
        if str(_parent) not in sys.path: sys.path.insert(0, str(_parent))
        break

if __package__:
    from .参数插入_ui import 参数插入_UI
else:
    from 参数插入_ui import 参数插入_UI

from py880.form_runtime.business_logging import get_logger

log = get_logger(__name__)

from tkinter import messagebox
from time import perf_counter

from mathparam.editor_actions import generate_parameter_code, validate_parameter_table
from mathparam.i18n import tr


class 参数插入(参数插入_UI):
    def _build_ui(self):
        from mathparam.panels import FormStyle
        self.style = FormStyle(self.style)
        return super()._build_ui()

    def __init__(self, root=None, 主题=None, *, 输入数据=None, 回调函数=None, 自动加载=True, 嵌入=False):
        log.info('窗体初始化开始：%s', type(self).__name__)
        super().__init__(_root=root, themename=主题, 输入数据=输入数据,
                         回调函数=回调函数, 自动加载=自动加载, 嵌入=嵌入)
        try:
            self._init_data()
            self._bind_events()
            log.info('窗体初始化完成：%s', type(self).__name__)
        except Exception:
            log.exception('窗体业务初始化失败：%s', type(self).__name__)
            if self._运行模式 == 'ui组件': self.destroy()
            else: self.root.destroy()
            raise

    def _init_data(self):
        data = self._输入数据 if isinstance(self._输入数据, dict) else {}
        self.language = data.get("language", "zh_CN")
        self.source = data.get("source", "")
        self.cursor = int(data.get("cursor", len(self.source)))
        self._loading = True
        self._decimals = ["8"] * 5
        for name, value in (("参数个数", "5"), ("参数上限", "5"), ("参数下限", "-5"),
                            ("参数初值", "0"), ("参数名称", "p")):
            self.ui[name].set(value)
        self._apply_captions()
        self._rebuild_table(5, "p", "5", "-5", "0")
        self._control_state = self._read_controls()
        self._loading = False
        log.info("parameter dialog initialized language=%s count=5", self.language)

    def t(self, key):
        return tr(self.language, key)

    def _apply_captions(self):
        self.root.title(self.t("insert_params"))
        captions = {
            "参数个数标签": "param_count", "参数名称标签": "param_name",
            "分开定义参数": "split_params", "Tab对齐": "tab_align",
            "参数上限标签": "param_upper", "参数下限标签": "param_lower",
            "参数初值标签": "param_start", "参数填表": "param_fill",
            "取消": "close", "参数状态": "param_status",
        }
        for name, key in captions.items():
            self.ui[name].configure(text=self.t(key))

    def _checked(self, name):
        widget = self.ui[name]
        variable = str(widget.cget("variable"))
        return bool(int(self.root.getvar(variable)))

    def _read_controls(self):
        return tuple(self.ui[name].get().strip() for name in
                     ("参数个数", "参数名称", "参数上限", "参数下限", "参数初值"))

    def _rebuild_table(self, count, base, upper, lower, start):
        sheet = self.ui["参数表格"]
        try:
            sheet.close_text_editor(set_data=False)
        except Exception:
            pass
        old = []
        try:
            if sheet.get_total_rows() >= 5 and sheet.get_total_columns() > 1:
                old = [str(sheet.get_cell_data(4, column) or "") for column in range(1, sheet.get_total_columns())]
        except Exception:
            old = []
        source = old if old else self._decimals
        decimals = [(source[i] if i < len(source) else (source[-1] if source else "8"))
                    for i in range(count)]
        self._decimals = decimals
        names = [f"{base}{i}" for i in range(1, count+1)]
        headers = [""] + [f"{self.t('parameters')} {i}" for i in range(1, count+1)]
        rows = [
            [self.t("param_name"), *names],
            [self.t("param_upper"), *([upper] * count)],
            [self.t("param_lower"), *([lower] * count)],
            [self.t("param_start"), *([start] * count)],
            [self.t("param_decimals"), *decimals],
        ]
        sheet.headers(headers, redraw=False)
        sheet.set_sheet_data(rows, redraw=False)
        sheet.readonly_columns(columns=[0])
        widths = [128] + [96] * count
        sheet.set_column_widths(widths)
        sheet.set_row_heights([30] * 5)
        sheet.dehighlight_all()
        sheet.redraw()
        self.ui["参数状态"].configure(text=self.t("param_status"))

    def _controls_changed(self, event=None):
        if self._loading:
            return
        state = self._read_controls()
        if state == self._control_state:
            return
        count_text, base, upper, lower, start = state
        try:
            count = int(count_text)
        except ValueError:
            count = 0
        if not 1 <= count <= 4096:
            self.ui["参数状态"].configure(text=self.t("param_count_invalid"))
            log.warning("parameter count rejected value=%r", count_text)
            return
        self._control_state = state
        self._rebuild_table(count, base, upper, lower, start)
        log.info("parameter table rebuilt count=%d base=%s", count, base)

    def _read_rows(self):
        sheet = self.ui["参数表格"]
        try:
            sheet.close_text_editor()
        except Exception:
            pass
        columns = sheet.get_total_columns()
        return [[str(sheet.get_cell_data(row, column) or "") for column in range(columns)]
                for row in range(5)]

    def _mark_errors(self, cells, severity="danger"):
        sheet = self.ui["参数表格"]
        sheet.dehighlight_all()
        color = getattr(self.style.colors, severity, self.style.colors.danger)
        for row, column in sorted(set(cells)):
            sheet.highlight_cells(row=row, column=column, bg=color)

    def _submit(self):
        started = perf_counter()
        log.info("parameter fill start")
        try:
            rows = self._read_rows()
            data = validate_parameter_table(rows)
        except ValueError as exc:
            self._mark_errors([(0, 0)])
            self.ui["参数状态"].configure(text=self.t("param_count_invalid"))
            log.warning("parameter table rejected shape=%s", exc)
            return
        errors = data["errors"]
        if errors:
            error_keys = {
                "name": "param_error_name", "number": "param_error_number",
                "decimals": "param_error_decimals", "bounds": "param_error_bounds",
                "start": "param_error_start", "fixed": "param_error_fixed",
                "grid": "param_error_grid",
            }
            self._mark_errors([(row, column) for row, column, _ in errors])
            first = next((key for _, _, kind in errors if (key := error_keys.get(kind))), "param_error_number")
            self.ui["参数状态"].configure(text=f"{self.t('error')}: {self.t(first)}")
            log.warning("parameter table invalid cells=%d", len(errors))
            return
        separate = self._checked("分开定义参数")
        tab_align = self._checked("Tab对齐")
        filled = [value is not None for value in data["decimals"]]
        if not separate and any(filled) and not all(filled):
            self._mark_errors([(4, column + 1) for column, ok in enumerate(filled) if not ok], "warning")
            self.ui["参数状态"].configure(text=self.t("param_partial_decimals"))
            messagebox.showwarning(self.t("insert_params"), self.t("param_partial_decimals"),
                                   parent=self.root)
            log.warning("batch parameter table has partial decimals")
            return
        try:
            lines = generate_parameter_code(data, separate=separate, tab_align=tab_align)
        except ValueError:
            self._mark_errors([(4, column + 1) for column, ok in enumerate(filled) if not ok], "warning")
            self.ui["参数状态"].configure(text=self.t("param_partial_decimals"))
            messagebox.showwarning(self.t("insert_params"), self.t("param_partial_decimals"),
                                   parent=self.root)
            log.warning("parameter generation rejected partial decimals")
            return
        self._返回数据 = dict(lines=lines, source=self.source, cursor=self.cursor)
        self.ui["参数状态"].configure(text=self.t("param_status"))
        log.info("parameter fill generated lines=%d separate=%s tab=%s elapsed=%.6f",
                 len(lines), separate, tab_align, perf_counter() - started)
        self.关闭窗口()

    def _bind_events(self):
        self.ui["参数填表"].configure(command=self._submit)
        self.ui["取消"].configure(command=self.关闭窗口)
        for name in ("参数个数", "参数上限", "参数下限", "参数初值"):
            widget = self.ui[name]
            widget.configure(command=self._controls_changed)
            entry = getattr(widget, "entry", None)
            if entry is not None:
                entry.bind("<Return>", self._controls_changed, add="+")
                entry.bind("<FocusOut>", self._controls_changed, add="+")
        self.ui["参数名称"].entry.bind("<Return>", self._controls_changed, add="+")
        self.ui["参数名称"].entry.bind("<FocusOut>", self._controls_changed, add="+")
        log.debug("parameter dialog actions bound")

    def _on_ui_loaded(self):
        super()._on_ui_loaded()
        # 首次显示后执行；切换标签页不会重复触发。可在这里加载数据。
        log.info('窗体界面加载完成')

    def _on_closing(self):
        log.info('收到窗体关闭请求')


def 启动():
    log.info('启动窗体：参数插入')
    ui = 参数插入.显示()
    if '--smoke-test' in sys.argv:
        ui.after(400, ui.关闭窗口)
    if ui._运行模式 == '独立': ui.root.mainloop()
    return ui


main = 启动

if __name__ == '__main__':
    启动()
