"""Run F9 against the current question and publish non-destructive session events."""
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
import re
import threading

from . import analysis_summary, curve_values, presentation, statement_eval
from .language import book_blocks
from .prediction_editor import python_fences
from .statement_declarations import Declaration, parse_declaration
from .navigation import outline
from .logging_api import get_logger
from .model import Diagnostic
from .presentation_syntax import extract

log = get_logger(__name__)

def label(lang, key):
    from .i18n import tr
    return {"execute_statement": tr(lang,"statement_execute")+"    F9",
            "sa_menu": tr(lang,"parameter_sensitivity"), "sa_css": "CSS",
            "sa_partial": tr(lang,"profile_partial"), "sa_morris": analysis_summary.label(lang,"method_morris"),
            "sa_sobol": "Sobol", "sa_scipysobol": "SciPy Sobol", "sa_salibmorris": "SALib Morris",
            "statement_result": tr(lang,"statement_result")}[key]


def _valid_files(row):
    from .session_log import _source_files
    for source in [*row.get("table_files", ()), *_source_files(row)]:
        filename = source.get("path", source.get("filename"))
        if filename and filename != "<inline>":
            try:
                if sha256(Path(filename).read_bytes()).hexdigest() != source["sha256"]:
                    return False
            except OSError:
                return False
    return True


_COLUMN_PLOT = re.compile(r"^\s*(?:groupplot|slotplot|分表图|跨表图)\s*\(", re.I)


def _column_plot(line):
    """Read one plot directive with the model grammar, without evaluating a candidate."""
    if not _COLUMN_PLOT.match(line):
        return None
    from .language._expression import Names
    from .language._lex import statements
    from .language._syntax import Block, Statement
    block = Block(Names("P7"), allow_plan=True)
    token_row, = statements(line,phase="P7")
    Statement(token_row,block).read(first=True)
    spec = block.plot_spec
    if not spec:
        raise ValueError
    return dict(kind=spec.kind,columns=spec.columns)


def _numeric(text):
    # Presentation directives do not alter a solved model. Preserve every byte
    # of inline code, including spaces and blank lines inside multiline literals.
    if "```" not in text and not re.search(r"(?im)^[ \t]*(?:groupplot|slotplot|分表图|跨表图)\s*\(",text):
        return tuple(line.rstrip() for line in text.splitlines() if line.strip())
    lines = text.splitlines()
    code = set()
    for fence in python_fences(text):
        code.update(range(fence.open_line,(fence.close_line or len(lines))+1))
    return tuple(line if i in code else line.rstrip() for i,line in enumerate(lines,1)
                 if i in code or (line.strip() and not _column_plot(line)))


@dataclass
class Snapshot:
    core: tuple
    source: str
    row: dict
    result: dict
    request: dict
    variables: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)

    def matches(self, text):
        # Trailing expressions can be evaluated interactively. A changed model declaration
        # must never acquire the parameters of the previous problem.
        lines = _numeric(text)
        if lines[:len(self.core)] != self.core or not _valid_files(self.row):
            return False
        for extra in lines[len(self.core):]:
            if not extra.lstrip().startswith("#"):
                row = dict(self.row, point=self.row.get("point") or self.row.get("best_feasible"))
                statement_eval.evaluate(extra, dict(row,session_details=self.details), self.variables, dry=True)
        return True


