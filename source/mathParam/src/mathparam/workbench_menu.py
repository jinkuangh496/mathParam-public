"""Bind the designer's command IDs to the same actions as the toolbar and shortcuts."""
from functools import partial
from pathlib import Path
import json
from tkinter import filedialog

from . import documents, launch_book, tables
from .logging_api import get_logger
from .model import Diagnostic
from .postprocess import solution_rows
from .i18n import LANGUAGES
from .examples import SAMPLES, TEACHING_INDICES

log = get_logger(__name__)
# IDs are assigned by PY880. Text and translations never identify a command.
_COMMANDS = {
    "主菜单": [
        "w08z",
        {
            "definition": "w0m5",
            "code_back": "w0m6",
            "code_fold": "w0m7",
            "execute_statement": "w0m9",
            "memory": "w0ma",
            "save_all": "w0mb",
            "manual": "w0mc",
            "settings": "w0me",
            "hint_settings": "w0mz",
            "language": "w0mf",
            **{"locale_" + code: item_id for code, item_id in zip(LANGUAGES, (
                "w0mg","w0mh","w0mi","w0mj","w0mk","w0ml","w0mm","w0mn","w0mo","w0mp"), strict=True)},
            **{"sample_" + str(i): item_id for i, item_id in enumerate((
                "w0mq","w0mr","w0ms","w0mt","w0mu","w0mv","w0mw","w0mx","w0my"))},
            "file": "w096",
            "new": "w097",
            "open": "w098",
            "open_script_folder": "w0qc",
            "save": "w099",
            "save_as": "w09a",
            "search_find": "w0d1",
            "search_replace": "w0d2",
            "search_next": "w0d3",
            "search_previous": "w0d4",
            "save_result": "w0d6",
            "open_suite": "w09c",
            "set_startup": "w09d",
            "startup": "w09e",
            "work_area": "w09g",
            "exit_app": "w09h",
            "edit_menu": "w09i",
            "undo": "w09j",
            "redo": "w09k",
            "cut": "w09m",
            "copy": "w09n",
            "paste": "w09o",
            "select_all": "w09p",
            "formula_preview": "w09r",
            "formula_as": "w09s",
            "to_latex": "w09t",
            "to_word": "w09u",
            "to_mathtype": "w09v",
            "to_matlab": "w09w",
            "to_mathematica": "w09x",
            "to_maple": "w09y",
            "to_python": "w09z",
            "model": "w0a0",
            "wizard": "w0a1",
            "fs_menu": "w0hf",
            "find_block": "w0a2",
            "go_previous": "w0a3",
            "go_next": "w0a4",
            "complete_keyword": "w0a6",
            "complete_function": "w0a7",
            "pred_complete": "w0hg",
            "mp_generate": "w0io",
            "pred_fold": "w0hh",
            "pred_file": "w0hi",
            "switch_examples": "w0a8",
            "data": "w0a9",
            "load_data": "w0aa",
            "paste_data": "w0ab",
            "question_workbook": "w0lz",
            "sheets": "w0ac",
            "link_table": "w0ad",
            "data_help": "w0ae",
            "solve_menu": "w0af",
            "check": "w0ag",
            "run": "w0ah",
            "stop": "w0ai",
            "reset_budget": "w0aj",
            "pred_once": "w0hj",
            "mp_debug": "w0ip",
            "pred_step": "w0hk",
            "experiments": "w0al",
            "python": "w0am",
            "restart_model": "w0an",
            "outputs_menu": "w0ao",
            "details": "w0ap",
            "analysis": "w0aq",
            "result_table": "w0ar",
            "history": "w0as",
            "copy_report": "w0au",
            "export": "w0av",
            "copy_roots": "w0aw",
            "copy_unique": "w0ax",
            "plot": "w0ay",
            "mode_menu": "w0az",
            "plot_mode_point_point": "w0b0",
            "plot_mode_point_line": "w0b1",
            "plot_mode_line_line": "w0b2",
            "plot_mode_xy": "w0b3",
            "plot_mode_residual": "w0b4",
            "x_axis": "w0b5",
            "x_auto": "w0b6",
            "x_linear": "w0b7",
            "x_ln": "w0b8",
            "x_log10": "w0b9",
            "y_axis": "w0ba",
            "y_auto": "w0bb",
            "y_linear": "w0bc",
            "y_ln": "w0bd",
            "y_log10": "w0be",
            "home": "w0bg",
            "back_view": "w0bh",
            "forward_view": "w0bi",
            "pan_view": "w0bk",
            "zoom_box": "w0bl",
            "select_box": "w0bm",
            "grid_lines": "w0bn",
            "drag_legend": "w0bp",
            "reset_legend": "w0bq",
            "x_source": "w0bs",
            "y_source": "w0bt",
            "clear_points": "w0bv",
            "copy_subset": "w0bw",
            "copy_points": "w0bx",
            "save_figure": "w0by",
            "copy_figure": "w0bz",
            "help": "w0c0",
            "help_topic": "w0c1",
            "pred_brief": "w0hl",
            "pred_full": "w0hm",
            "guide": "w0c2",
            "examples_book": "w0c3",
            "contest_book": "w0ja",
            "api_help": "w0c4",
            "license_register": "w0eg",
            "license_refresh": "w0eh",
            "update_menu": "w0ei"
        }
    ],
    "编辑菜单": [
        "w7d081a99b896",
        {
            "memory": "w35e55177f142",
            "definition": "w9027ebc3d373",
            "code_back": "w8b86fed1e949",
            "reveal_file": "w908b0962d128",
            "mp_debug": "w91c6e827322f",
            "code_fold": "wba13f3838a41",
            "edit_menu": "wf7532310c635",
            "formula_as": "we3e83cae2065",
            "cut": "w95f3b92c3b23",
            "copy": "w6bbd37b77bfa",
            "paste": "wcb2816a75943",
            "select_all": "wbab597b59fb8",
            "undo": "w0fb79f901e8e",
            "redo": "w9f2a87389cc8",
            "comment": "w86b9b7d02f02",
            "comment_on": "wf6920c487831",
            "comment_off": "w985fda67716a",
            "question_workbook": "w8eecccb79abb",
            "execute_statement": "w411e3bf85857",
            "sa_menu": "w009cd49e46ac",
            "sa_window": "wd11c81221a27",
            "sa_scipysobol": "w55cee5fb0bbb",
            "sa_salibmorris": "w09d0a0408bfa",
            "sa_css": "wf4d1a63f17fb",
            "sa_partial": "wd986bb0f00a8",
            "sa_morris": "w0e5adf22c9db",
            "sa_sobol": "wc768c7f9f863",
            "insert_params": "we56e8d4e510d",
            "format_code": "w3804094fb203",
            "help_topic": "w2f952acc6977",
            "formula_preview": "w0ebf36ee73f9",
            "to_latex": "wdb5948a04d12",
            "to_word": "w92e5e7555ef2",
            "to_mathtype": "w444d32941673",
            "to_matlab": "w15c9c4eee694",
            "to_mathematica": "w96eb93f03b48",
            "to_maple": "w73b6445bd408",
            "to_python": "w6483b161fb11"
        }
    ],
    "输出菜单": [
        "w9d4a17c526e2",
        {
            "memory": "w4a78a8b136e3",
            "result_roots": "wd1b053ee6bed",
            "save_result": "we7714804335f",
            "save_all": "w4eee36f26c57",
            "copy": "w9c24fad5c5f1",
            "select_all": "webd5091c329d",
            "copy_report": "w9563629711c2",
            "export": "w0efe7be5efe7",
            "result_table": "w9ea14324a89a",
            "view_roots": "w5319f5713fe4",
            "copy_unique": "wf596ceda76d0",
            "copy_roots": "w109b1a2f0870",
            "history": "w2de3e8b1b3ec"
        }
    ],
    "绘图菜单": [
        "wc6315f868ce0",
        {
            "graph_columns": "w99e7ad22fe77",
            "graph_tools": "w2446b5d4aaac",
            "graph_legend": "wf4bbff2210ed",
            "plot_tip": "wcc0f65b416f7",
            "mode_heading": "w90df200e3056",
            "plot_mode_point_point": "w0c71e8acd70a",
            "plot_mode_point_line": "wbb92285e9b9f",
            "plot_mode_line_line": "w92058602a1e9",
            "plot_mode_xy": "w47ff29e92dbc",
            "plot_mode_residual": "w5cfc0a2709c1",
            "x_axis": "w326eb9b87b46",
            "x_auto": "wd99a010481e8",
            "x_linear": "w5f42d80611ab",
            "x_ln": "w3f33ce64dc25",
            "x_log10": "w106ef62b9082",
            "y_axis": "w795b63eb28a4",
            "y_auto": "wd147c751d7b4",
            "y_linear": "w8bee4f198573",
            "y_ln": "wae844643c879",
            "y_log10": "wa6f57e10316a",
            "x_source": "w59ab4a80ad1e",
            "y_source": "w7ca5cf122e71",
            "home": "w385a663ab76a",
            "back_view": "wb9bd5e4c301f",
            "forward_view": "w60fe2eb0cc53",
            "pan_view": "wd5ddb64343a4",
            "zoom_box": "w1f56e11eb432",
            "select_box": "w881225f57d38",
            "grid_lines": "w52cde7deee28",
            "drag_legend": "wd35db32e541d",
            "reset_legend": "wcff92108ddb4",
            "clear_points": "w72d13b7b36dc",
            "copy_subset": "w6ee823f2e164",
            "copy_points": "w2f252dd1d667",
            "save_figure": "w6369439a9bf8",
            "copy_figure": "wd63daa534633",
            "result_table": "w137f1c429676"
        }
    ]
}
_BUTTONS = {
    "new": "新建按钮",
    "open": "打开按钮",
    "save": "保存按钮",
    "save_as": "另存按钮",
    "save_result": "保存本次结果按钮",
    "save_all": "保存所有结果按钮",
    "wizard": "向导按钮",
    "analysis": "分析按钮",
    "undo": "撤销按钮",
    "redo": "重做按钮",
    "load_data": "导入按钮",
    "paste_data": "粘贴按钮",
    "experiments": "实验按钮",
    "work_area": "工作区按钮",
    "result_table": "结果表按钮",
    "copy_report": "复制按钮",
    "export": "导出按钮",
    "check": "检查按钮",
    "run": "运行按钮",
    "stop": "停止按钮",
    "details": "详情按钮",
    "help": "帮助按钮",
    "python": "Python按钮",
    "reset_budget": "自动按钮"
}
_MAIN = "主菜单"
_PLOT_TARGETS = {"pan_view":"pan", "zoom_box":"zoom", "select_box":"select"}
_PLOT_DIRECT = {"back_view":"back", "forward_view":"forward", "home":"home", "grid_lines":"grid",
                "drag_legend":"legend", "reset_legend":"reset_legend", "clear_points":"clear_selection",
                "copy_subset":"copy_selected", "copy_points":"copy_all", "copy_figure":"copy_image"}
