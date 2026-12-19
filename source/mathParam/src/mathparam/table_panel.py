"""Inspect and export recorded rows without parsing or evaluating the source again."""
from pathlib import Path
from tkinter import filedialog, messagebox

from . import interactive_export, prediction_views, tables, memory_view, result_pages
from .worksheet import Grid, WorkingCopy
from .logging_api import get_logger
from .panels import Panel

log = get_logger(__name__)
_WINDOW = 500


class TablePanel(Panel):
    def __init__(self, form):
        super().__init__(form, "报表状态", "result_table")
        self.capture = self.data.get("capture",{})
        self.copies = {}
        self.current_key = None
        self.pages = []
        self.last_page = {}
        self.positions = {}
        self.copy_labels = {}
        self.memory = None
        self.extra = dict(self.data.get("session_sheets", ()))
        self.table = Grid(self,"报表数据")
        self.last_saved_path = None
        self.labels({"报表标题": "result_table", "复制报表": "copy_all", "导出报表": "export",
                     "保存本次结果按钮":"save_result","关闭报表": "close"})
        self.enable(["保存本次结果按钮"],bool(self.capture))
        self.history = self.data.get("history", ())
        self.blocks = self.data.get("blocks", ())
        self.indices = sorted({r["index"] for r in self.blocks} | {s.block for s in self.history})
        self.dropdown("结果分块", [self.t("all_blocks"), *(f'{self.t("model")} {i}' for i in self.indices)])
        self.sheet = None
        self.choose_block(self.data.get("view"))

    def _set_hints(self):
        self.help_controls({"结果分块": "tip_scope", "报表数据": "table_hint", "结果内容": "history_hint",
                            "工作表选择":"result_table_page", "行范围": "table_scope",
                            "复制报表": "table_scope", "导出报表": "table_scope", **self.table.hints})

    def translate_results(self, lang, family):
        """Translate navigation in place. Keep the grid, user edits and selections intact."""
        self.lang, self.family = lang, family
        self.form.root.title("mathParam    ·    " + self.t("result_table"))
        self.labels(self._captions.copy())
        for name, items in (
            ("结果分块", [self.t("all_blocks"), *(f'{self.t("model")} {i}' for i in self.indices)]),
            ("结果内容", [self.view_label(k) for k in self.keys]),
            ("工作表选择", self._page_labels()),
        ):
            self.dropdown(name,items,max(0,self.ui[name].current()))
        self._set_hints()
        log.debug("result navigation translated lang=%s",lang)

    def bind_actions(self):
        self._set_hints()
        # Read the original row ID after sorting and filtering. The binding tag
        # precedes TkSheet's own double-click editor only on the overview.
        widget = self.table.widget.MT
        self._tag = "mp_variables_" + str(id(self))
        widget.bindtags((self._tag, *widget.bindtags()))
        for seq in ("<Double-Button-1>", "<Return>", "<Alt-Left>"):
            widget.bind_class(self._tag, seq, self._inspect)
        self.bind({"结果分块": self.choose_block, "结果内容": self.choose_sheet,
                   "工作表选择": self.choose_page, "行范围": self.display,
                   "复制报表": self.copy, "导出报表": self.export, "保存本次结果按钮":self.save_result,"关闭报表": self.form.关闭窗口})

    def show_error(self, issue):
        self.status.configure(text=issue["code"] + "    " + self.t(issue["code"]))

    def _inspect(self, event):
        if not self.memory or not self.current_key:
            return
        key = self.current_key[1]
        if event.keysym == "Left":
            if key not in self.memory.detail_keys:
                return
            target = "memory"
        else:
            if key != "memory":
                return
            selected = self.table.get_selected_indices()
            if not selected or not 0 <= selected[0] < len(self.memory.detail_keys):
                return
            target = self.memory.detail_keys[selected[0]]
        self.ui["结果内容"].set_selected_indices([self.keys.index(target)], silent=True)
        self.call(self.choose_sheet)
        if target == "memory":
            self.table.select_index(self.memory.detail_keys.index(key))
        self.table.widget.focus_set()
        log.info("memory view drilldown details=%s", target != "memory")
        return "break"

    def view_label(self, key):
        if key == "table_data":
            return self.t("result_table_data")
        if prediction_views.is_view(key):
            return prediction_views.text(self.lang, key)
        if key in self.extra or (self.memory and key in self.memory):
            return key
        return self.t(key)

    def choose_block(self, view=None):
        pos = self.ui["结果分块"].current()
        index = self.indices[pos-1] if pos > 0 else None
        self.selected = [b for b in self.blocks if index is None or b["index"] == index]
        self.saved = [h for h in self.history if index is None or h.block == index]
        self.keys = prediction_views.extend_views(
            tables.views(self.selected, self.saved), self.selected)
        self.memory = memory_view.sheets(self.selected, self.lang) if self.selected else None
        self.keys = [*self.keys, *self.extra]
        if self.memory and self.memory.entries:
            self.keys = ["memory", *self.keys, *self.memory.detail_keys]
        if self.current_key:
            view = self.current_key[1]
        if view is None and "observed_table" in self.keys:
            view = "observed_table"
        self.dropdown("结果内容", [self.view_label(k) for k in self.keys],
                      self.keys.index(view) if view in self.keys else 0)
        self.choose_sheet()

    def choose_sheet(self):
        key = self.keys[max(0,self.ui["结果内容"].current())] if self.keys else None
        self.pages = result_pages.pages(self.selected,key)
        previous = self.last_page.get(self.ui["结果分块"].current())
        position = next((i for i,p in enumerate(self.pages) if p.identity == previous),0)
        self.dropdown("工作表选择",self._page_labels(), position)
        self.enable(["工作表选择"],len(self.pages)>1)
        self.choose_page()

    def _page_labels(self):
        return [p.label(self.t,len(self.selected)>1) for p in self.pages]

    def choose_page(self):
        if not self.keys:
            self.enable(["复制报表","导出报表"],False)
            self.status.configure(text=self.t("no_result"))
            return
        self.table.sync()
        key = self.keys[max(0,self.ui["结果内容"].current())]
        index = max(0,self.ui["结果分块"].current())
        page = self.pages[max(0,self.ui["工作表选择"].current())] if self.pages else None
        if page:
            self.last_page[index] = page.identity
        # One working copy of each source table, also when narrowing the question scope.
        target = (None,key,page.identity) if page else (index,key,None)
        if self.current_key and self.table.state:
            self.positions[self.current_key] = (self.table.current(), self.table.column.current())
        if self.current_key and self.table.state and not self.table.state.dirty:
            if not (self.table.state.filters or self.table.state.sort):
                self.copies.pop(self.current_key,None)
                self.copy_labels.pop(self.current_key,None)
        if target not in self.copies:
            if page:
                raw = page.snapshot(key,self.lang)
            elif key == "memory":
                raw = self.memory[self.memory.summary_key]
            elif key in self.extra:
                raw = self.extra[key]
            elif self.memory and key in self.memory:
                raw = self.memory[key]
            elif prediction_views.is_view(key):
                raw = prediction_views.snapshot(
                    self.selected, self.saved, key, self.lang, digest=self.data.get("digest"))
            else:
                raw = tables.snapshot(
                    self.selected, self.saved, key, self.lang, digest=self.data.get("digest"))
            self.copies[target] = WorkingCopy(raw)
            suffix = page.label(self.t) if page else str(self.indices[index-1] if index else self.t("all_blocks"))
            self.copy_labels[target] = f'{self.view_label(key)} · {suffix}'
        self.current_key = target
        self.sheet = self.copies[target].snapshot()
        cell, column = self.positions.get(target, ((0,0),0))
        self.table.state = self.copies[target]
        self.table.render(*cell)
        self.table.column.set_selected_indices([max(0,min(column,len(self.sheet.headers)))], silent=True)
        self.table.show_query()
        self.refresh_range()
        self.enable(["复制报表","导出报表"],True)
        log.info("result sheet loaded view=%s page=%s rows=%d",key,target[2],len(self.sheet.rows))

    def refresh_range(self):
        n = len(self.table.state.order)
        self.dropdown("行范围", [f"{a+1} … {min(a+_WINDOW,n)} / {n}" for a in range(0,n,_WINDOW)])
        self.enable(["行范围"],n>_WINDOW)
        tip = self.t("sheet_edits")
        if self.current_key and self.current_key[1] == "memory":
            tip = "Enter  →  " + self.t("value") + "     Alt+←  " + self.t("code_back")
        elif self.memory and self.current_key and self.current_key[1] in self.memory:
            tip = "Alt+←  " + self.t("memory")
        self.status.configure(text=f'{self.t("rows")}  {n}   ·   {tip}',wraplength=430)

    def display(self):
        if self.table.state and self.table.state.order:
            position = max(0,self.ui["行范围"].current())*_WINDOW
            self.table.widget.select_cell(position,0)
            self.table.widget.see(position,0)

    def copy(self):
        if self.sheet:
            text = tables.delimited(self.table.snapshot())
            self.form.root.clipboard_clear()
            self.form.root.clipboard_append(text)
            self.status.configure(text=self.t("copied"))

    def export(self):
        if self.sheet and self.permitted("export"):
            path = filedialog.asksaveasfilename(parent=self.form.root, title=self.t("export_data"),
                defaultextension=".csv",filetypes=[("CSV","*.csv"),("TSV","*.tsv")],confirmoverwrite=True)
            if path:
                tables.export(Path(path),self.table.snapshot(),overwrite=True)
                if len(self.table.state.order)==len(self.table.state.rows):
                    self.table.state.persisted = True
                interactive_export.finish(self,path)

    def edits(self):
        self.table.sync()
        return tuple((self.copy_labels[target],state.snapshot(False))
                     for target,state in self.copies.items() if state.dirty)

    def save_result(self):
        if not self.permitted("export"):
            return
        if interactive_export.save_dialog(self,self.capture,edits=self.edits()):
            self.mark_saved()

    def mark_saved(self):
        for state in self.copies.values():
            state.persisted = True

    def close(self):
        self.table.sync()
        if any(v.dirty and not v.persisted for v in self.copies.values()):
            if not messagebox.askyesno(self.t("result_table"),self.t("grid_pending"),
                                       parent=self.form.root,default="no"):
                return False
        if hasattr(self, "_tag"):
            for seq in ("<Double-Button-1>", "<Return>", "<Alt-Left>"):
                self.table.widget.MT.unbind_class(self._tag, seq)
        self.hints.dismiss()
        return True