class Workspace:
    def __init__(self, work):
        self.work = work
        self.snapshots = {}
        self.details = {}
        self.titles = {}
        self.pending = None
        self.scratch = {}
        self.display = None

    def reset(self):
        self.snapshots.clear()
        self.scratch.clear()
        self.details.clear()
        self.titles.clear()
        self.display = None
        self.pending = None
        log.debug("statement workspace reset")

    def key(self, index):
        # FileActions resets this namespace when replacing a document, never on Save As.
        return index

    def remember(self, result, request):
        if (not request or request.get("mode") != "script" or result.get("action") != "run"
                or not result.get("blocks")):
            return
        try:
            blocks = book_blocks(request["source"])
            for row in result["blocks"]:
                if not (row.get("point") or row.get("best_feasible")):
                    continue
                idx = row["index"]
                source = blocks[idx-1][1]
                core = _numeric(extract(source)[0])
                snap = Snapshot(core, source, row, result, request)
                key = self.key(idx)
                self.snapshots[key] = snap
                self.scratch.pop(key, None)
                self.details.pop(key, None)
        except (IndexError, Diagnostic, ValueError):
            log.exception("cannot retain statement snapshot")

    def preserve(self):
        """An isolated scratch line or a display edit does not invalidate a stored solve."""
        w = self.work
        if not (w.result and w.result.get("action")=="run" and w.mode=="script"):
            return False
        try:
            blocks = book_blocks(w.editor.read())
            rows = w.result["blocks"]
            if not rows:
                return False
            for row in rows:
                snap = self.snapshots.get(self.key(row["index"]))
                if not snap or snap.result is not w.result:
                    return False
                text = blocks[row["index"]-1][1]
                if not snap.matches(extract(text)[0]):
                    return False
            return True
        except (ValueError, IndexError, Diagnostic):
            return False

    def context(self, line=None):
        w = self.work
        if w.busy or w.mode != "script" or w.journal.index:
            raise ValueError
        widget = w.editor.text
        selected = widget.tag_ranges("sel")
        if line and selected:
            lo, hi = (int(widget.index(i).split(".")[0]) for i in selected)
            if line < lo or line > hi or (line == hi and hi != lo and widget.index(selected[1]).endswith(".0")):
                selected = ()
        if selected:
            line = int(widget.index(selected[0]).split(".")[0])
        elif not line:
            line = int(widget.index("insert").split(".")[0])
        blocks = book_blocks(w.editor.read())
        idx = max(i for i, (n, _) in enumerate(blocks, 1) if n <= line)
        first, source = blocks[idx-1]
        local = line-first+1
        core, specs = extract(source)
        key = self.key(idx)
        title = outline(source)[0].title
        if key in self.titles and title != self.titles[key]:
            self.scratch.pop(key, None)
            self.details.pop(key, None)
        self.titles[key] = title
        snapshot = self.snapshots.get(key)
        try:
            if snapshot and not snapshot.matches(core):
                snapshot = None
        except (ValueError, Diagnostic):
            snapshot = None
        row = snapshot.row if snapshot else {}
        row = dict(row, point=row.get("point") or row.get("best_feasible"))
        temp = snapshot.variables if snapshot else self.scratch.get(key, {})
        row["session_details"] = snapshot.details if snapshot else self.details.get(key, {})
        row.setdefault("title",title)
        return idx, snapshot, row, temp, source, specs, selected, local

    def command(self, ctx, *, dry=False):
        idx, snap, row, temp, source, specs, selected, line = ctx
        widget = self.work.editor.text
        lines = source.splitlines()
        if not 1 <= line <= len(lines):
            raise ValueError
        if any(f.open_line <= line <= (f.close_line or len(lines)) for f in python_fences(source)):
            raise ValueError
        spec = next((s for s in specs if s["line"] <= line <= s["end_line"]), None)
        text = widget.get(*selected).strip() if selected else lines[line-1].strip()
        if spec and selected and text != "\n".join(lines[spec["line"]-1:spec["end_line"]]).strip():
            raise ValueError
        if spec:
            if not snap:
                raise ValueError
            if spec["kind"] == "historyplot" and not row.get("optimization_history"):
                raise ValueError
            if spec["kind"] in ("chart", "curvereport") and not (row.get("curve_data") or row.get("plot_tables")):
                raise ValueError
            return spec
        plot = _column_plot(text)
        if plot:
            tables = row.get("plot_tables")
            if not snap or not tables or any(max(plot["columns"])>len(tab["columns"]) for tab in tables):
                raise ValueError
            return dict(kind="column_plot",plot_spec=plot,title=text)
        # A numeric line inside a table is a row, even for a one-column table.
        # A partial selection (e.g. a parameter name) is still a possible expression.
        if not selected or "\n" in text or text == lines[line-1].strip():
            if not re.match(r"^(?:let|定义)\s", text, re.I) or "\n" in text:
                declaration = parse_declaration(source, line, text if selected else "", dry=dry)
                if declaration:
                    return declaration
        if "\n" in text:
            raise ValueError
        statement_eval.evaluate(text, row, temp, dry=True)
        return text

    def _publish(self, ctx, kind, command, *, answer="", value=None, focus="", projection=None):
        idx, snap, row, temp, source = ctx[:5]
        w = self.work
        if snap:
            self.display = snap.row
            w.result, w.requested = snap.result, snap.request
            row = {**row, **snap.row}
            metadata = snap.details
        else:
            self.display = None
            metadata = self.details.get(self.key(idx), {})
            row.update(index=idx)
        if projection:
            row.update(projection)
        w.journal.statement(row, source, kind, command, answer=answer,
                            variables=temp, details=metadata, value=value,
                            focus=focus, solved=bool(snap))

    def _declare(self, ctx, declaration):
        idx, snap, row, temp = ctx[:4]
        key = self.key(idx)
        details = snap.details if snap else self.details.setdefault(key, {})
        point = row.get("point") or {}
        measured = dict(zip(row.get("parameter_names", ()), point.get("parameters", ())))
        protected = {**row.get("memory_constants", {}), **measured}
        values = dict(declaration.values)
        # Even a declared start is not allowed to replace an estimated parameter.
        for name, detail in declaration.details.items():
            if name in protected:
                values[name] = protected[name]
            elif detail.get("text"):
                values[name] = detail["value"]
            elif detail.get("elements") and all(k in protected for k in detail["elements"]):
                flat = [protected[k] for k in detail["elements"]]
                for a,b in reversed(detail.get("axes", ())[1:]):
                    width = b-a+1
                    flat = [flat[i:i+width] for i in range(0,len(flat),width)]
                values[name] = flat
            elif detail.get("fixed") and detail.get("lower") is not None and detail["lower"]==detail.get("upper"):
                values[name] = detail["lower"]
            if detail.get("kind") == "let" and not detail.get("constant"):
                _, values[name] = statement_eval.evaluate(detail["definition"], row, {**temp, **values})
        for name in declaration.details:
            temp.pop(name, None)
        temp.update(values)
        details.update(declaration.details)
        if not snap:
            self.scratch[key] = temp
        labels = []
        for name in declaration.details:
            data = (str(values[name]) if name in values else self.work.t("no_start_value"))
            labels.append(f"{name} = {data}" if name in values else f"{name}   ·   {data}")
        self._publish(ctx, "memory", declaration.text, answer="\n".join(labels))
        log.info("F9 declaration block=%d kind=%s names=%d", idx, declaration.kind, len(labels))

    def available(self, line=None):
        try:
            ctx = self.context(line)
            _, snap, row, *_ = ctx
            can_analyze = (snap and row.get("task") in ("fit","minimize","maximize")
                           and "integrator" not in row.get("plan", {}) and row.get("domains")
                           and all(d.get("kind")=="real" for d in row["domains"]))
            methods = {"css", "partial", "morris", "sobol", "scipysobol", "salibmorris"} if can_analyze else set()
            try:
                self.command(ctx, dry=True)
                return True, methods
            except (ValueError, Diagnostic, IndexError):
                return False, methods
        except (ValueError, Diagnostic, IndexError):
            return False, set()

    def run(self, line=None, method=None):
        w = self.work
        try:
            ctx = self.context(line)
            idx, snap, row, temp, source, specs, _, _ = ctx
            if method == "window" and snap:
                w.open_analysis([row], snap.request, parameter_profile=True)
                return
            item = (next((s for s in specs if s["kind"] == "sensitivity"
                          and s.get("method","css") == method), None)
                    if method else self.command(ctx))
            if method and item is None:
                item = dict(kind="sensitivity", title=label(w.language,"sa_"+method), method=method,
                            samples=256 if method.endswith("sobol") else 20, range=10.,
                            plots=["ranking","individual","combined","sampleerror"],
                            metric="objective", run="manual", sampling="continuous")
            if isinstance(item, Declaration):
                return self._declare(ctx, item)
            if isinstance(item, str):
                name, value = statement_eval.evaluate(item, row, temp)
                if name:
                    temp[name] = value
                    key = self.key(idx)
                    metadata = snap.details if snap else self.details.setdefault(key, {})
                    metadata[name] = dict(kind="let", definition=item)
                    if not snap:
                        self.scratch[key] = temp
                self._publish(ctx, "statement_result", item, answer=f"{name or item} = {value}", value=value)
                log.info("statement evaluated block=%d named=%s", idx, bool(name))
                return
            if not snap:
                raise ValueError
            if item["kind"] in ("saveresult", "savetable", "saveplot", "copyplot", "plotview"):
                self._output(ctx, item)
                return
            if item["kind"] == "column_plot":
                from .plot_data import make_panels
                projection = dict(plot_spec=item["plot_spec"],figures=[],presentation=[])
                if not make_panels(dict(row,**projection)):
                    raise ValueError
                self._publish(ctx, "plot", item["title"], projection=projection)
                return
            if item["kind"] == "sensitivity":
                self.start_analysis(ctx, item)
                return
            if "curve_data" not in row:
                row["curve_data"] = curve_values.from_row(row)
            if item["kind"] == "curvereport":
                row["curve_report"] = curve_values.summary(row["curve_data"], item)
            row["presentation"] = specs
            presentation.figures(row, w.language)
            for key in ("presentation", "curve_data", "figures", "curve_report"):
                if key in row:
                    snap.row[key] = row[key]
            self._publish(ctx, "plot" if item["kind"] != "curvereport" else "statement_result",
                          item["title"], focus=item.get("title",""))
        except (ValueError, Diagnostic, IndexError, StopIteration, KeyError) as exc:
            log.info("statement unavailable: %s", exc)
            w.status(exc.code if isinstance(exc, Diagnostic) else "statement_not_ready")

    def _output(self, ctx, item):
        """F9 uses the matching numerical snapshot and the current view declarations."""
        from .output_commands import save_one
        idx, snap, row, _, _, specs = ctx[:6]
        w = self.work
        kind = item["kind"]
        if kind != "plotview" and not w.access.allow("export"):
            return
        row["presentation"] = [s for s in specs if s["kind"] != "plotview" or
                               kind != "plotview" or s["line"] <= item["line"]]
        if any(s["kind"] in ("chart", "historyplot", "sensitivity") for s in specs):
            if "curve_data" not in row:
                row["curve_data"] = curve_values.from_row(row)
            presentation.figures(row, w.language)
        if kind == "plotview":
            self._publish(ctx, "plot", "plotView", projection=row)
        elif kind == "copyplot":
            # Clipboard changes require an explicit desktop action.
            current = w.plot._row or {}
            if (current.get("index") != idx or current.get("presentation") != row["presentation"]
                    or current.get("point") != row.get("point")):
                w.plot.set_result(row, lang=w.language, family=w.family, colors=w.colors)
            action = {"all": "copy_all", "selected": "copy_selected", "image": "copy_image"}
            if not w.plot.invoke(action[item.get("what", "image")]):
                raise Diagnostic("E028", detail=w.plot.last_error or "copyPlot")
            w.status("copied")
        else:
            folder = w.files.output_folder()
            try:
                saved = save_one(snap.result, row, item, source=snap.request["source"],
                                 folder=folder, language=w.language, allow_absolute=True)
            except Diagnostic as exc:
                if exc.code == "E041" and exc.detail in ("exists", "created"):
                    w.status("output_exists", "   " + item["title"])
                    return
                if exc.code == "E035" and exc.detail == "base_dir":
                    w.status("start_save_first")
                    return
                raise
            except (OSError, ValueError, OverflowError) as exc:
                log.exception("statement export failed block=%d", idx)
                raise Diagnostic("E054") from exc
            self._publish(ctx, "statement_result", item["title"], answer=f'{w.t("saved")}   {saved}')
        log.info("statement output block=%d action=%s", idx, kind)

    def focus(self, title):
        w = self.work
        if w.busy or w._closing:
            return
        if w._chart_pending is not None:
            w.canvas.after_cancel(w._chart_pending)
            w._paint()
        names = w.plot.state()["panel_names"]
        for i, name in enumerate(names):
            if name == title or (title not in names and title in name):
                w.plot.invoke("panel", i+1)
                break

    def start_analysis(self, ctx, item):
        from .desktop import _worker
        w = self.work
        if not w.access.allow("solve"):
            return
        _, snap, row, _, source, specs, _, _ = ctx
        # Re-check the current declarations. Trailing scratch expressions are excluded
        # from the new request and can never run as part of the prediction module.
        core = extract(snap.source)[0]
        lines = source.splitlines()
        blocks = ["\n".join(lines[s["line"]-1:s["end_line"]]) for s in specs]
        payload = {k:v for k,v in snap.request.items()
                   if k in ("version", "base_dir", "mode", "missing", "seed", "max_analysis")}
        payload.update(action="analyze", source=core+"\n"+"\n".join(blocks),
                       analysis=dict(kind="parameter_sensitivity", title=item["title"],
                                     parameters=row["point"]["parameters"]))
        if "line" not in item:
            payload["analysis"]["options"] = {k:v for k,v in item.items()
                                              if k not in ("title","kind","run")}
            specs.append(item)
        self.pending = (ctx, specs, item)
        w._cancel = threading.Event()
        w._run_id += 1
        w.set_busy(True)
        w.status("running")
        threading.Thread(target=_worker, args=(w._messages,w._run_id,payload,w._cancel,None),
                         name="mathParam-analysis", daemon=True).start()
        w.form.after(20,w._poll)

    def complete(self, result):
        w = self.work
        ctx, specs, item = self.pending
        snap = ctx[1]
        self.pending = None
        w.set_busy(False)
        if result.get("action") == "analyze" and result.get("ok"):
            analysis = result["blocks"][0]["analysis_result"]
            row = snap.row
            row["presentation"] = specs
            row.setdefault("sensitivities", {})[item["title"]] = analysis
            row["analysis_count"] = row.get("analysis_count", 0) + analysis["analysis_count"]
            snap.result["analysis_count"] = snap.result.get("analysis_count", 0)+analysis["analysis_count"]
            presentation.figures(row, w.language)
            self._publish(ctx, "parameter_sensitivity", item["title"], focus=item["title"])
            w.status("results", str(analysis["analysis_count"]))
        else:
            w.status("cancelled" if result.get("action") == "check" else
                     result.get("diagnostic", {}).get("code", "check_again"))
        if w._closing:
            w.form.after_idle(w.form.关闭窗口)
