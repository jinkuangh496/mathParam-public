"""Typed portfolio, conditional solves, and equality-guided integer moves."""
from __future__ import annotations
import itertools
import numpy as np

if __package__:
    from . import mixed_quality as mq
else:
    import mixed_quality as mq

mp = mq.mp


def _tables(book, point, rng):
    """Build two small tables of measured changes in the equality residuals."""
    box = book.box
    h = point.h
    if not len(h):
        return None
    sides = [[],[]]
    sizes = [1,1]
    for j in rng.permutation(box.integer):
        width = int(box.width[j])
        current = int(round(point.z[j]*width))
        options = list(range(width+1)) if width<=15 else sorted(set(
            [0,width]+[current+i for i in range(-2,3) if 0<=current+i<=width]))
        side = int(sizes[1] < sizes[0])
        if sizes[side]*len(options)>1024:
            continue
        effects = []
        for k in options:
            if k == current:
                effects.append(np.zeros_like(h))
                continue
            z = point.z.copy()
            z[j] = k/width
            sample = book(z,local=True)
            if not sample.valid:
                return None
            effects.append(sample.h-h)
        sides[side].append((j,np.array(options)/width,np.array(effects)))
        sizes[side] *= len(options)
    if not all(sides):
        return None

    def compose(terms):
        indices = np.array(list(itertools.product(*(range(len(x)) for j,x,d in terms))))
        z = np.tile(point.z,(len(indices),1))
        change = np.zeros((len(indices),len(h)))
        for i,(j,positions,responses) in enumerate(terms):
            z[:,j] = positions[indices[:,i]]
            change += responses[indices[:,i]]
        return z,change
    return compose(sides[0]),compose(sides[1])


def _combine(book, point, rng):
    """Suggest complementary half assignments. Never predict feasibility."""
    book.phase = "balance_fit"
    tables = _tables(book,point,rng)
    if tables is None:
        return 0
    (x,A),(y,B) = tables
    if not (np.isfinite(A).all() and np.isfinite(B).all()):
        return 0
    scale = np.maximum(1.,np.max(np.abs(np.vstack((A,B,point.h))),axis=0))
    tol = book.tol+1.e-10*scale
    if np.all(np.ptp(A,axis=0)+np.ptp(B,axis=0) <= tol):
        return 0
    # Reject a clearly nonlinear response model, while retaining its paid probes.
    for a,b in rng.integers(0,[len(x),len(y)],size=(6,2)):
        z = np.where(x[a] != point.z,x[a],y[b])
        sample = book(z,local=True)
        estimate = point.h+A[a]+B[b]
        if not sample.valid or np.any(np.abs(estimate-sample.h)>tol):
            return 0
    # A 1-D projection and sorted range lookups avoid a dense 3-D Cartesian tensor.
    normal = rng.normal(size=len(scale))/scale
    radius = abs(normal)@tol
    values = B@normal
    order = np.argsort(values,kind="stable")
    values = values[order]
    wanted = -(point.h+A)@normal
    lo = np.searchsorted(values,wanted-radius,side="left")
    hi = np.searchsorted(values,wanted+radius,side="right")
    pairs = []
    for i,(a,b) in enumerate(zip(lo,hi,strict=True)):
        js = order[a:b]
        match = np.all(abs(point.h+A[i]+B[js])<=tol,axis=1)
        if np.any(match):
            js = js[match]
            pairs.append(np.column_stack((np.full(len(js),i),js)))
    if not pairs:
        return 0
    pairs = np.vstack(pairs)
    if len(pairs)>16384:
        pairs = pairs[rng.choice(len(pairs),size=16384,replace=False)]
    book.phase = "balance_check"
    for a,b in pairs:
        z = np.where(x[a] != point.z,x[a],y[b])
        if not np.array_equal(z,point.z):
            book(z,local=True)
    return len(pairs)


