"""F8 controller for the designer workbook. Keep Tk and model execution on separate threads."""
from concurrent.futures import ThreadPoolExecutor
from copy import copy
import re
from threading import Event
from tkinter import messagebox

from .editing import current_block
from .logging_api import get_logger
from .model import Diagnostic, RunStopped
from .panels import Panel
from .prediction_editor import safe_book_blocks
from .question_book import QuestionBook
from .workbook_formulas import shift
from .workbook_text import guide, message
from .worksheet import Grid, letters

log = get_logger(__name__)
_VIEWS = ("观测值表","预测值表","误差表")


def open_workbook(work, *, line=None):
    if work.busy or work.mode!="script":
        return
    from F_题目工作簿.题目工作簿 import 题目工作簿
    text = work.editor.text
    source = work.editor.read()
    index = current_block(source,line if line is not None else int(text.index("insert").split(".")[0]))
    parts = safe_book_blocks(source)
    if not 1 <= index <= len(parts):
        raise Diagnostic("E060")
    offset = sum(len(piece) for _,piece in parts[:index-1])
    chunk = parts[index-1][1]
    doc = work.files.doc
    payload = work._payload()
    current = work.journal.selected() or work.result or {}
    record = next((r for r in current.get("blocks",()) if r.get("index")==index),None)
    for child in work.children:
        panel = getattr(child,"panel",None)
        if (isinstance(panel,WorkbookPanel) and panel.doc is doc and panel.snapshot==source
                and panel.offset==offset and panel.record is record):
            child.root.deiconify()
            child.root.lift()
            return
    from .toolbox_profile import disabled_toolboxes
    book = QuestionBook(chunk,payload.get("base_dir"),payload.get("missing","error"),record,
                        disabled=disabled_toolboxes())
    work._open_child(题目工作簿,dict(language=work.language,work=work,book=book,doc=doc,
                                offset=offset,snapshot=source,record=record))
    log.info("opened table workbook block=%d sheets=%d",index,len(book.pages))


class BookGrid(Grid):
    """One common toolbar, one grid per tab and one logical row map per table."""
    def __init__(self,panel):
        self.mode = 0
        self.position = {}
        super().__init__(panel,_VIEWS[0])
        for name in _VIEWS[1:]:
            w = self.ui[name]
            w.bind("<<SheetSelect>>",self._selection,add="+")
        self.ui["筛选值"].entry.bind("<Return>",lambda e:self._call(panel.find))

    def _selection(self,event=None):
        super()._selection(event)
        if not self._updating and self.state and self.widget.get_currently_selected():
            i,j = self.current()
            if i>=len(self.state.order):
                return
            src = self.state.order[i]
            self.address.configure(text=f"{letters(j)}{src+1}")
            if not self.mode and (src,j) in self.state.raw:
                self._shown = self.state.raw[src,j]
                self.value.set(self._shown)

    def _changed(self,event=None):
        if self._updating or not self.state or self.mode:
            return
        super()._changed(event)
        self.panel.invalidate()

    def sync(self):
        if self.mode or self.panel.busy or not self.state:
            return
        s = self.state
        self.commit_cell()
        self.widget.close_text_editor()
        data = self.widget.MT.data
        positions = {r:i for i,r in enumerate(s.order)} if s.raw else {}
        for idx in list(s.raw):
            r,c = idx
            if r in positions:
                i = positions[r]
                if i<len(data) and c<len(data[i]) and str(data[i][c])!=str(s.rows[r][c]):
                    del s.raw[idx]
        super().sync()

    def commit_cell(self):
        if not self.state or self.panel.busy or self.mode:
            return
        i,j = self.current()
        if i<3 or (i==3 and j in self.state.mapping):
            return
        super().commit_cell()

    def extend(self,axis,before=False):
        if before or self.mode or self.panel.busy:
            return
        super().extend(axis)
        self.panel.invalidate()

    def render(self,row=0,col=0):
        page = self.state
        if not page:
            return
        self.widget = self.ui[_VIEWS[self.mode]]
        if self.mode:
            self.state = copy(page)
            self.state.rows = page.matrix(self.mode)
        try:
            super().render(row,col)
            w = self.widget
            w.dehighlight_all(redraw=False)
            w.readonly_rows([0,1,2])
            w.readonly_rows(3,readonly=bool(self.mode))
            if not self.mode:
                for j in range(len(page.headers)):
                    w.readonly_cells(3,j,readonly=j in page.mapping)
            w.highlight_rows([0,3],bg="#DCE9F8",fg="#173658")
            w.highlight_rows([1,2],bg="#EBF4F1",fg="#164338")
            for j in range(len(page.headers)):
                if j not in page.mapping:
                    w.highlight_columns(j,bg="#FFF2CD",fg="#4D3513")
            w.row_index([str(i+1) for i in page.order],redraw=False)
            w.redraw()
        finally:
            self.state = page
        self._selection()

    def project(self):
        if not self.mode:
            return super().project()
        view = copy(self.state)
        view.rows = self.state.matrix(self.mode)
        view.project()
        self.state.order = view.order
        self.render()


