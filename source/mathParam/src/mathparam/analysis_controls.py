"""Bind the seven designer tab pages and edit named values without changing the solved model."""
from tkinter import font
from time import perf_counter

from . import documents
from .logging_api import get_logger

log = get_logger(__name__)

# Each logical field has one owner on a given page. Optional fields are absent,
# never left on a disabled or unrelated page as a source of user input.
_PREFIX = {
    "predict": "预测", "sensitivity": "灵敏度", "confidence": "置信区间",
    "slice": "切片", "surface": "曲面", "discover": "比较", "parameter_sensitivity": "敏感性",
}
_BASE = {
    "predict": ("横轴下限", "横轴上限", "取点个数", "横变量", "纵变量", "横坐标"),
    "sensitivity": ("分析候选",),
    "surface": ("纵坐标",),
    "discover": ("采用公式",),
}
_LABEL = {"横轴下限":"横轴下限标签", "横轴上限":"横轴上限标签", "取点个数":"取点个数标签",
          "横变量":"横变量提示", "纵变量":"纵变量提示", "横坐标":"横坐标提示",
          "纵坐标":"纵坐标提示", "分析候选":"候选标签", "采用公式":None}
_ROLES = set(_LABEL) | {name for name in _LABEL.values() if name}


class AnalysisTabs:
    """Translate native Notebook selection into the existing ordered analysis-kind contract."""
    def __init__(self, panel, kinds):
        self.panel, self.kinds = panel, kinds
        self.widget = panel.form.ui["分析类型"]
        self.index = 0
        self.command = None
        self.enabled = True
        self.pages = {}
        self.drafts = {}
        for kind in kinds:
            prefix = _PREFIX[kind]
            mapping = {}
            for field,label in _LABEL.items():
                base = "" if field in _BASE.get(kind, ()) else prefix + "_"
                if base+field in panel.form.ui:
                    mapping[field] = base+field
                    if label:
                        mapping[label] = base+label
            self.pages[kind] = mapping
        # A local tab style gives each function a full click target without
        # changing any other notebook in the desktop.
        base = self.widget.cget("style") or "TNotebook"
        self.style = f"Analysis.{base}"
        self.translate()
        self.widget.tk.call(self.widget._w,"configure","-style",self.style)
        self.widget.bind("<<NotebookTabChanged>>", self._changed, add="+")
        self._activate(0)

    def translate(self):
        titles = self.panel.t("analysis_tabs").split("|")
        for i,(_,title) in enumerate(zip(self.kinds,titles,strict=True)):
            self.widget.tab(i,text=title)
        self.widget.tk.call("ttk::style","configure",self.style+".Tab","-padding",
                            ("10p","3p"),"-font",(self.panel.family,10))

    def _activate(self,index):
        self.index = index
        p = self.panel
        for role in _ROLES:
            p.ui.pop(role, None)
            p._captions.pop(role, None)
        self.mapping = self.pages[self.kinds[index]]
        p.ui.update({k:p.form.ui[v] for k,v in self.mapping.items()})

    def _changed(self,event=None):
        i = self.widget.index("current")
        if i == self.index:
            return
        if self.panel.busy or not self.enabled:
            self.widget.select(self.index)
            return
        self.current(i)

    def current(self,index=None):
        if index is not None and index != self.index and self.enabled and not self.panel.busy:
            self.set_selected_indices([index])
        return self.index

    def set_selected_indices(self, indices, *, silent=False):
        i = indices[0]
        self.panel.parameters.commit()
        if self.panel._setting:
            # The selected model changed. Never transfer axes to a different model.
            self.drafts.clear()
        elif not silent:
            self._remember()
        self._activate(i)
        self.widget.select(i)
        log.debug("analysis page selected kind=%s",self.kinds[i])
        if not silent and self.command:
            self.command()
            self._recall()

    def _remember(self):
        p = self.panel
        if p.kind in ("sensitivity","confidence"):
            return
        choices = {k:p.ui[k].current() for k in ("横变量","纵变量") if k in self.mapping}
        fields = {k:v.get() for k,v in p._fields.items() if k in self.mapping}
        self.drafts[p.kind] = (choices, fields, p._grid_error, p.profile.penalty,
                               p.profile.samples_by_method.copy())

    def _recall(self):
        p = self.panel
        draft = self.drafts.get(p.kind)
        if not draft:
            return
        choices, fields, invalid, penalty, samples = draft
        for name,index in choices.items():
            if index<0 or p.ui[name].current()==index:
                continue
            p.ui[name].set_selected_indices([index],silent=True)
            if name=="横变量":
                p._x_changed()
            else:
                p._y_changed()
        p._setting = True
        try:
            for k,v in fields.items():
                p._fields[k].set(v)
            p._grid_error = invalid
        finally:
            p._setting = False
        if p.kind=="parameter_sensitivity":
            p.profile.samples_by_method = samples
            p.profile.penalty = penalty
            p.profile.sync_penalty_label()
            p.profile.refresh_message()
        elif invalid:
            p._grid_message()
        p._buttons()

    def configure(self, command=None, state=None):
        if command is not None:
            self.command = command
        if state is not None:
            self.enabled = state == "normal"
            for i in range(len(self.kinds)):
                self.widget.tab(i,state="normal" if self.enabled or i==self.index else "disabled")


