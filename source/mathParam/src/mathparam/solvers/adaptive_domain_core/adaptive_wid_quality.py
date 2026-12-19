"""Quality-first adaptive_wid with a second, dimension-dependent subspace test.

Public API: minimize and minimize_typed. Requires only NumPy and the supplied
modules. No evaluation ceiling, benchmark data, reference value or model ID.
"""
from __future__ import annotations
import math
import numpy as np

if __package__:
    from . import adaptive_wid as primary
else:
    import adaptive_wid as primary

wide=primary.wide
w=wide.w
geometry=wide.space
minimize_typed=primary.minimize_typed


def _rank(d):
    """Retain the dimension already used to estimate full local frames."""
    return max(2,math.ceil(.30*d))


def _eligible(info):
    if not primary._eligible(info):
        return False
    d=len(info["groups"][0])
    return 10<=d<=36 and _rank(d)>min(3,d//3)


def _recover(book,rng,errors):
    """Retry a screen at the full model rank, then test it off-centre."""
    book.phase="cubic"
    frames=[]
    for i in range(6):
        center=(np.full(book.d,.5) if i==0 else .5+rng.uniform(-.1,.1,book.d))
        tensor=geometry._third(book,center)
        fit=None if tensor is None else geometry._fit(tensor,_rank(book.d),rng,starts=5)
        value=float(fit[0]) if fit is not None and math.isfinite(fit[0]) else None
        errors.append(value)
        if i==0 and (value is None or value>5.e-5):
            return None
        if value is not None and value<.002:
            frames.append((center,fit[1]))
    if len(frames)<3:
        return None
    return geometry._intersect(frames,book.d,.002)


def _continue(result,objective,bounds,*,seed,batch,cancel,target,on_generation):
    if result.termination!="stagnation" or result.x is None or not _eligible(result.details):
        return result
    check=wide._Check(objective,bounds,batch,result.x,target,cancel)
    check.fes.update(projected_de=0,projection=0)
    rng=np.random.default_rng(seed)
    jump=getattr(rng.bit_generator,"jumped",None)
    if jump is not None:
        rng=np.random.Generator(jump(23))
    limit=result.details["patience"]
    errors,episodes=[],[]
    basis=None
    dimension=None
    stale=result.details["final_stale"]
    reason="stagnation"
    opening_fe,opening_value=0,result.fun
    try:
        check.phase="recheck"
        if check(check.start[None])[0]!=result.fun:
            raise ValueError("inconsistent objective value on recheck")
        estimate=_recover(check,rng,errors)
        if estimate is not None:
            center,basis=estimate
            dimension=len(basis)
            check.phase="subspace"
            geometry._projected(check,center,basis,rng)
            wide._fine(check)
        opening_fe,opening_value=check.n,check.best
        if check.best<result.fun:
            # A diagnostic improvement reopens the search. A zero-dimensional
            # intersection is just one point; verify it in the full box.
            stale=0
            while stale<=limit:
                before=check.best
                if dimension:
                    primary.prior._verify_region(check,center,basis,rng)
                else:
                    check.reset()
                    w._sweep(check,rng,max(40,2*check.d),[],0)
                    w._trust(check)
                    wide._fine(check)
                stale=0 if check.best<before else stale+1
                episodes.append((check.n,check.best,stale))
                if on_generation is not None:
                    on_generation(dict(stage="subspace",phase="rank",
                         generation=result.generations+len(episodes),stale=stale,
                         fe=result.nfev+check.n,fun=check.best))
    except w._End as stop:
        reason=str(stop)
    total=result.nfev+check.n
    fees=result.details["fe_by_stage"].copy()
    for name,cost in check.fes.items():
        fees[name]=fees.get(name,0)+cost
    if total!=sum(fees.values()):
        raise RuntimeError("inconsistent subspace evaluation count")
    better=check.best<result.fun
    value=min(result.fun,check.best)
    if not episodes and on_generation is not None:
        on_generation(dict(stage="subspace",phase="rank",generation=result.generations,
                           fe=total,stale=stale,fun=value))
    tail=dict(name="rank",fe=check.n,generations=len(episodes),termination=reason,fun=value,
              detail=dict(active_rank=_rank(check.d),residuals=errors,dimension=dimension,
                start_fe=opening_fe,start_value=opening_value,episodes=episodes,
                fe_by_stage=check.fes,de_generations=check.de_steps,
                covariance_generations=check.cma_steps,final_stale=stale))
    info=dict(result.details,mode="adaptive_wid_quality",phases=[*result.details["phases"],tail],
              best_at=result.nfev+check.at if better else result.details["best_at"],
              de_generations=result.details["de_generations"]+check.de_steps,
              covariance_generations=result.details["covariance_generations"]+check.cma_steps,
              final_stale=stale,fe_by_stage=fees)
    return w.Result(check.x.copy() if better else result.x.copy(),value,total,
                    result.local_evaluations+check.n-check.fes["projected_de"]-check.fes["de"],
                    result.generations+len(episodes),reason,result.invalid+check.invalid,info)


def minimize(objective,bounds,*,seed=None,x0=None,batch=None,patience=20,
             policy="adaptive",exploration=.30,discount=.90,beta=6.,cost_exponent=0.,
             on_decision=None,on_generation=None,cancel=None,target=None):
    """Return the lowest observed value on a finite, continuous box.

    The optional batch callback evaluates each matrix row as a point in
    physical coordinates. With target omitted the adaptive search stops
    after patience+1 consecutive unimproved rounds; additional diagnostics
    which lower the real objective require a fresh stagnation check.
    """
    result=primary.minimize(objective,bounds,seed=seed,x0=x0,batch=batch,patience=patience,
                policy=policy,exploration=exploration,discount=discount,beta=beta,
                cost_exponent=cost_exponent,on_decision=on_decision,
                on_generation=on_generation,cancel=cancel,target=target)
    return _continue(result,objective,bounds,seed=seed,batch=batch,cancel=cancel,
                     target=target,on_generation=on_generation)
