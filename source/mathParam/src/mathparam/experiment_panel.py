"""Compare measured solves and independent group fits in the designer-owned form."""
import gc
import json
from queue import Empty, SimpleQueue
from threading import Event, Thread
from time import perf_counter
import tkinter as tk
from tkinter import filedialog

from ttkbootstrap import Style

from . import ADAPTIVE_FE, MAX_EXACT_INTEGER, documents, form_examples, group_fits, report, _service as sdk, tables, toolbox_profile
from .language import book_blocks
from .logging_api import get_logger
from .model import Diagnostic
from .panels import Panel
from .solvers.advanced import ADVANCED
from .worksheet import Grid
from .interactive_export import finish

log = get_logger(__name__)
_FIELDS = ("重复次数", "实验种子", "单次上限", "总额上限")


def _worker(queue, cancel, kind, query):
    started = perf_counter()
    last = 0.

    def notify(data):
        nonlocal last
        now = perf_counter()
        if data["event"] in ("running", "trial_end") or data["event"] == "progress" and now-last > .12:
            last = now
            queue.put(("progress", data))

    try:
        locked = toolbox_profile.disabled_toolboxes()
        if kind == "methods":
            value = group_fits.selection(**query, disabled_toolboxes=locked)
        else:
            service = sdk.group_fit if "group_by" in query else sdk.experiment
            value = service(query, cancel=cancel, notify=notify, disabled_toolboxes=locked)
        terminal = (kind, (value, locked))
    except Diagnostic as exc:
        log.info("experiment input rejected code=%s", exc.code)
        terminal = ("issue", exc.as_dict())
    except Exception:
        log.exception("experiment work failed action=%s", kind)
        terminal = ("issue", Diagnostic("E057").as_dict())
    log.info("experiment work finished action=%s elapsed=%.4f", kind, perf_counter()-started)
    queue.put(terminal)


