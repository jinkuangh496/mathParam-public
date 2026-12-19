"""Views over existing results. Never invoke a solver while drawing, copying or exporting."""
from math import isclose
import re
from time import perf_counter

from .logging_api import get_logger
from .model import Diagnostic
from .language import book_blocks

log = get_logger(__name__)
_LABELS = (("sse","SSE"), ("rmse","RMSE"), ("mae","MAE"), ("mse","MSE"),
           ("pearson_r","R"), ("r2","R²"), ("adjusted_r2","score_adj"),
           ("mape","MAPE (%)"), ("bias","score_bias"), ("max_abs_error","score_max"),
           ("weighted_sse","weighted_sse_out"), ("mape_n","mape_count"), ("dof","score_dof"),
           ("regression_df","regression_df"), ("residual_se","residual_se"),
           ("f_statistic","f_statistic"), ("f_probability","f_probability"), ("scale","scale_factor"))
_HEADS = re.compile(r"^\s*(?:let|fit|solve|minimize|maximize|require|show|flow|observe|initial|boundary|"
                    r"定义|拟合|求解|最小化|最大化|约束|显示|微分|观测|初态|边界)(?=\s|$)", re.I)
_NAME = re.compile(r"(?<![\w.])(?:[^\W\d]\w*|_\w+)(?:\[\s*\d+(?:\s*,\s*\d+)*\s*\])?(?!\w)")


def metrics_lines(values, translate):
    for key, label in _LABELS:
        yield (translate(label) if label.isascii() and label.islower() else label), values.get(key)


def _formulas(source):
    result, nesting = [], 0
    for raw in source.splitlines():
        line = raw.partition("#")[0].strip()
        if not line:
            continue
        if nesting or _HEADS.match(line):
            result.append(line)
            nesting += line.count("[")+line.count("(")-line.count("]")-line.count(")")
            nesting = max(0, nesting)
    return "\n".join(result)


def _substitute(source, row):
    point = row.get("point")
    if not point or not source:
        return ""
    bindings = dict(zip(row.get("parameter_names", ()), point.get("parameters", ()), strict=True))
    if not bindings:
        return ""
    def replace(match):
        key = re.sub(r"\s", "", match.group())
        return "("+format(bindings[key], ".16g")+")" if key in bindings else match.group()
    text = _NAME.sub(replace, source)
    return text if text != source else ""


def variable_notes(source):
    """Retain the author's explanation beside each declared name, never comments in Python."""
    from .language.editor import _scan
    from .prediction_editor import masked_source
    if "#" not in source:
        return {}
    notes = {}
    text = masked_source(source) if "```" in source else source
    for line in text.splitlines():
        if "#" not in line or line.lstrip().startswith("#"):
            continue
        tokens = list(_scan(line,0,len(line)))
        if len(tokens)<3 or tokens[-1].kind!="comment":
            continue
        comment = tokens[-1].raw[1:].strip()
        head = tokens[0].word
        if not comment:
            continue
        i = 2 if head in ("group","row") else 1
        if head not in ("group","row","binary","choice","real","integer","whole",
                         "given","let","readout","permutation"):
            continue
        while i<len(tokens) and tokens[i].kind=="id":
            notes[tokens[i].raw] = comment
            i+=1
            if i>=len(tokens) or tokens[i].kind!=",":
                break
            i+=1
    return notes


def decorated(result, payload, times):
    if not result:
        return None
    started = perf_counter()
    source = (payload or {}).get("source","")
    try:
        blocks = book_blocks(source) if (payload or {}).get("mode","script") == "script" else ((1,source),)
    except Diagnostic:
        blocks = ()
    rows=[]
    for original in result.get("blocks", ()):
        row=original.copy()
        i=row["index"]
        if 0 < i <= len(blocks):
            text = blocks[i-1][1]
            if notes := variable_notes(text):
                row["variable_notes"] = notes
            row["model_text"] = _formulas(text) or (text if len(text) <= 1024 else "")
            row["estimated_text"] = _substitute(row["model_text"],row)
        if i in times:
            row["elapsed_seconds"] = times[i]
        rows.append(row)
    log.debug("display attached rows=%d elapsed=%.5f",len(rows),perf_counter()-started)
    return dict(result,blocks=rows)


def score_records(row, t):
    """Yield table name, response and metrics without combining independently scaled errors."""
    if row.get("fit_summary"):
        yield (0,t("all_table_total"),"",row["fit_summary"])
    for table in row.get("plot_tables", ()):
        yield (table["index"],table.get("name") or "", "",table["metrics"])
        for column in table["responses"]:
            yield (table["index"],table.get("name") or "",column["column"],column["metrics"])


def observations(row):
    for tab in row.get("plot_tables", ()):
        for i, number in enumerate(tab["row_numbers"]):
            for response in tab["responses"]:
                yield (tab["index"],tab.get("name") or "",tab.get("source") or "",
                       number,response["column"],response["observed"][i],response["predictions"][i],
                       response["residuals"][i],response["weights"][i],response["active"][i])


def solution_rows(blocks, unique=False):
    for row in blocks:
        found = []
        for point in row.get("roots") or [row.get("point")]:
            if point is None or not point.get("feasible"):
                continue
            vector=point["parameters"]
            if unique and any(len(prev)==len(vector) and all(isclose(a,b,rel_tol=1e-10,abs_tol=1e-12)
                                                          for a,b in zip(prev,vector)) for prev in found):
                continue
            found.append(vector)
            for label,v in zip(row["parameter_names"],vector,strict=True):
                yield (row["index"],len(found),label,v)
