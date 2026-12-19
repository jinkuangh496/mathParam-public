"""Rate-limited views of metered evaluations. The worker never calls Tk."""
from collections import deque
from math import hypot, sqrt, isfinite
from time import perf_counter

from .logging_api import get_logger
from .report import number

log = get_logger(__name__)
INTERVAL = .5


def _tables(row, point):
    """Use only original rows and the predictions already paid for by the solver."""
    tables = row.get("plot_tables", ())
    lines = sum(len(t["responses"]) for t in tables)
    if not lines or lines > 12 or len(tables) > 6 or not point.predictions:
        return ()
    out = []
    for t in tables:
        n = len(t["rows"])
        count = min(n, max(2, min(480//lines, 4096//len(t["columns"]))))
        indices = [round(j*(n-1)/max(1,count-1)) for j in range(count)]
        projected = dict(index=t["index"], name=t.get("name"), columns=t["columns"],
                         rows=tuple(t["rows"][i] for i in indices),
                         row_numbers=tuple(t["row_numbers"][i] for i in indices), responses=[])
        for response in t["responses"]:
            pos = [response["point_indices"][i] for i in indices]
            projected["responses"].append(dict(
                column=response["column"], active=tuple(p is not None for p in pos),
                predictions=tuple(point.predictions[p-1] if p is not None else None for p in pos)))
            if "validation" in response:
                projected["responses"][-1]["validation"] = tuple(response["validation"][i] for i in indices)
        out.append(projected)
    return out


class LiveResults:
    """One producer, one consumer. An unread drawing is replaced, never queued."""
    def __init__(self):
        self.pending = deque(maxlen=1)
        self.interval = INTERVAL
        self.started = perf_counter()
        self.limit = None
        self.due = self.started
        self.history = deque(maxlen=180)
        self.key = None
        self.incumbent = None
        self.case = None
        self.disabled = False

    def begin_case(self,index):
        self.case = index

    def offer(self,row,fe,used,best):
        now = perf_counter()
        if self.disabled or now < self.due:
            return
        self.due = now + self.interval
        try:
            self._publish(row,fe,used,best,now)
        except Exception:
            # Presentation must never affect stopping, accounting or the terminal result.
            self.disabled = True
            log.exception("live preview disabled for this run")

    def _publish(self,row,fe,used,best,now):
        from .execution import _rank
        key = (row["index"],self.case)
        task = row["task"]
        if key != self.key:
            self.history.clear()
            self.incumbent = None
            self.key = key
        if best is not None and (self.incumbent is None or _rank(best,task)<_rank(self.incumbent,task)):
            self.incumbent = best
        p = self.incumbent
        if p is None:
            # A run may spend many evaluations finding its first finite point.
            # Update the counter without drawing a made-up objective or curve.
            self.pending.append(dict(fe=fe,used=used,limit=self.limit or row["plan"]["max_fe"],
                                     index=row["index"],case=self.case,task=task,
                                     title=row.get("title",""),algorithm=row["plan"]["algorithm"],
                                     elapsed=now-self.started,score=None,chart=None,history=()))
            return
        score = sum(p.violations) if task=="feasible" else p.objective
        if score is None or not isfinite(score):
            return
        if self.history and self.history[-1][2] != p.feasible:
            self.history.clear()
        self.history.append((fe,score,p.feasible))
        tables = _tables(row,p)
        if tables:
            chart = dict(plot_tables=tables,plot_spec=row.get("plot_spec"))
        else:
            chart = dict(trace=[dict(fe=n,objective=x) for n,x,_ in self.history])
        metric = row.get("loss","sse").upper() if task=="fit" else "SSE" if task=="solve" else None
        rmse = None
        if task in ("fit","solve") and 0<len(p.residuals)<=20000:
            rmse = hypot(*p.residuals)/sqrt(len(p.residuals))
        self.pending.append(dict(fe=fe,used=used,limit=self.limit or row["plan"]["max_fe"],
                                 index=row["index"],case=self.case,task=task,
                                 title=row.get("title",""),algorithm=row["plan"]["algorithm"],
                                 names=row["parameter_names"],parameters=p.parameters,
                                 metric=metric,score=score,feasible=p.feasible,elapsed=now-self.started,
                                 rmse=rmse,chart=chart,history=tuple(self.history)[-12:]))

    def take(self):
        try:
            return self.pending.pop()
        except IndexError:
            return None


def lines(snapshot,t):
    v = snapshot
    heading = v["title"] or t(v["task"])
    if v["case"] is not None:
        heading += f'    #{v["case"]}'
    yield heading, "heading"
    yield f'{v["algorithm"]}    ·    FE {v["fe"]} / {v["limit"]}    ·    {v["elapsed"]:.2f} s', "muted"
    if v["score"] is None:
        yield t("running"), "body"
        return
    metric = v["metric"] or t("violations" if v["task"]=="feasible" else "target")
    label = t("best_value" if v["feasible"] else "candidates")
    yield f'{label}    {metric} = {number(v["score"],17)}', "answer"
    if not v["feasible"]:
        yield t("feasible_no"),"error"
    if v["rmse"] is not None and metric != "RMSE":
        yield "RMSE = "+number(v["rmse"],12),"body"
    yield t("parameters"),"heading"
    for name,value in zip(v["names"][:128],v["parameters"][:128]):
        yield f"{name} = {number(value,15)}","body"
    if len(v["names"])>128:
        yield "…","muted"
    if len(v["history"])>1:
        yield "FE    ·    "+metric,"heading"
        yield "\n".join(f"{n}    {number(x,14)}" for n,x,_ in reversed(v["history"])),"muted"