class ExperimentPanel(Panel):
    def __init__(self, form):
        super().__init__(form, "实验状态", "experiments")
        self.output = self.ui["试次报告"].text
        self.output.configure(font=(self.family, 10), wrap="word", padx=10, pady=7, spacing3=2)
        self.enable_find(self.output)
        self.colors = Style.get_instance().colors
        self.canvas = self.ui["实验图表"]
        self.table = Grid(self,"实验记录")
        self.payload = self.data.get("payload", {})
        self.source = self.payload.get("source", "")
        self._main_source = self.source
        self.missing = self.payload.get("missing", "error")
        self.memory = self.data.get("cache")
        self._main_memory = self.memory
        self.example_index = None
        self.busy = self.closing = self.setting = False
        self.queue = SimpleQueue()
        self.checked = self.result = self.request = None
        self.timings = {}
        self.available = {}
        self.group_counts = {}
        self.model_limit = 0
        self.methods, self.groups = [], []
        self.manual = {"单次上限"} if "max_fe" in self.payload else set()
        self.fields = {}
        self.selection = []
        self.labels({"实验标题": "experiments", "模型标签": "model", "方法标签": "compare_methods",
                     "分组标签": "group_fit", "重复标签": "count_repeats", "首种子标签": "seed",
                     "单次标签": "each_budget", "总额标签": "total_budget", "预览实验": "check_plan",
                     "导出实验": "export", "采用实验": "use_trial", "开始实验": "run_trials",
                     "停止实验": "stop", "关闭实验": "close", "查看帮助": "fs_help"})
        self.translate_cards(self.lang, self.family)
        self.status.configure(wraplength=380, justify="left", font=(self.family, 9))
        selected = self.memory["options"]["block"] if self.memory else self.payload.get("block", 1)
        self._load_blocks(selected)
        labels, self._example_indices = form_examples.options("experiment", self.t, include_current=True)
        self.dropdown("示例选择", labels, 0)
        self.dropdown("实验算法", [])
        self.dropdown("拟合分组", [self.t("no_group")])
        for key in _FIELDS:
            entry = self.ui[key].entry
            default = {"单次上限": self.data.get("limit", "128"), "实验种子": self.data.get("seed", "17")}
            var = self.fields[key] = tk.StringVar(master=form.root, value=default.get(key, entry.get()))
            entry.configure(textvariable=var)
            var.trace_add("write", lambda *args, name=key: self.changed(name))
        self._columns()
        self._clear()

    def translate_cards(self, language, family):
        from .i18n import tr
        for name, keys in (("试次卡标题标签", ("trial", "result_table")),
                           ("对照卡标题标签", ("plot", "report"))):
            self.ui[name].configure(text=" · ".join(tr(language, k) for k in keys),
                                    font=(family, 10, "bold"))
        log.debug("experiment card labels refreshed language=%s", language)

    def bind_actions(self):
        self.help_controls({"实验模型": "experiment_hint", "实验算法": "methods_hint", "重复次数": "trials_hint",
                            "实验种子": "seed_hint", "单次上限": "trial_fe_hint", "总额上限": "budget_total_hint",
                            "实验记录": "trial_plan_hint", "试次报告": "tip_details", "实验图表": "tip_plot",
                            "采用实验": "choose_trial", "预览实验": "tip_check", "拟合分组": "group_fit_hint",
                            "停止实验": "tip_stop", "预计次数": "trials_hint", "示例选择": "form_example_hint",
                            "查看帮助": "experiment_examples_help", **self.table.hints})
        self.bind({"实验模型": self.probe, "拟合分组": self.set_group, "实验算法": self.changed,
                   "预览实验": self.check, "开始实验": self.run, "停止实验": self.stop,
                   "关闭实验": self.form.关闭窗口, "导出实验": self.export, "采用实验": self.accept,
                   "示例选择": self.example_changed, "查看帮助": self.show_help})
        self.table.callback = self.details
        self.canvas.bind("<Configure>", lambda e: self.paint(), add="+")
        self.canvas.bind("<Button-1>", self.select_bar, add="+")
        self.probe()

    def _columns(self):
        middle = "group_value" if self.group else "trial_repeat"
        headers = [("index", "#", 63), ("method", self.t("algorithm"), 180),
                   ("round", self.t(middle), 102), ("seed", self.t("seed"), 137),
                   ("fe", "FE", 129), ("score", self.t("target"), 198),
                   ("status", self.t("status"), 154), ("elapsed", self.t("trial_timing"), 146)]
        self.table.set_details_columns([dict(key=k, title=t, width=w) for k,t,w in headers])

    def _load_blocks(self, selected=1):
        try:
            self.blocks = book_blocks(self.source)
        except Diagnostic:
            self.blocks = []
        titles = []
        for i, (_, block) in enumerate(self.blocks, 1):
            first = next((s.strip() for s in block.splitlines() if s.strip() and not s.startswith("#")), "")
            titles.append(f"{i}   ·   {first[:45]}")
        self.dropdown("实验模型", titles, min(max(0, int(selected)-1), max(0, len(titles)-1)))

    @property
    def group(self):
        index = self.ui["拟合分组"].current()
        return self.groups[index-1] if 0 < index <= len(self.groups) else None

    def _selected(self):
        return [self.methods[n] for n in self.ui["实验算法"].get_selected_indices()
                if 0 <= n < len(self.methods)]

    def _entry(self, key, value):
        self.setting = True
        try:
            self.fields[key].set(str(value))
        finally:
            self.setting = False

    def _bounds(self):
        names = self._selected()
        if "单次上限" not in self.manual:
            kinds = {self.available[n] for n in names}
            cap = 8192 if kinds.intersection({"scipy.differential_evolution", "scipy.dual_annealing",
                                              "scipy.direct", "scipy.oscillatory",
                                              "scipy.differential_evolution.integral",
                                              *ADVANCED.values()}) else 128
            if any(a in ("scipy.minimize.Powell", "scipy.minimize.Nelder-Mead", "scipy.minimize.L-BFGS-B")
                   for a in kinds):
                cap = max(cap, 1024)
            if "mathparam.mpde" in kinds:
                cap = ADAPTIVE_FE
            self._entry("单次上限", self.model_limit or cap)
        try:
            repeats = self._number("重复次数", 1, 32)
            count = self.group_counts[self.group] if self.group else repeats*len(names)
            limit = self._number("单次上限", 1, MAX_EXACT_INTEGER)
        except Diagnostic:
            count, limit = 0, 0
        if "总额上限" not in self.manual:
            self._entry("总额上限", min(count*limit, MAX_EXACT_INTEGER))
        label = f'{self.t("group_fit" if self.group else "trial")}    {count} / 64'
        self.ui["预计次数"].configure(text=label)

    def _enable(self):
        idle = not self.busy
        valid = idle and bool(self.available)
        self.enable(["示例选择"], idle)
        self.enable(["实验模型"], idle and len(self.blocks)>1)
        self.enable(["拟合分组"], valid and bool(self.groups))
        self.enable(["实验算法", "单次上限", "实验种子", "总额上限", "预览实验"], valid)
        self.enable(["重复次数"], valid and not self.group)
        self.enable(["开始实验"], valid and self.checked is not None)
        self.enable(["停止实验"], self.busy)
        self.enable(["导出实验"], idle and bool(self.result and self.result.get("runs")))
        item = self._current()
        self.enable(["采用实验"], idle and self.example_index is None
                    and bool(item and item.get("converged") and item.get("feasible") and not self.group))

    def _clear(self):
        self.result = self.checked = self.request = None
        self.timings = {}
        self.table.clear()
        if self.example_index is None:
            self.write(self.output, self.t("group_fit_hint" if self.group else "experiment_hint"))
        else:
            self.write(self.output, form_examples.preview(self.example_index, self.t, self.lang))
        self.status.configure(text=self.t("check_again"))
        self._enable()
        self.paint()

    def probe(self):
        if self.busy:
            return
        self.available = {}
        self._clear()
        if self.blocks:
            self._launch("methods", self._common())
        else:
            self.status.configure(text=self.t("no_eligible"))

    def example_changed(self, *_args):
        if self.busy:
            return
        index = self.ui["示例选择"].current()
        if index <= 0:
            self.example_index = None
            self.source = self._main_source
            self.memory = self._main_memory
            selected = self.memory["options"]["block"] if self.memory else self.payload.get("block", 1)
            self._load_blocks(selected)
            self.probe()
            log.info("experiment example restored current model")
            return
        if index - 1 >= len(self._example_indices):
            return
        self.example_index = self._example_indices[index - 1]
        self.source = form_examples.source(self.example_index, self.lang)
        self.memory = None
        self._load_blocks(1)
        self.probe()
        log.info("experiment example selected index=%s", self.example_index)

    def show_help(self):
        self.write(self.output, form_examples.guide(
            "experiment", self.t, self.lang, self.example_index))
        log.info("experiment example help shown index=%s", self.example_index)

    def _common(self):
        common = dict(source=self.source, block=self.ui["实验模型"].current()+1, missing=self.missing)
        if self.payload.get("base_dir"):
            common["base_dir"] = self.payload["base_dir"]
        return common

    def set_group(self):
        if self.group:
            self._ungrouped_repeats = self.fields["重复次数"].get()
            self._entry("重复次数", 1)
            indices = self.ui["实验算法"].get_selected_indices()
            self.ui["实验算法"].set_selected_indices(indices[:1], silent=True)
        else:
            self._entry("重复次数", getattr(self, "_ungrouped_repeats", 3))
        self._columns()
        self.changed()

    def changed(self, key=None):
        if self.setting or self.busy:
            return
        if key in _FIELDS:
            self.manual.add(key)
        self._clear()
        self._bounds()

    def _number(self, name, low, high):
        raw = self.fields[name].get().strip()
        if not (raw.isascii() and raw.isdigit() and len(raw) <= 16 and low <= int(raw) <= high):
            raise Diagnostic("E052", detail=name)
        return int(raw)

    def _options(self):
        names = self._selected()
        if not names or (self.group and len(names) != 1):
            raise Diagnostic("E052", detail="methods")
        req = dict(version=1, **self._common(), max_fe=self._number("单次上限", 1, MAX_EXACT_INTEGER),
                   total_fe=self._number("总额上限", 1, MAX_EXACT_INTEGER), seed=self._number("实验种子", 0, 2**32-1))
        if self.group:
            req.update(group_by=self.group, method=names[0])
        else:
            req.update(methods=names, repeats=self._number("重复次数", 1, 32))
        return req

    def show_error(self, issue):
        self.status.configure(text=issue["code"] + "    " + self.t(issue["code"]))
        notes = [report.describe_issue(issue, self.lang)]
        field = issue.get("detail")
        if field in _FIELDS:
            limits = {"重复次数": "1 … 32", "实验种子": "0 … 4294967295"}
            self.ui[field].entry.focus_set()
            notes.append(limits.get(field, f"1 … {MAX_EXACT_INTEGER}"))
        elif field in ("methods", "trials"):
            notes.append(self.t("group_fit_hint" if self.group else "choose_methods"))
        elif issue["code"] == "E050":
            notes.append(self.t("no_eligible"))
        self.write(self.output, "\n\n".join(notes))

    def check(self):
        if not self.busy:
            self._clear()
            self.request = self._options()
            self._launch("check", dict(self.request, action="check"))

    def run(self):
        if self.busy or self.checked is None:
            return
        if self.request != self._options():
            self.changed()
            return
        if not self.permitted("experiment"):
            return
        self.timings = {}
        self._launch("run", dict(self.request, action="run", confirm=self.checked))

    def _launch(self, action, request):
        log.info("experiment start action=%s", action)
        self.busy = True
        self.cancel = Event()
        self._enable()
        self.status.configure(text=self.t("running" if action == "run" else "check") + " …")
        gc.collect()
        Thread(target=_worker, args=(self.queue, self.cancel, action, request),
               name="mathParam-experiments", daemon=True).start()
        self.form.after(25, self._poll)

    def _poll(self):
        while True:
            try:
                kind, message = self.queue.get_nowait()
            except Empty:
                self.form.after(30, self._poll)
                return
            if kind == "progress":
                if message["event"] == "trial_end":
                    self.timings[message["index"]] = message["elapsed_s"]
                if not self.cancel.is_set():
                    self.status.configure(text=f'{self.t("trial")} {message["index"]}    ·    FE {message["fe"]}')
                continue
            self.busy = False
            self.call(self._finish, kind, message)
            self._enable()
            if self.closing:
                self.form.after_idle(self.form.关闭窗口)
            return

    def _finish(self, kind, message):
        if kind == "issue":
            self.checked = None
            self.show_error(message)
            return
        value, locked = message
        if kind == "methods":
            self._methods(*value, locked)
            return
        log.info("experiment result status=%s fe=%d", value["status"], value["fe"])
        self.checked = value.get("confirm") if value["status"] == "ready" else None
        self.result = value
        if self.checked is not None or value.get("runs"):
            self._records()
            if value.get("runs"):
                self.memory = dict(options=self.request, result=value, source=self.source, missing=self.missing,
                                   disabled=locked, timings=self.timings)
                from .session_panels import publish
                publish(self,"experiments")
        elif value.get("diagnostic"):
            self.show_error(value["diagnostic"])
        else:
            self.status.configure(text=self.t(report.reason_key(value["status"])))

    def _methods(self, methods, counts, seed, limit, locked):
        # The example's cap applies unless the user entered a manual trial limit.
        self.model_limit = limit
        self.group_counts = counts
        groups = list(counts)
        if "实验种子" not in self.manual and "seed" not in self.payload:
            self._entry("实验种子", seed)
        self.available = methods
        self.methods, self.groups = list(methods), list(groups)
        self.dropdown("拟合分组", [self.t("no_group"), *groups])
        self.dropdown("实验算法", [report.method_title(n, self.lang) for n in self.methods])
        self._columns()
        if not self.methods:
            self.status.configure(text=self.t("no_eligible"))
            return
        primary = "auto" if self.example_index is not None else self.payload.get("method", "auto")
        chosen = [primary] if primary in methods else []
        # Keep the checked plan explicit and avoid comparing auto to its own alias.
        if chosen:
            for candidate in ("slsqp", "powell", "trf", "de"):
                if candidate in methods and methods[candidate] != methods[primary]:
                    chosen.append(candidate)
                    break
        self.ui["实验算法"].set_selected_indices([self.methods.index(k) for k in chosen], silent=True)
        self._bounds()
        self.status.configure(text=self.t("check_again" if chosen else "choose_methods"))
        guidance = (self.t("experiment_hint") + "\n\n" + self.t("methods_hint") + "\n\n" +
                    self.t("trial_plan_hint"))
        if self.example_index is not None:
            guidance = form_examples.preview(self.example_index, self.t, self.lang) + "\n\n" + guidance
        self.write(self.output, guidance)
        memo = self.memory
        if (self.example_index is not None or not memo
                or memo["options"]["block"] != self._common()["block"] or memo["disabled"] != locked):
            return
        options = memo["options"]
        names = options["methods"] if "methods" in options else [options["method"]]
        if not set(names).issubset(self.methods):
            return
        if "group_by" in options:
            if options["group_by"] not in groups:
                return
            self.ui["拟合分组"].set_selected_indices([self.groups.index(options["group_by"])+1], silent=True)
        self.ui["实验算法"].set_selected_indices([self.methods.index(k) for k in names], silent=True)
        self.manual.update(("单次上限", "总额上限", "实验种子"))
        for field, key in zip(_FIELDS, ("repeats", "seed", "max_fe", "total_fe"), strict=True):
            self._entry(field, options.get(key, 1))
        self._columns()
        self._bounds()
        self.request, self.result, self.timings = options, memo["result"], memo["timings"]
        self._records()

    def _records(self):
        data = self.result
        rows = data.get("runs") or data["plans"]
        items = []
        for r in rows:
            seq = r["index"]
            elapsed = self.timings.get(seq)
            items.append(dict(index=str(seq), method=report.method_title(r["method"], self.lang),
                              round=tables.display(r.get("group", r["repeat"])), seed=str(r["seed"]),
                              fe=f'{r.get("fe", 0)} / {r["max_fe"]}',
                              score=report.number(r.get("objective"), 16),
                              status=self.t(report.reason_key(r.get("status", "ready"))),
                              elapsed="—" if elapsed is None else f"{elapsed:.4f}"))
        self.table.set_items(items)
        winner = data.get("best")
        if items:
            index = next((i for i,r in enumerate(rows) if winner and r["index"] == winner["index"]), 0)
            self.table.select_index(index)
            self.table.ensure_visible(index)
        self.ui["预计次数"].configure(text=f'{self.t("trial")}    {len(items)} / {len(data["plans"])}')
        status = self.t(report.reason_key(data["status"]))
        self.status.configure(text=f'{status}   ·   FE {data["fe"]} / {data["total_fe"]}'
                              f'   ·   {self.t("remaining_fe")} {data["total_fe"]-data["fe"]}')
        self.details()
        self.paint()

    def _current(self):
        rows = self.result and (self.result["runs"] or self.result["plans"])
        if rows:
            selected = self.table.get_selected_indices()
            if selected and 0 <= selected[0] < len(rows):
                return rows[selected[0]]
        return None

    def details(self):
        item = self._current()
        if item:
            lines = [f'#{item["index"]}   ·   {item["algorithm"]}']
            if self.group:
                rows = item.get("source_rows", ())
                lines.extend([f'{self.t("group_value")}    {item["group"]}',
                              f'{self.t("group_rows")}    ' + ", ".join(map(str, rows[:40])) +
                              (" …" if len(rows)>40 else "")])
            if item.get("response"):
                lines.append(report.as_text(item["response"], self.lang, details=False))
            elif item.get("diagnostic"):
                lines.append(report.describe_issue(item["diagnostic"], self.lang))
            elif item.get("plan"):
                plan = item["plan"]
                names = self.result.get("parameter_names", ())
                lines.append(self.t("initial"))
                lines.extend(f"{k} = {tables.display(v)}" for k,v in zip(names,plan["initial"]))
                lines.append(self.t("trial_plan_hint"))
            self.write(self.output, "\n".join(lines))
        self._enable()
        self.paint()

    def paint(self):
        canvas = self.canvas
        canvas.delete("all")
        self.selection = []
        width, height = canvas.winfo_width(), canvas.winfo_height()
        if width < 100 or height < 80:
            return
        colors = self.colors
        canvas.configure(background=colors.bg)
        rows = self.result and (self.result.get("runs") or self.result.get("plans"))
        if not rows:
            canvas.create_text(width/2, height/2, text=self.t("trial_plan_hint"), fill=colors.secondary,
                               font=(self.family, 10), width=max(90, width-72))
            return
        measured = bool(self.result["runs"])
        key = "fe" if measured else "max_fe"
        high = max(1, max(r[key] for r in rows))
        left, right, top, bottom = 58, width-16, 43, height-32
        canvas.create_text(14, 16, anchor="w", text=self.t("evaluations" if measured else "budget"),
                           font=(self.family, 10, "bold"), fill=colors.fg)
        winner = self.result.get("best")
        if winner is not None:
            label = f'{self.t("best_value")}   {report.number(winner["objective"], 12)}   ·   #{winner["index"]}'
            canvas.create_text(right, 16, anchor="e", text=label, font=(self.family, 9), fill=colors.primary)
        for mark in sorted(set((0, high//2, high))):
            y = bottom - (bottom-top)*mark/high
            canvas.create_line(left, y, right, y, fill=colors.border)
            canvas.create_text(left-6, y, anchor="e", text=str(mark), fill=colors.secondary, font=(self.family, 9))
        step = max(1, (right-left)/len(rows))
        selected = self._current()
        for i, r in enumerate(rows):
            x = left+i*step
            y = bottom-(bottom-top)*r[key]/high
            fill = colors.primary if measured else colors.secondary
            if measured and not r["converged"]:
                fill = colors.warning
            if winner is not None and r["index"] == winner["index"]:
                fill = colors.success
            if r is selected:
                canvas.create_rectangle(x+1, top-4, x+step-1, bottom+3, outline=colors.fg)
            gap = min(12, step*.17)
            canvas.create_rectangle(x+gap, min(y,bottom-1), x+step-gap, bottom, fill=fill, outline="")
            if i % max(1, (len(rows)+11)//12) == 0:
                canvas.create_text(x+step/2, bottom+14, text=f'#{r["index"]}',
                                   font=(self.family, 9), fill=colors.fg)
            self.selection.append((x, x+step))

    def select_bar(self, event):
        for i, (left, right) in enumerate(self.selection):
            if left <= event.x < right:
                self.table.select_index(i)
                self.table.ensure_visible(i)
                self.details()
                break

    def export(self):
        if not self.result or not self.result.get("runs") or self.busy:
            return
        if not self.permitted("export"):
            return
        path = filedialog.asksaveasfilename(parent=self.form.root, title=self.t("export_data"),
            filetypes=[("JSON", "*.json"), ("CSV", "*.csv"), ("TSV", "*.tsv")],
            defaultextension=".json", confirmoverwrite=True)
        if not path:
            return
        if path.casefold().endswith((".csv", ".tsv")):
            edited = self.table.snapshot()
            state = self.table.state
            output = edited if state.dirty or state.filters or state.sort else tables.trials(
                self.result,self.lang,self.timings)
            tables.export(path, output, overwrite=True)
        else:
            # The report keeps measured values. It is neither a model file nor a run permission.
            data = {k:v for k,v in self.result.items() if k not in ("runs", "confirm")}
            sheet = self.table.snapshot()
            if self.table.state.dirty or self.table.state.filters or self.table.state.sort:
                data["worksheet"] = dict(headers=sheet.headers,rows=sheet.rows)
            data["runs"] = []
            for trial in self.result["runs"]:
                record = {k:v for k,v in trial.items() if k not in ("response", "payload")}
                if trial.get("response"):
                    record["response"] = {k:v for k,v in trial["response"].items() if k != "confirm"}
                record["elapsed_s"] = self.timings.get(trial["index"])
                data["runs"].append(record)
            documents.atomic_write(path, json.dumps(data, ensure_ascii=False, allow_nan=False,
                                                     indent=2).encode("utf-8"), overwrite=True)
        finish(self,path)

    def stop(self):
        if self.busy:
            self.cancel.set()
            self.status.configure(text=self.t("stop_requested"))
            log.info("experiment stop requested")

    def accept(self):
        item = self._current()
        if self.busy or self.group or not item or not item.get("converged") or not item.get("feasible"):
            self.status.configure(text=self.t("choose_trial"))
            return
        self.form._返回数据 = dict(experiment=self.memory, selected=item)
        self.form.关闭窗口()

    def close(self):
        self.hints.dismiss()
        if self.busy:
            self.closing = True
            self.stop()
            return False
        if not self.form._返回数据 and self.memory and self.example_index is None:
            self.form._返回数据 = dict(experiment=self.memory)
        return True
