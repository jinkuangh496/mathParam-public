"""Deterministic parameter scans. A single host ledger accounts for all scenarios."""
from dataclasses import replace
from itertools import product
from math import prod
from time import perf_counter

from .logging_api import get_logger
from .model import Diagnostic

log = get_logger(__name__)


def prepare_scan(model, plan, automatic):
    count = prod(len(values) for _, values in model.sweeps)
    if not 1 <= count <= 10_000:
        raise Diagnostic("E053", detail="sweep")
    cells = len(model.expanded_parameters) + model.response_cells*8 + plan.get("readout_width", 0)
    cells += sum(len(t.rows)*len(t.columns) + 25*(1+len(t.fits)) for t in model.data_blocks)
    cells += plan.get("samples", 0)*len(plan.get("states", ()))
    cells += len(model.equations)*4 + 2*len(model.constraints) + 1
    if cells*count > 2_000_000:
        raise Diagnostic("E053", detail="sweep_storage")
    each = 1 if plan["algorithm"] == "direct" else plan["max_fe"]
    plan.update(scan_count=count, scan_axes=model.sweeps, per_case=each)
    if automatic:
        plan["max_fe"] = count*each


def run_scan(prepared, budget, progress, trace):
    from .execution import execute

    started = perf_counter()
    m, plan = prepared.model, prepared.plan
    start = budget.used
    calls, rhs = budget.analysis.used, budget.analysis.rhs.used
    cap = min(budget.remaining, plan["max_fe"])
    if trace:
        width = len(m.expanded_parameters)+2*m.response_cells+len(m.equations)+1
        if width*cap > 500000:
            raise Diagnostic("E053", detail="trace")
    records, traces = [], []
    status = "completed"
    valid = hits = invalid = rejected = 0
    first_error = None
    axes = [name for name, _ in m.sweeps]
    log.info("scan start count=%d cap=%d", plan["scan_count"], cap)
    for index, values in enumerate(product(*(v for _,v in m.sweeps)), 1):
        offset = budget.used-start
        if offset >= cap:
            status = "limit"
            break
        if budget.cancel is not None and budget.cancel.is_set():
            status = "cancelled"
            break
        assignment = dict(zip(axes, values, strict=True))
        constants = tuple((k, replace(expr,value=assignment[k]) if k in assignment else expr)
                          for k,expr in m.definitions)
        sample = replace(m, definitions=constants, sweeps=())
        # Rebind expressions to the exact constants, never rewrite or execute user text.
        from .evaluation import Evaluator
        from .solvers.oscillatory import prepare_oscillatory
        method = prepared.method
        if method.oscillation is not None:
            method = replace(method, oscillation=prepare_oscillatory(sample))
        case_plan = {k:v for k,v in plan.items() if k not in ("scan_axes", "scan_count","per_case")}
        case_plan["max_fe"] = min(plan["per_case"], cap-offset)
        case = replace(prepared, model=sample, plan=case_plan, method=method,
                       evaluator=Evaluator(sample, oscillation=method.oscillation))
        if getattr(progress,"begin_case",None):
            progress.begin_case(index)
        hook = None if progress is None else lambda used,p: progress(offset+used,p)
        result = execute(case,budget,hook,trace=trace)
        row = dict(index=index, values=assignment, max_fe=case_plan["max_fe"], **{
            k:result[k] for k in ("fe","status","reason","point","best_candidate","diagnostic","roots",
                                   "proven","analysis_count","rhs_count","stages","backend",
                                   "invalid_evaluations","numeric_rejections","first_numeric_error","best_feasible",
                                   "fit_summary","plot_tables","plot_spec","fast_fit","polish","selection_stats") if k in result})
        records.append(row)
        hits += result.get("cache_hits",0)
        invalid += result.get("invalid_evaluations", 0)
        rejected += result.get("numeric_rejections", 0)
        first_error = first_error or result.get("first_numeric_error")
        valid += result["feasible_evaluations"]
        if trace:
            traces.extend(dict(r,scan=index) for r in result.get("trace",()))
        if row["status"] in ("rhs_limit","analysis_limit","cancelled"):
            status = row["status"]
            break
        if row["status"] != "completed":
            status = "partial"
    if status == "partial" and not any(r["status"]=="completed" for r in records):
        status = "limit" if records and all(r["status"]=="limit" for r in records) else "failed"
    answer = dict(status=status,reason=status,fe=budget.used-start,point=None,best_candidate=None,
                  best_feasible=None,proven=False,roots=[],nfev=None,njev=None,scipy_status=None,
                  analysis_count=budget.analysis.used-calls,rhs_count=budget.analysis.rhs.used-rhs,
                  analysis=[],feasible_evaluations=valid,cache_hits=hits,scan=records)
    if invalid:
        answer["invalid_evaluations"] = invalid
    if rejected:
        answer.update(numeric_rejections=rejected, first_numeric_error=first_error.copy())
    if trace:
        answer["trace"] = traces
    log.info("scan finished status=%s records=%d fe=%d elapsed=%.4f", status,len(records),
             answer["fe"],perf_counter()-started)
    return answer
