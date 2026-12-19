"""Editable projections of recorded values on a designer-supplied TkSheet."""
from decimal import Decimal, InvalidOperation
from functools import partial
import re
from time import perf_counter

from . import tables
from .logging_api import get_logger
from .model import Diagnostic

log = get_logger(__name__)


def letters(i):
    label = ""
    while i >= 0:
        i, digit = divmod(i,26)
        label = chr(65+digit) + label
        i -= 1
    return label


def sort_key(value):
    text = tables.display(value).strip()
    try:
        number = Decimal(text)
        if number.is_finite():
            return 0, number
    except (InvalidOperation, ValueError):
        pass
    return 1, text.casefold()


def predicate(term):
    token = re.fullmatch(r"(<=|>=|<>|!=|=|>|<)(.*)", term)
    if not token:
        folded = term.casefold()
        return lambda value: folded in tables.display(value).casefold()
    op, rhs = token.groups()
    arg = sort_key(rhs)
    def test(value):
        x = sort_key(value)
        if op in ("!=", "<>"):
            return x != arg
        if op == "=":
            return x == arg
        if x[0] != arg[0]:
            return False
        return {"<":x<arg, ">":x>arg, "<=":x<=arg, ">=":x>=arg}[op]
    return test


class WorkingCopy:
    """Keep stable links to source records independent of display order or cell text."""
    def __init__(self, sheet):
        self.headers = list(sheet.headers)
        self.rows = [list(r) for r in sheet.rows]
        self.ids = list(range(len(self.rows)))
        self.order = list(range(len(self.rows)))
        self.dirty = self.persisted = False
        self.filters = {}
        self.sort = None

    def project(self):
        tests = [(c,predicate(q)) for c,q in self.filters.items()]
        self.order = [i for i,row in enumerate(self.rows) if all(
            any(test(v) for v in row) if c < 0 else test(row[c]) for c,test in tests)]
        if self.sort:
            col,descending = self.sort
            valid,empty = [],[]
            for i in self.order:
                (valid if tables.display(self.rows[i][col]).strip() else empty).append(i)
            valid.sort(key=lambda i:sort_key(self.rows[i][col]),reverse=descending)
            self.order = valid+empty

    def grow(self, axis, before=False):
        r,c = len(self.rows),len(self.headers)
        if (axis == 0 and r >= 1_048_575 or axis == 1 and c >= 16384 or
                (r+(axis==0))*(c+(axis==1)) > 20_000_000):
            raise Diagnostic("E053",detail="grid")
        if axis == 0:
            i = 0 if before else r
            self.rows.insert(i,[""]*c)
            self.ids.insert(i,None)
            if before:
                self.order = [0]+[j+1 for j in self.order]
            else:
                self.order.append(i)
        else:
            i = 0 if before else c
            n = c
            while letters(n) in self.headers:
                n += 1
            self.headers.insert(i,letters(n))
            for row in self.rows:
                row.insert(i,"")
            if before:
                self.filters = {k+int(k>=0):v for k,v in self.filters.items()}
                if self.sort:
                    self.sort = self.sort[0]+1,self.sort[1]
        self.persisted = False
        self.dirty = True

    def snapshot(self, visible=True):
        rows = self.order if visible else range(len(self.rows))
        return tables.Sheet(tuple(self.headers),tuple(tuple(self.rows[i]) for i in rows))