def minimize(objective, bounds, *, integrality=None, binary=None, x0=None,
             constraint_tolerance=1.e-7, patience=20, seed=None, population_size=None,
             policy="adaptive", exploration=.24, discount=.9, beta=6.,
             enumeration_threshold=4096, target=None, cancel=None, history=False,
             least_squares=False, on_generation=None, on_decision=None):
    """One extra equality search for pure integer or binary problems.

    Applies only when the typed search has stopped normally, with active
    equalities and an incompletely visited finite domain. Every new candidate
    is scored by the original callback. The table is not an optimality proof.
    """
    settings = dict(integrality=integrality,binary=binary,constraint_tolerance=constraint_tolerance,
                    patience=patience,population_size=population_size,policy=policy,
                    exploration=exploration,discount=discount,beta=beta,
                    enumeration_threshold=enumeration_threshold,target=target,
                    cancel=cancel,history=history,least_squares=least_squares)
    initial = mq.minimize(objective,bounds,seed=seed,x0=x0,on_decision=on_decision,
                          on_generation=on_generation,**settings)
    if (initial.termination!="stagnation" or initial.x is None or not initial.equalities
            or initial.details["finite_domain_size"] is None
            or initial.details["all_points_visited"]):
        return initial
    rng = np.random.default_rng(seed)
    jump = getattr(rng.bit_generator,"jumped",None)
    if jump is not None:
        rng = np.random.Generator(jump(2))
    box = mq.core._Box(bounds,integrality,binary,x0)
    book = mp._Book(box,objective,float(constraint_tolerance),target,cancel,history,least_squares)
    incumbent = mq._incumbent(box,initial,float(constraint_tolerance))
    book.best = incumbent
    book.shape = len(incumbent.g),len(incumbent.h),0
    outcome = "balance_check"
    proposed = 0
    try:
        proposed = _combine(book,incumbent,rng)
    except mq.core._Stop as stop:
        outcome = str(stop)
    better = book.best.key < incumbent.key
    scan = book.result(outcome)
    paid = initial.nfev+book.fe
    phases = list(initial.details["phases"])
    phases.append(dict(stage="equalities",nfev=book.fe,generation=0,
                       termination=outcome,fun=scan.fun,feasible=scan.feasible))
    if on_generation is not None:
        on_generation(dict(stage="equalities",phase=len(phases),generation=initial.generations,
                           fe=paid, fun=scan.fun, feasible=scan.feasible,
                           max_violation=scan.max_violation,invalid=initial.invalid+book.invalid,
                           cache_hits=initial.cache_hits+book.hits,selected=None,
                           stale=0 if better else initial.details["final_stale"]))

    def shifted(callback):
        if callback is None:
            return None
        offset = len(phases)
        def forward(event):
            message = dict(event,phase=offset+event["phase"],fe=paid+event["fe"],
                           generation=initial.generations+event["generation"],
                           invalid=initial.invalid+book.invalid+event["invalid"],
                           cache_hits=initial.cache_hits+book.hits+event["cache_hits"])
            if "round" in message:
                message["round"] += initial.generations
            callback(message)
        return forward
    chosen = scan if better else initial
    reason = initial.termination if outcome=="balance_check" else outcome
    stale = 0 if better else initial.details["final_stale"]
    last = None
    at = initial.nfev+book.best_at if better else initial.details["best_at"]
    if better and outcome=="balance_check":
        last = mq.minimize(objective,bounds,seed=int(rng.integers(1<<62)),x0=scan.x,
                           on_generation=shifted(on_generation),
                           on_decision=shifted(on_decision),**settings)
        phases.extend(last.details["phases"])
        reason,stale = last.termination,last.details["final_stale"]
        if last.x is not None:
            after = mq._incumbent(box,last,float(constraint_tolerance))
            if after.key > book.best.key:
                raise RuntimeError("objective changed at restart")
            if after.key < book.best.key:
                chosen,at = last,paid+last.details["best_at"]
    stages = [initial,scan]+([last] if last else [])
    charges = dict(initial.details["fe_by_stage"])
    for record in [book.charges]+([last.details["fe_by_stage"]] if last else []):
        for name,count in record.items():
            charges[name] = charges.get(name,0)+count
    total = sum(r.nfev for r in stages)
    if total != sum(charges.values()):
        raise RuntimeError("inconsistent typed accounting")
    extra = ((initial.nfev+n,f,v) for n,f,v in scan.history)
    tape = initial.history+tuple(extra)
    if last:
        tape += tuple((paid+n,f,v) for n,f,v in last.history[1:])
    operators = {key:dict(info) for key,info in initial.details["operators"].items()}
    if last:
        for name,item in last.details["operators"].items():
            row = operators.setdefault(name,dict(selected=0,records=0,fe=0))
            for k in ("selected","records","fe"):
                row[k] += item[k]
            row["p_last"] = item["p_last"]
    info = dict(initial.details,phases=phases,fe_by_stage=charges,final_stale=stale,
                policy_runs=initial.details["policy_runs"]+(last.details["policy_runs"] if last else 0),
                operators=operators,best_at=at,equality_candidates=proposed,
                equality_improved=bool(better))
    if last and last.details["all_points_visited"]:
        info.update(all_points_visited=True,complete_finite_check=last.details["complete_finite_check"])
    params = vars(chosen).copy()
    params.update(nfev=total,termination=reason,history=tape,details=info,
                  restarts=sum(r.restarts for r in stages)+int(last is not None))
    for key in ("generations","local_evaluations","invalid","cache_hits"):
        params[key] = sum(getattr(r,key) for r in stages)
    return mp.Result(**params)