class ParameterGrid:
    """The table owns an editable value column and an immutable ordered list of names."""
    def __init__(self,panel):
        self.panel = panel
        self.widget = sheet = panel.ui["参数输入"]
        self.names = self.original = self.domains = ()
        self.locked = False
        self.loading = False
        self.invalid = {}
        self._width = None
        self._desired = (135,135)
        sheet.set_options(paste_can_expand_x=False,paste_can_expand_y=False,
                          cell_auto_resize_enabled=False,table_wrap="",header_wrap="")
        sheet.disable_bindings("column_drag_and_drop","row_drag_and_drop",
                               "rc_insert_column","rc_delete_column","rc_insert_row","rc_delete_row",
                               "edit_header","edit_index","sort_cells","sort_rows","sort_columns")
        sheet.headers([panel.t("param_name"),panel.t("point_values")],redraw=False)
        sheet.bind("<<SheetModified>>",self._modified,add="+")
        sheet.MT.bind("<Configure>",self._resize,add="+")
        sheet.readonly_columns(0)
        sheet.highlight_columns(0,bg="#EDF3FA",fg="#234161",highlight_header=False,redraw=False)

    def load(self,row):
        self.names = tuple(row["parameter_names"])
        self.original = tuple(row["point"]["parameters"])
        self.domains = tuple(row.get("domains",()))
        self.restore()

    def restore(self):
        start = perf_counter()
        w = self.widget
        self.loading = True
        try:
            w.close_text_editor(set_data=False)
            w.deselect(redraw=False)
            w.reset_undos()
            rows = [[str(name),repr(v)] for name,v in zip(self.names,self.original,strict=True)]
            w.set_sheet_data(rows,redraw=False,reset_highlights=True)
            scale = w.winfo_fpixels("1i")/96
            w.set_all_row_heights(height=round(31*scale), redraw=False)
            w.set_header_height_pixels(round(34*scale),redraw=False)
            w.readonly_header([0,1])
            w.readonly_columns(0)
            w.readonly_columns(1,readonly=self.locked)
            w.highlight_columns(0,bg="#EDF3FA",fg="#234161",highlight_header=False,redraw=False)
            self.invalid = {}
            self._width = None
            measure = font.Font(root=w,font=(self.panel.family,10)).measure
            # Bound work for large parameter arrays; use horizontal scrolling
            # when a long identifier or high-precision value needs more space.
            probes = rows[:40]+sorted(rows,key=lambda r:len(r[0]),reverse=True)[:4]
            self._desired = tuple(max([measure(self.panel.t(k))+24]+[measure(r[j])+24 for r in probes])
                                  for j,k in enumerate(("param_name","point_values")))
            self._resize()
            w.set_xview(0)
            w.set_yview(0)
            if rows:
                w.select_cell(0,1,redraw=False)
            w.redraw()
        finally:
            self.loading = False
        log.debug("named analysis parameters loaded count=%d elapsed=%.5f",len(self.names),perf_counter()-start)

    def _resize(self,event=None):
        w = self.widget
        width = w.MT.winfo_width() if event is None else event.width
        if width < 40 or width == self._width:
            return
        self._width = width
        scale = w.winfo_fpixels("1i")/96
        first = max(round(width*.43), min(round(220*scale),self._desired[0]))
        second = max(width-first-5, min(round(195*scale),self._desired[1]),round(90*scale))
        w.set_column_widths([first,second])
        w.redraw()

    def enable(self,on):
        if self.locked == (not on):
            return
        self.locked = not on
        self.widget.readonly_columns(1,readonly=self.locked,redraw=True)

    def commit(self):
        if not self.loading and self.widget.MT.text_editor.open:
            self.widget.close_text_editor()

    def get(self):
        # Preserve each row boundary. A comma in a cell is never another parameter.
        return ",".join(str(r[1]).strip().replace(",", "，") for r in self.widget.MT.data)

    def _invalid(self,i,raw):
        try:
            x = documents._finite_decimal(str(raw).strip())
        except (ArithmeticError,ValueError):
            return "E034"
        if i < len(self.domains):
            d = self.domains[i]
            if ((d.get("lower") is not None and x < d["lower"])
                    or (d.get("upper") is not None and x > d["upper"])
                    or (d.get("kind") in ("integer","whole","binary") and not x.is_integer())
                    or (d.get("choices") and x not in d["choices"])):
                return "E026"
        return None

    def validate(self):
        sheet = self.widget
        old = self.invalid
        self.invalid = {}
        for i,row in enumerate(sheet.MT.data):
            problem = self._invalid(i,row[1])
            if problem:
                self.invalid[i] = problem
                if i not in old:
                    sheet.highlight_cells(i,1,bg="#FFE4E1",fg="#962318",redraw=False)
            elif i in old:
                sheet.dehighlight_cells(i,1,redraw=False)
        if self.invalid!=old:
            sheet.redraw()
        return not self.invalid

    def _modified(self,event=None):
        if self.loading or self.locked or self.panel.busy:
            return
        self.validate()
        self.panel._changed("参数输入")
        self.panel._buttons()
        log.debug("analysis parameter edit count=%d invalid=%d",len(self.names),len(self.invalid))

    def show_problem(self):
        if self.invalid:
            row = next(iter(self.invalid))
            error = self.invalid[row]
            self.panel.status.configure(text=f"{self.names[row]}   ·   {self.panel.t(error)}")
            return True
        return False


def size_results(panes):
    """Give the table, chart and report separate, user-adjustable columns."""
    def layout(event):
        if event.width < 150:
            return
        panes.sashpos(0,round(event.width*.26))
        panes.sashpos(1,round(event.width*.69))
        panes.unbind("<Configure>",binding)
    binding = panes.bind("<Configure>",layout,add="+")