class Grid:
    """Only the data are dynamic. Widgets and their toolbar belong to PY880."""
    def __init__(self, panel, name, selected=None):
        self.panel, self.ui = panel, panel.ui
        self.widget = w = panel.ui[name]
        self.callback = selected
        self.state = None
        self._updating = False
        self.spec = []
        self._columns = []
        self._shown = ""
        self.value = self.ui["单元格内容"]
        self.field = self.ui["筛选值"]
        self.column = self.ui["筛选列"]
        self.address = self.ui["单元格位置"]
        w.set_options(paste_can_expand_x=True,paste_can_expand_y=True,
                      paste_insert_column_limit=16384,paste_insert_row_limit=1048575,
                      table_wrap="c",header_wrap="c",cell_auto_resize_enabled=True)
        w.bind("<<SheetSelect>>",self._selection,add="+")
        w.bind("<<SheetModified>>",self._changed,add="+")
        for key in ("Up","Down","Left","Right"):
            # Run before the sheet's existing navigation, retaining native Shift/Ctrl selection.
            seq = f"<KeyPress-{key}>"
            orig = w.MT.bind(seq)
            w.MT.bind(seq,partial(self._edge,key))
            if orig:
                w.MT.tk.call("bind",w.MT._w,seq,"+"+orig)
        panel.labels({"应用筛选":"grid_find","清除筛选":"grid_clear"})
        for key,caption in (("表格升序","A ↑"),("表格降序","Z ↓"),("表格加行","＋ ↕"),
                            ("表格加列","＋ ↔"),("应用单元格","✓")):
            self.ui[key].configure(text=caption,font=(panel.family,10))
        panel.bind({"应用单元格":self.commit_cell,"应用筛选":self.filter,"清除筛选":self.reset,
                    "表格升序":partial(self.sort,False),"表格降序":partial(self.sort,True),
                    "表格加行":partial(self.extend,0),"表格加列":partial(self.extend,1),
                    "筛选列":self.show_query})
        self.hints = {name:"grid_arrow","筛选列":"grid_tip","筛选值":"grid_tip",
                      "表格升序":"grid_sort_up","表格降序":"grid_sort_down","表格加行":"grid_row",
                      "表格加列":"grid_column","应用单元格":"grid_apply","单元格内容":"grid_apply"}
        self.value.entry.bind("<Return>",lambda e: self._call(self.commit_cell))
        self.value.entry.bind("<Escape>",lambda e: self._call(self._selection))
        self.field.entry.bind("<Return>",lambda e: self._call(self.filter))
        self.field.entry.bind("<Escape>",lambda e: self._call(self.reset))
        log.info("sheet bound control=%s",name)

    def _call(self,fn,*args):
        self.panel.call(fn,*args)
        return "break"

    def current(self):
        selected = self.widget.get_currently_selected()
        return (selected.row,selected.column) if selected else (0,0)

    def _selection(self, event=None):
        if self._updating or not self.state:
            return
        i,j = self.current()
        ok = bool(self.widget.get_currently_selected()) and i<len(self.widget.MT.data) and j<len(self.widget.MT.data[i])
        self.address.configure(text=f"{letters(j)}{i+1}" if ok else "—")
        raw = self.widget.get_cell_data(i,j) if ok else ""
        self._shown = tables.display(raw)
        self.value.set(self._shown)
        if self.callback:
            self.panel.call(self.callback)

    def _changed(self,event=None):
        if self._updating or not self.state:
            return
        self.state.persisted = False
        self.state.dirty = True
        self._selection()
        log.debug("worksheet modified")

    def commit_cell(self):
        if not self.state or not self.widget.get_currently_selected():
            return
        i,j = self.current()
        if self.value.get() != self._shown:
            self.widget.MT.set_cell_data_undo(i,j,value=self.value.get())
            self._changed()
        self.widget.focus_set()

    def sync(self):
        state = self.state
        if not state:
            return
        if self.value.get()!=self._shown:
            self.commit_cell()
        self.widget.close_text_editor()
        data = self.widget.MT.data
        while len(data)>len(state.order):
            state.grow(0)
        width = max(map(len,data), default=0)
        while width>len(state.headers):
            state.grow(1)
        for row,idx in zip(data,state.order):
            original = state.rows[idx]
            for col,v in enumerate(row):
                if tables.display(original[col])!=tables.display(v):
                    original[col]=v
                    state.dirty=True
                    state.persisted=False

    def _edge(self,key,event):
        s=self.state
        if not s or event.state & 5 or self.widget.MT.text_editor.open:
            return
        i,j = self.current()
        w=self.widget
        if not w.get_currently_selected() or w.get_currently_selected().type_!="cells":
            return
        if ((key=="Right" and j==w.get_total_columns()-1) or (key=="Left" and j==0)
                or (key=="Down" and i==w.get_total_rows()-1) or (key=="Up" and i==0)):
            return self._call(self.extend,int(key in ("Right","Left")),key in ("Left","Up"))

    def extend(self,axis,before=False):
        if not self.state:
            return
        self.sync()
        i,j=self.current()
        s=self.state
        s.grow(axis,before)
        if axis==0:
            i = 0 if before else len(s.order)-1
        else:
            j = 0 if before else len(s.headers)-1
        log.info("sheet expand axis=%d before=%s rows=%d columns=%d",axis,before,len(s.rows),len(s.headers))
        self.render(i,j)
        if hasattr(self.panel,"refresh_range"):
            self.panel.refresh_range()
        self.widget.focus_set()

    def show_query(self):
        if self.state:
            self.field.set(self.state.filters.get(self.column.current()-1,""))

    def filter(self):
        if not self.state:
            return
        self.sync()
        c = self.column.current()-1
        query = self.field.get().strip()
        if query:
            self.state.filters[c]=query
        else:
            self.state.filters.pop(c,None)
        self.project()

    def reset(self):
        if self.state:
            self.sync()
            self.state.sort=None
            self.state.filters.clear()
            self.field.set("")
            self.project()

    def sort(self,descending):
        if not self.state:
            return
        self.sync()
        i,j=self.current()
        c=self.column.current()-1
        self.state.sort=(c if c>=0 else j,descending)
        self.project()

    def project(self):
        self.state.project()
        log.info("worksheet projection filters=%d sort=%s rows=%d",len(self.state.filters),
                 self.state.sort,len(self.state.order))
        self.render()
        if hasattr(self.panel,"refresh_range"):
            self.panel.refresh_range()

    def load(self,state):
        self.state=state
        self.render()

    def render(self,row=0,col=0):
        started=perf_counter()
        s,w=self.state,self.widget
        self._updating=True
        try:
            w.close_text_editor(set_data=False)
            w.deselect(redraw=False)
            w.reset_undos()
            rows = [[tables.display(x) for x in s.rows[i]] for i in s.order]
            w.headers(list(s.headers),redraw=False)
            w.set_sheet_data(rows,redraw=False)
            sizes = [max(100,len(label)*16+25) for label in s.headers]
            small = len(rows)*len(s.headers)<=30000
            if not small:
                # Avoid a Tk call per value on large results. Use a conservative
                # width for numbers and wide characters and count embedded lines.
                heights = []
                for values in rows:
                    lines = 1
                    for j,value in enumerate(values):
                        if "\n" in value:
                            lines = max(lines,1+value.count("\n"))
                        sizes[j] = max(sizes[j], len(value)*(11 if value.isascii() else 20)+25)
                    heights.append(max(30,lines*24+10))
                w.set_row_heights(heights)
            w.set_column_widths(sizes)
            if rows and small:
                w.set_all_column_widths(only_set_if_too_small=True,redraw=False)
                if any("\n" in value for line in rows for value in line):
                    w.set_all_row_heights(only_set_if_too_small=True,redraw=False)
            self.panel.dropdown("筛选列",[self.panel.t("grid_all"),*s.headers],
                                max(0,min(self.column.current(),len(s.headers))) if self._columns==s.headers else 0)
            self._columns=s.headers.copy()
            self.show_query()
            w.set_xview(0)
            w.set_yview(0)
            if rows:
                row,col=min(row,len(rows)-1),min(col,len(s.headers)-1)
                w.select_cell(row,col,redraw=False)
                w.see(row,col,redraw=False)
            w.redraw()
        finally:
            self._updating=False
        self._selection()
        log.debug("rendered worksheet rows=%d cols=%d elapsed=%.4f",len(rows),len(s.headers),perf_counter()-started)

    def snapshot(self,visible=True):
        self.sync()
        return self.state.snapshot(visible)

    def clear(self):
        self.load(WorkingCopy(tables.Sheet(tuple(t for _,t in self.spec) or ("A",),())))

    def set_details_columns(self,headers):
        self.spec=[(h["key"],h["title"])for h in headers]

    def set_items(self,items):
        self.load(WorkingCopy(tables.Sheet(tuple(title for _,title in self.spec),
                           tuple(tuple(item[k] for k,_ in self.spec) for item in items))))

    def get_items(self):
        return list(self.snapshot().rows)

    def get_selected_indices(self):
        s=self.state
        i=self.current()[0]
        if s and self.widget.get_currently_selected() and i<len(s.order):
            idx=s.ids[s.order[i]]
            if idx is not None:
                return [idx]
        return []

    def select_index(self,index):
        s=self.state
        if s and index in s.ids:
            location=s.ids.index(index)
            if location in s.order:
                i=s.order.index(location)
                self.widget.select_cell(i,0)
                self.widget.see(i,0)

    def ensure_visible(self,index):
        if self.get_selected_indices()==[index]:
            self.widget.see(self.current()[0],0)