class WorkbookPanel(Panel):
    def t(self,key):
        return message(self.lang,key)

    def __init__(self,form):
        super().__init__(form,"工作簿状态","title")
        d = self.data
        self.work = d.get("work")
        self.doc,self.record = d.get("doc"),d.get("record")
        self.offset,self.snapshot = d.get("offset",0), d.get("snapshot","")
        self.book = d.get("book") or QuestionBook("fit y = a*x\ntable (x,y) [\n1 2\n2 4\n]")
        if self.book.model and self.book.model.title:
            form.root.title(form.root.title()+"    ·    "+self.book.model.title)
        self.busy = self.dirty = False
        self._trusted = ""
        self.tabs = self.ui["数据视图"]
        self.labels({"工作表标题":"sheet","计算按钮":"compute","写回按钮":"apply","写回当前列按钮":"apply_current","关闭窗口":"close",
                     "参数标签":"parameters","恢复参数":"reset","使用说明":"help","插入列":"insert",
                     "填充列":"fill","复制":"copy","剪切":"cut","粘贴":"paste","查找下个":"search_next"})
        for i,key in enumerate(("measured","predicted","errors")):
            self.tabs.tab(i,text=self.t(key))
        self.dropdown("工作表选择",[f"{p.index}   {p.title or 'table '+str(p.index)}" for p in self.book.pages])
        choices = [self.t("initial")]
        if self.book.best:
            choices.append(self.t("best_value"))
        self.dropdown("参数选择",choices,len(choices)-1)
        self.grid = BookGrid(self)
        self.grid.load(self.book.pages[0])
        self.reset_params()
        self.controls()
        self.status.configure(text=self.t("grid_arrow")+"   ·   Ctrl+F   ·   F3   ·   F8   ·   "+self.t("help"))
        if self.book.issue:
            self.show_error(self.book.issue.as_dict())
        self.help_controls({"工作表选择":"sheet","筛选列":"grid_tip","筛选值":"grid_tip",
                            "表格升序":"grid_sort_up","表格降序":"grid_sort_down"})

    def translate_workbook(self,lang,family):
        self.lang,self.family = lang,family
        suffix = self.book.model.title if self.book.model else ""
        self.form.root.title("mathParam    ·    "+message(self.lang,"title")+"    "+suffix)
        self.labels(self._captions.copy())
        for i,key in enumerate(("measured","predicted","errors")):
            self.tabs.tab(i,text=self.t(key))
        choices = [self.t("initial")]
        if self.book.best:
            choices.append(self.t("best_value"))
        self.dropdown("参数选择",choices,max(0,self.ui["参数选择"].current()))
        self.dropdown("筛选列",[self.t("grid_all"),*self.grid.state.headers],max(0,self.grid.column.current()))
        self.status.configure(font=(family,10),text=self.t("grid_arrow"))
        self.help_controls({"工作表选择":"sheet","筛选列":"grid_tip","筛选值":"grid_tip",
                            "表格升序":"grid_sort_up","表格降序":"grid_sort_down"})
        log.debug("workbook translated lang=%s",lang)

    def show_error(self,issue):
        code = issue["code"]
        self.status.configure(text=f'{code}   {self.t(code)}   {issue.get("detail","")}'[:145])

    def bind_actions(self):
        self.bind({"写回当前列按钮":self.write_current,"工作表选择":self.choose,"参数选择":self.reset_params,"恢复参数":self.reset_params,
                   "计算按钮":self.calculate,"写回按钮":self.write,"关闭窗口":self.form.关闭窗口,
                   "插入列":self.insert,"填充列":self.fill,"复制":lambda:self.grid.widget.copy(),
                   "剪切":lambda:self.grid.widget.cut(),"粘贴":lambda:self.grid.widget.paste(),
                   "查找下个":self.find,"使用说明":lambda:messagebox.showinfo(
                       message(self.lang,"title"),guide(self.lang),parent=self.form.root)})
        self.tabs.bind("<<NotebookTabChanged>>",lambda e:self.call(self.choose),add="+")
        self.form.root.bind("<Control-f>",self.focus_find)
        self.form.root.bind("<F3>",lambda e:self.grid._call(self.find))
        self.form.root.bind("<Shift-F3>",lambda e:self.grid._call(self.find,True))
        self.form.root.bind("<F1>",lambda e:self.ui["使用说明"].invoke())

    def controls(self):
        normal = not self.busy
        editable = normal and self.grid.mode==0
        self.enable(["工作表选择","参数选择","恢复参数","计算按钮","参数内容","筛选列","筛选值","表格升序",
                     "表格降序","应用筛选","清除筛选","查找下个"],normal)
        self.enable(["插入列","填充列","表格加行","表格加列","应用单元格","剪切","粘贴","单元格内容"],editable)
        self.enable(["写回按钮","写回当前列按钮"],normal and self.work is not None and not self.book.external)

    def focus_find(self,event):
        entry = self.ui["筛选值"].entry
        entry.focus_set()
        entry.selection_range(0,"end")
        return "break"

    def find(self,backwards=False):
        if self.busy:
            return
        g = self.grid
        g.sync()
        term = g.field.get().strip().casefold()
        if not term:
            return self.focus_find(None)
        data = g.widget.MT.data
        i,j = g.current()
        width = len(g.state.headers)
        col = g.column.current()-1
        count = len(data)*width
        for k in range(1,count+1):
            r,c = divmod((i*width+j+(-k if backwards else k)) % count,width)
            if (col<0 or c==col) and term in str(data[r][c]).casefold():
                g.widget.select_cell(r,c)
                g.widget.see(r,c)
                g._selection()
                return
        self.status.configure(text=self.t("search_none"))

    def choose(self):
        g = self.grid
        index = max(0,self.ui["工作表选择"].current())
        page = self.book.pages[index]
        mode = self.tabs.index("current")
        if g.state is page and mode==g.mode:
            return
        if self.busy:
            self.tabs.select(g.mode)
            return
        g.sync()
        g.position[g.state.index] = g.current()
        g.mode,g.state = mode,page
        self.controls()
        self.dropdown("筛选列",[self.t("grid_all"),*page.headers])
        g.render(*g.position.get(page.index,(0,0)))
        self.status.configure(text=f"{page.title or page.index}   ·   {self.t('rows')} {len(page.rows)-4}")
        log.debug("workbook page=%d mode=%d",page.index,mode)

    def reset_params(self):
        vector = self.book.best if self.ui["参数选择"].current()==1 else self.book.initial
        self.ui["参数内容"].set("  ".join(f"{k}={v}" for k,v in zip(self.book.names,vector)))

    def parameters(self):
        raw = self.ui["参数内容"].get().strip()
        pieces = re.split(r"\s+", re.sub(r"\s*=\s*","=",raw)) if raw else []
        values = dict(v.rsplit("=",1) for v in pieces)
        if len(pieces)!=len(self.book.names) or set(values)!=set(self.book.names):
            raise ValueError("parameters")
        return tuple(float(values[k]) for k in self.book.names)

    def invalidate(self):
        self.dirty = True
        for p in self.book.pages:
            p.fields.clear()
            p.ready = False
        self.status.configure(text=message(self.lang,"needs"))

    def insert(self):
        g = self.grid
        g.sync()
        i,j = g.current()
        g.state.insert_column(j+1)
        self.invalidate()
        g.render(max(i,4),j+1)

    def fill(self):
        g = self.grid
        g.sync()
        row,col = g.current()
        if row<4:
            return
        p = g.state
        start = p.order[row]
        v = p.raw.get((start,col),p.rows[start][col])
        targets = [r for r in p.order[row+1:] if r>=4]
        if any(p.rows[i][col] for i in targets) and not messagebox.askyesno(
                message(self.lang,"fill"),message(self.lang,"fill")+"  "+letters(col)+f" × {len(targets)} ?",parent=self.form.root,default="no"):
            return
        for i in targets:
            p.rows[i][col] = shift(v,i-start)
            p.raw.pop((i,col),None)
        self.invalidate()
        g.render(row,col)

    def calculate(self):
        if self.busy or not self.permitted("solve"):
            return
        self.grid.sync()
        try:
            point = self.parameters()
        except ValueError:
            self.status.configure(text=message(self.lang,"invalid"))
            return
        if self.work:
            from .toolbox_profile import disabled_toolboxes
            if self.book.disabled!=disabled_toolboxes():
                self.status.configure(text=message(self.lang,"conflict"))
                return
        if self.book.trust and self._trusted!=self.book.trust:
            summary = "\n".join(f"{s.filename}   {s.name}   {s.digest[:16]}" for s in self.book.model.prediction.sources)
            if not messagebox.askyesno("mathParam · Python", self.t("pred_trust")+"\n\n"+summary+
                                       "\nSHA-256 "+self.book.trust,parent=self.form.root,default="no"):
                return
            self._trusted = self.book.trust
        self.busy = True
        self.controls()
        self.cancel = Event()
        self.status.configure(text=self.t("running"))
        w = self.ui[_VIEWS[0]]
        w.readonly_rows(list(range(4,w.get_total_rows())))
        self.pool = ThreadPoolExecutor(max_workers=1,thread_name_prefix="question-sheet")
        self._calculated_at = tuple(point)
        self.job = self.pool.submit(self.book.calculate,point,trusted=self._trusted,cancel=self.cancel)
        self.form.root.after(40,self.poll)

    def poll(self):
        if not self.job.done():
            self.form.root.after(60,self.poll)
            return
        self.pool.shutdown(wait=False)
        self.busy = False
        w = self.ui[_VIEWS[0]]
        w.readonly_rows(list(range(4,w.get_total_rows())),readonly=False)
        self.controls()
        try:
            result = self.job.result()
            self.book.accept(result)
            from .session_panels import publish
            publish(self,"workbook",result,self._calculated_at)
            self.grid.render(*self.grid.current())
            if self.book.issue and self.book.issue.code != "E025":
                self.show_error(self.book.issue.as_dict())
            else:
                self.status.configure(text=self.t("completed")+(
                    f"    ·    {self.book.model.loss} = {result[-1]:.12g}    ·    1 FE"
                    if result[-1] is not None else ""))
        except Diagnostic as exc:
            self.show_error(exc.as_dict())
        except (ValueError,RunStopped) as exc:
            self.status.configure(text=message(self.lang,"invalid")+"   "+str(exc)[:110])
        except Exception:
            log.exception("workbook calculation failed")
            self.status.configure(text=self.t("E057"))

    def write_current(self):
        self.write(current=True)

    def write(self,*,current=False):
        if self.busy or not self.work:
            return
        self.grid.sync()
        w = self.work
        if w.busy or w.files.doc is not self.doc or w.editor.read()!=self.snapshot:
            self.status.configure(text=message(self.lang,"conflict"))
            return
        try:
            text,fresh,expected = self.book.write_plan(current=current)
        except Diagnostic as issue:
            if issue.detail=="calculate_first":
                self.status.configure(text=message(self.lang,"needs"))
                return
            raise
        except ValueError as exc:
            self.status.configure(text=message(self.lang,"invalid")+"   "+str(exc)[:110])
            return
        if fresh is not None:
            old = w.editor.text.index("insert")
            w.editor.change(self.offset,self.offset+len(self.book.source),text,focus=False)
            w.editor.text.mark_set("insert",old)
            self.snapshot = w.editor.read()
            self.book.rebase(fresh,expected)
            self.record = None
            self.dropdown("参数选择",[self.t("initial")])
            self.grid.render(*self.grid.current())
            log.info("workbook applied current=%s tables=%d",current,len(fresh.pages))
        self.dirty = False
        self.status.configure(text=message(self.lang,"done")+"   ·   "+message(self.lang,"apply_current" if current else "apply"))

    def close(self):
        if self.busy:
            self.cancel.set()
            return False
        self.grid.sync()
        if self.dirty and not messagebox.askyesno(
                message(self.lang,"title"),message(self.lang,"unsaved"),parent=self.form.root,default="no"):
            return False
        # An already-closed form may still be referenced by a delayed Tk callback.
        self.grid.state = None
        self.doc = self.record = None
        self._trusted = self.snapshot = ""
        self.job = self.pool = None
        self.book.cache = None
        self.book.pages.clear()
        log.info("workbook closed, temporary formulas and views released")
        return True