_FORMATS = {"latex":"LaTeX", "word":"Word", "mathtype":"MathType", "matlab":"MATLAB",
            "mathematica":"Mathematica", "maple":"Maple", "python":"Python"}


def _walk(items):
    for item in items:
        if not item.get("separator"):
            yield item
        yield from _walk(item.get("children",()))


class Commands:
    def __init__(self, work):
        self.work = w = work
        from .statement_workspace import Workspace
        from .editor_navigation import Navigation
        self.navigation = Navigation(w)
        self.statements = Workspace(w)
        w.editor.text.bind("<F9>", self.execute_key, add="+")
        self.main = w.form.objects[_COMMANDS[_MAIN][0]]
        self.menus = {group:w.form.objects[spec[0]] for group,spec in _COMMANDS.items() if group != _MAIN}
        self.nodes = {id_:key for _,mapping in _COMMANDS.values() for key,id_ in mapping.items()}
        self._main_items = self.main.get_items()
        self._checked = {}
        for group, (_, mapping) in _COMMANDS.items():
            menu = self.main if group==_MAIN else self.menus[group]
            bind = menu.bind_item if group==_MAIN else menu.bind
            for key, id_ in mapping.items():
                bind(id_, partial(self.run,key,group))
            if group!=_MAIN:
                menu.before_show = partial(self.prepare,group)
        self.column_ids = {"x": [], "y":[]}
        for role,key in (("x","图横列"),("y","图纵列"),("panel","图面选择")):
            w.ui[key].configure(command=partial(w._call,self.pick,role,key))
        w.ui["报告选择"].configure(command=partial(w._call,w.journal.show))
        w.form.root.bind("<Control-Shift-S>",lambda e:self.shortcut("save_as"),add="+")
        w.form.root.bind("<Control-F1>",lambda e:self.shortcut("manual"),add="+")
        w.form.root.bind("<Control-Shift-V>",lambda e:self.shortcut("memory"),add="+")
        w.form.root.bind("<Control-F2>",lambda e:self.shortcut("contest_book"),add="+")
        log.info("workbench menu bindings main=%d context=%d",
                 len(_COMMANDS[_MAIN][1]), len(self.menus))

    def execute_key(self, event):
        self.work._call(self.statements.run)
        return "break"

    def shortcut(self,key):
        self.run(key,_MAIN,{})
        return "break"

    def title(self,key):
        t=self.work.t
        if key.startswith("locale_"):
            return LANGUAGES[key[7:]]
        if key.startswith("sample_"):
            return t(SAMPLES[TEACHING_INDICES[int(key[7:])]][0])
        if key=="sa_window":
            return t("analysis")+"…"
        if key=="execute_statement":
            return t("statement_execute")
        if key.startswith("sa_"):
            from .statement_workspace import label
            return label(self.work.language,key)
        if key in ("mode_heading","mode_menu"):
            return t("mode_menu")
        if key.startswith(("x_","y_")):
            axis,option=key.split("_",1)
            if option=="axis":
                return axis.upper()+" "+t("axis_ticks")
            if option=="source":
                return axis.upper()+"  "+t("source_axis")+"…"
            suffix={"ln":" (ln)","log10":" (log10)"}.get(option,"")
            return t("plot_scale_"+option)+suffix
        if key.startswith("to_"):
            return t("copy")+"  ·  "+_FORMATS[key[3:]]
        if key=="question_workbook":
            from .workbook_text import message
            return message(self.work.language,"open_book")
        if key=="python":
            return "Python"
        return t(key)

    def translate(self):
        for row in _walk(self._main_items):
            key=self.nodes[row["id"]]
            row["text"]=self.title(key)
        self._checked.clear()
        for group,menu in self.menus.items():
            for key,id_ in _COMMANDS[group][1].items():
                label=self.title(key)
                if key in ("home","copy_subset"):
                    label+="    "+("Home" if key=="home" else "Ctrl+C")
                shortcut = {"question_workbook":"F8", "help_topic":"F1", "execute_statement":"F9",
                            "definition":"F12", "code_back":"Alt+←", "code_fold":"Ctrl+[",
                            "memory":"Ctrl+Shift+V"}.get(key)
                if shortcut:
                    label+="    "+shortcut
                menu.set_item(id_,text=label)
        self.work.journal.translate()
        self.sync()

    def _states(self, group):
        w=self.work
        busy=w.busy
        plot=w.plot.state()
        result=w.journal.selected()
        rows=(result or {}).get("blocks",())
        has_solution=any((r.get("point") and r.get("parameter_names")) or r.get("roots") for r in rows)
        data=plot["has_data"]
        flags={"grid_lines":plot["grid"],"drag_legend":plot["legend"],"startup":w.startup.enabled}
        flags.update(("locale_"+code, w.language==code) for code in LANGUAGES)
        flags.update((key,plot["tool"]==value)for key,value in _PLOT_TARGETS.items())
        flags.update(("plot_mode_"+name,plot["mode"]==name) for name in
                     ("point_point","point_line","line_line","xy","residual"))
        for axis in ("x","y"):
            flags.update((axis+"_"+name,plot[axis+"_scale"]==name) for name in ("auto","linear","ln","log10"))
        text=w.out if group=="输出菜单" else w.editor.text
        columns = getattr(w, "columns", None)
        selected=bool(text.tag_ranges("sel") or (text is w.editor.text and columns and columns.selected))
        checks={"save_figure":plot["can_export"],"copy_figure":plot["can_export"],
                "save_result":bool(rows and result.get("action")=="run"),
                "copy_subset":plot["has_selection"],"clear_points":plot["has_selection"],
                "copy_points":data,"back_view":plot["can_back"],"forward_view":plot["can_forward"],
                "plot_mode_residual":plot.get("has_residuals",plot["has_predictions"]),"plot_mode_xy":plot["has_predictions"] or data,
                "x_source":bool(plot["x_columns"]),"y_source":bool(plot["y_columns"]),
                "result_table":bool(rows or w.files.doc.history),"view_roots":has_solution,
                "copy_roots":has_solution,"copy_unique":has_solution,"copy_report":bool(result),
                "export":bool(result),"cut":selected or group==_MAIN,"copy":selected or group==_MAIN,
                "history":bool(w.journal.entries or w.files.doc.history),"analysis":w.can_analyze(),
                "restart_model":not w.journal.index and bool(w.result and w.result.get("action")=="run"),
                "go_previous":w.navigator.last>0,"go_next":0<=w.navigator.last<len(w.navigator.items)-1,
                "find_block":bool(w.navigator.items),"open_suite":bool(w.startup.suite),
                "open_script_folder":bool(w.files.path),
                "question_workbook":w.mode=="script",
                "link_table":w.mode=="script","load_data":w.mode=="script","paste_data":w.mode=="script",
                "experiments":w.mode=="script","plot_tip":False,"mode_heading":False,
                "startup":bool(w.startup.script or w.startup.suite),"stop":busy,
                "search_replace":not w.helping, "details":not w.helping and result is not None}
        checks.update(memory=bool(rows), result_roots=has_solution,
                      execute_statement=w.mode=="script" and not w.journal.index,
                      save_all=bool(w.journal.entries) and not w._saving_all,
                      code_back=bool(self.navigation.stack), mode_heading=data and not plot.get("figure_mode"),
                      graph_columns=bool(plot["x_columns"] or plot["y_columns"]),
                      graph_tools=data, graph_legend=data)
        for k in (*_PLOT_DIRECT,"x_axis","y_axis","mode_menu",*_PLOT_TARGETS):
            checks.setdefault(k,data)
        if plot.get("figure_mode"):
            for k in (*flags,"x_axis","y_axis","mode_menu","x_source","y_source"):
                if k.startswith(("plot_mode_", "x_", "y_")) or k=="mode_menu":
                    checks[k]=False
        if group=="编辑菜单":
            enabled, methods=self.statements.available(getattr(self,"_book_line",None))
            checks["reveal_file"] = bool(getattr(self, "_on_file", False))
            checks["mp_debug"] = bool(getattr(self, "_on_prediction", False))
            checks.update(execute_statement=enabled, sa_menu=bool(methods), sa_window=bool(methods))
            for name in ("css","partial","morris","sobol","scipysobol","salibmorris"):
                checks["sa_"+name]=name in methods
        for key in _COMMANDS[group][1]:
            enabled=bool(checks.get(key,True)) and (not busy or key.startswith("locale_") or key in ("stop","solve_menu","exit_app","file","language","settings"))
            options={"enabled":enabled}
            if key in flags:
                options["checked"]=bool(flags[key])
            if group=="编辑菜单" and key in ("reveal_file", "mp_debug"):
                options["visible"]=bool(checks.get(key))
            yield key,options

    def prepare(self,group,context):
        if group=="编辑菜单":
            t=self.work.editor.text
            from .editor_navigation import prediction_path
            x,y=context.get("x_root"),context.get("y_root")
            pos = t.index("insert")
            if x is not None and y is not None and t.winfo_rootx() <= x < t.winfo_rootx()+t.winfo_width() and t.winfo_rooty() <= y < t.winfo_rooty()+t.winfo_height():
                pos = t.index(f"@{x-t.winfo_rootx()},{y-t.winfo_rooty()}")
            self._book_pos = pos
            raw = t.get(pos+" linestart", pos+" lineend")
            self._on_file = prediction_path(raw, int(pos.split(".")[1])) is not None
            self._on_prediction = self._on_file or raw.lstrip().casefold().startswith(("predict ", "预测 ", "预测入口 ", "loss python ", "error python ", "def "))

            self._book_line = (int(t.index(f"@0,{y-t.winfo_rooty()}").split(".")[0])
                               if y is not None and t.winfo_rooty()<=y<t.winfo_rooty()+t.winfo_height() else None)
        if group=="绘图菜单":
            cnv=self.work.canvas
            x,y=context.get("x_root"),context.get("y_root")
            if x is not None and y is not None:
                self.work.plot.activate_at(x-cnv.winfo_rootx(),y-cnv.winfo_rooty())
        for key,state in self._states(group):
            self.menus[group].set_item(_COMMANDS[group][1][key],**state)

    def sync(self):
        states = dict(self._states(_MAIN))
        states["_detail_view"] = self.work.details
        if states == self._checked:
            return
        # A menu update recreates native headers. Publish all changed flags at once.
        for row in _walk(self._main_items):
            key = self.nodes[row["id"]]
            row.update(states[key])
            if key == "details":
                row["text"] = self.work.t("summary" if self.work.details else "details")
        self.main.set_items(self._main_items)
        self._checked = states

    def invoke(self,key):
        """Use the actual menu control, including availability and check states."""
        row=next(r for r in _walk(self.main.get_items()) if r["id"]==_COMMANDS[_MAIN][1][key])
        self.main.invoke(row)

    def run(self,key,group,context):
        self._checked.pop(key,None)
        log.info("menu action start group=%s action=%s",group,key)
        self.work._call(self._perform,key,group)
        if key!="exit_app":
            self.sync()
        log.info("menu action end action=%s",key)

    def _perform(self,key,group):
        w=self.work
        if w.busy and key not in ("stop","exit_app") and not key.startswith("locale_"):
            return
        if key=="execute_statement" or key.startswith("sa_"):
            return self.statements.run(getattr(self,"_book_line",None) if group=="编辑菜单" else None,
                                       None if key=="execute_statement" else key[3:])
        pos = getattr(self,"_book_pos","insert") if group=="编辑菜单" else "insert"
        if key.startswith("locale_"):
            return w.switch_language(key[7:])
        if key.startswith("sample_"):
            selected = TEACHING_INDICES[int(key[7:])]
            return w.files.load_teaching(selected)
        if key == "hint_settings":
            return w.hint_settings()
        if key == "manual":
            return w.open_manual()
        if key == "open_script_folder":
            return w.files.open_folder()
        if key == "memory":
            return w.table("memory")
        if key == "help_topic":
            return w.show_help(position=pos)
        if key == "definition":
            return self.navigation.jump(pos)
        if key == "code_back":
            return self.navigation.back()
        if key == "code_fold":
            return self.navigation.toggle(int(w.editor.text.index(pos).split(".")[0]))
        if key == "reveal_file":
            return self.navigation.reveal(pos)
        if key in _BUTTONS:
            return w.actions[_BUTTONS[key]]()
        if key in ("search_find","search_replace"):
            return w.search.open(key=="search_replace")
        if key in ("search_next","search_previous"):
            return w.search.next() if key=="search_next" else w.search.previous()
        if key=="exit_app":
            return w.form.关闭窗口()
        if key=="fs_menu":
            return w.formula_search()
        if key in ("pred_brief", "pred_full"):
            return w.show_help(key)
        if key in ("pred_once", "pred_step"):
            return w._dispatch(True, probe=key.removeprefix("pred_"))
        if key == "mp_debug":
            w.editor.text.mark_set("insert",pos)
            return w._dispatch(True, probe="once", debug=True)
        if key == "mp_generate":
            from .prediction_desktop import scaffold
            return scaffold(w)
        if key in ("pred_complete", "pred_fold", "pred_file"):
            from .prediction_desktop import edit_prediction
            return edit_prediction(w, key)
        if key in ("cut","copy","paste","select_all"):
            text=w.out if group=="输出菜单" else w.editor.text
            columns = getattr(w, "columns", None)
            if text is w.editor.text and columns and columns.active:
                if key == "select_all":
                    columns.clear()
                else:
                    text.focus_set()
                    return {"cut": columns.cut, "copy": columns.copy, "paste": columns.paste}[key]()
            if key=="select_all":
                text.tag_add("sel","1.0","end-1c")
                text.focus_set()
            elif key=="copy":
                if text.tag_ranges("sel"):
                    self.clip(text.get("sel.first","sel.last"))
            elif text is w.editor.text:
                text.event_generate("<<Cut>>" if key=="cut" else "<<Paste>>")
                text.focus_set()
        elif key in ("comment_on","comment_off"):
            w.comment_lines(key=="comment_on")
        elif key=="question_workbook":
            from .workbook_panel import open_workbook
            line = getattr(self,"_book_line",None) if group=="编辑菜单" else None
            open_workbook(w,line=line)
        elif key=="insert_params":
            w.insert_parameters()
        elif key=="format_code":
            w.format_editor()
        elif key.startswith("to_") or key=="formula_preview":
            from .formula_export import export_formula
            text=w.editor.text
            if not text.tag_ranges("sel"):
                return w.status("select_formula")
            target=key[3:] if key.startswith("to_") else "preview"
            value=export_formula(text.get("sel.first","sel.last"),
                                 "word_linear" if target=="word" else target,language=w.language)
            if target=="preview":
                w.display_help(value,key)
            else:
                self.clip(value)
        elif key=="open_suite":
            w.open_suite()
        elif key in ("startup","set_startup"):
            if key=="startup":
                w.startup=launch_book.remember(w.startup,enabled=not w.startup.enabled)
            else:
                path=w.files.path
                if path is None or path.suffix.lower() not in (".mp",".mparam") or w.files.dirty():
                    return w.status("start_save_first")
                w.startup=launch_book.remember(w.startup,script=path)
            w.status("start_configured")
        elif key=="find_block":
            w.navigator.search()
        elif key in ("go_previous","go_next"):
            w.navigator.move(1 if key=="go_next" else -1)
        elif key in ("complete_keyword","complete_function"):
            w.editor.completion(key=="complete_function")
        elif key=="sheets":
            w.files.stored_tables()
        elif key=="link_table":
            self.link_data()
        elif key=="restart_model":
            w.prepare_restart()
        elif key=="history":
            if w.journal.entries:
                w.journal.show(2 if len(w.journal.entries)>1 and w.journal._active_label is w.journal.entries[0] else 1)
            else:
                w.table("history")
        elif key in ("copy_roots","copy_unique"):
            rows=list(solution_rows(w.journal.selected()["blocks"],key=="copy_unique"))
            if not rows:
                return w.status("no_result")
            heads=tuple(w.t(k)for k in ("model","solution_count","variable","value"))
            self.clip(tables.delimited(tables.Sheet(heads,tuple(rows))))
        elif key=="view_roots":
            rows=w.journal.selected()["blocks"]
            w.table("solution_count" if any(r.get("roots") for r in rows) else "parameters")
        elif key=="examples_book":
            w.files.open_concise()
        elif key=="contest_book":
            w.files.open_contest()
        elif key == "license_register":
            w.access.register()
        elif key == "license_refresh":
            w.access.refresh()
        elif key == "update_menu":
            w.updater.check()
        elif key in ("help_topic","guide","api_help","data_help"):
            w.show_help(key)
        elif key.startswith("plot_mode_"):
            w.plot.invoke("mode",key[10:])
        elif key in ("x_source","y_source"):
            w.form.after_idle(w.ui["图横列" if key[0]=="x" else "图纵列"].open_dropdown)
        elif key.startswith(("x_","y_")):
            w.plot.invoke(key[0]+"_scale",key[2:])
        elif key in _PLOT_TARGETS:
            w.plot.invoke("tool",_PLOT_TARGETS[key])
        elif key in _PLOT_DIRECT:
            w.plot.invoke(_PLOT_DIRECT[key])
        elif key=="save_figure":
            if not w.access.allow("export"):
                return
            name=filedialog.asksaveasfilename(parent=w.form.root,title=w.t("save_figure"),
                      defaultextension=".png",filetypes=[("PNG","*.png")],confirmoverwrite=True)
            if name and w.plot.invoke("save_image",name,overwrite=True):
                from .interactive_export import finish
                finish(w,name)

    def link_data(self):
        w=self.work
        path=filedialog.askopenfilename(parent=w.form.root,title=w.t("link_table"),
            filetypes=[("CSV / TSV / Excel",("*.csv","*.tsv","*.xlsx"))])
        if not path:
            return
        text=w.editor.text
        source=json.dumps(Path(path).as_posix(),ensure_ascii=False)
        line="tablefile "+source
        if text.compare("insert","!=","insert linestart"):
            line="\n"+line
        text.insert("insert",line+"\n")
        text.focus_set()
        w.status("check_again")

    def clip(self,value):
        self.work.form.root.clipboard_clear()
        self.work.form.root.clipboard_append(value)
        self.work.status("copied")

    def pick(self,role,key):
        index=self.work.ui[key].current()
        if index<0:
            return
        if role=="panel":
            self.work.plot.invoke("panel",index+1)
        elif index<len(self.column_ids[role]):
            self.work.plot.invoke(role+"_column",self.column_ids[role][index])
        self.sync_plot()

    def sync_plot(self):
        w=self.work
        state=w.plot.state()
        panels=state["panel_names"]
        self._choose("图面选择",panels or [w.t("plot")],max(0,state["panel"]-1),len(panels)>1)
        for axis,widget in (("x","图横列"),("y","图纵列")):
            pairs=state[axis+"_columns"]
            numbers=[n for n,_ in pairs]
            self.column_ids[axis]=numbers
            current=state[axis+"_column"]
            labels=[axis.upper()+"  ·  "+title for _,title in pairs]
            self._choose(widget, labels or [w.t(axis+"_axis")],
                         numbers.index(current) if current in numbers else 0,bool(labels))
        self.sync()

    def _choose(self,name,labels,selected,enabled):
        item=self.work.ui[name]
        if getattr(item,"_mp_labels",None)!=labels:
            item.set_items(labels,silent=True)
            item._mp_labels=labels
        if 0<=selected<len(labels) and item.current()!=selected:
            item.set_selected_indices([selected],silent=True)
        self.work.navigator._state(name,enabled and not self.work.busy)
