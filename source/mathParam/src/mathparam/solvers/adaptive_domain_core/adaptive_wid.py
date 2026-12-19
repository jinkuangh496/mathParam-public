"""Quality-first adaptive DE with balanced scale coverage after stagnation.

Use minimize for deterministic bounded scalar functions, minimize_typed
for integer, binary, mixed, constrained or residual models. Needs NumPy.
"""
from __future__ import annotations
import numpy as np

if __package__:
    from . import adaptive_de as prior
else:
    import adaptive_de as prior

wide=prior.wide
w=wide.w
minimize_typed=prior.minimize_typed


def _eligible(info):
    """Use contrast when other structure probes did not locate a search region."""
    groups=info.get("groups",())
    shape=info.get("structural",{})
    return (len(groups)==1 and 4<=len(groups[0])<=64
            and shape.get("signal")=="none" and shape.get("frequency")==0)


def _cycle(seed):
    """Give all six directional filters and the orthogonal star one turn per cycle."""
    rng=np.random.default_rng(seed)
    jump=getattr(rng.bit_generator,"jumped",None)
    if jump is not None:
        rng=np.random.Generator(jump(17))
    while True:
        order=rng.permutation(7)
        seeds=rng.integers(2**62,size=7)
        for i in order:
            yield int(i),int(seeds[i])


def _continue(result, objective, bounds, *, seed, batch, cancel, target, on_generation):
    if (result.termination!="stagnation" or result.x is None
            or not _eligible(result.details)):
        return result
    check=wide._Check(objective,bounds,batch,result.x,target,cancel)
    limit=result.details["patience"]
    reason="stagnation"
    episodes=[]
    variants=[]
    stale=0
    try:
        check.phase="recheck"
        if check(check.start[None])[0]!=result.fun:
            raise ValueError("inconsistent objective value on recheck")
        for variant,stream in _cycle(seed):
            before=check.best
            check.reset()
            w._scout(check,np.random.default_rng(stream),variant,star=variant==6)
            if check.best<before:
                # Intermediate contrast probes are valid candidates too.
                check.local_z,check.local_best=check.z,check.best
                w._trust(check)
                wide._fine(check)
            stale=0 if check.best<before else stale+1
            episodes.append((check.n,check.best,stale))
            variants.append(variant)
            if on_generation is not None:
                on_generation(dict(stage="contrast",phase="balance",variant=variant,
                         generation=result.generations+len(episodes),stale=stale,
                         fe=result.nfev+check.n,fun=check.best))
            if stale>limit:
                break
    except w._End as stop:
        reason=str(stop)
    better=check.best<result.fun
    total=result.nfev+check.n
    fees=result.details["fe_by_stage"].copy()
    for name,cost in check.fes.items():
        fees[name]=fees.get(name,0)+cost
    if total!=sum(fees.values()):
        raise RuntimeError("inconsistent scale-coverage evaluation count")
    value=min(result.fun,check.best)
    phase=dict(name="balance",fe=check.n,generations=len(episodes),termination=reason,
               fun=value,detail=dict(variants=variants,episodes=episodes,fe_by_stage=check.fes,
               de_generations=check.de_steps,covariance_generations=check.cma_steps,
               contrast_generations=check.contrast_steps,final_stale=stale))
    info=dict(result.details,mode="adaptive_wid",phases=[*result.details["phases"],phase],
              best_at=result.nfev+check.at if better else result.details["best_at"],
              de_generations=result.details["de_generations"]+check.de_steps,
              covariance_generations=result.details["covariance_generations"]+check.cma_steps,
              final_stale=stale,fe_by_stage=fees)
    return w.Result(check.x.copy() if better else result.x.copy(), value,total,
                    result.local_evaluations+check.n-check.fes["de"],
                    result.generations+len(episodes),reason,result.invalid+check.invalid,info)


def minimize(objective,bounds,*,seed=None,x0=None,batch=None,patience=20,
             policy="adaptive",exploration=.30,discount=.90,beta=6.,cost_exponent=0.,
             on_decision=None,on_generation=None,cancel=None,target=None):
    """Minimize a scalar on finite real intervals without a total FE cap.

    First run the full adaptive_de search. If the active variables form a
    single block of size 4..64 and neither a useful subspace nor an active
    high-frequency region was found, try the seven contrast configurations
    in successive random permutations. An actual improvement resets the
    stagnation count. The cost of every physical point is included in nfev.
    """
    result=prior.minimize(objective,bounds,seed=seed,x0=x0,batch=batch,patience=patience,
                 policy=policy,exploration=exploration,discount=discount,beta=beta,
                 cost_exponent=cost_exponent,on_decision=on_decision,
                 on_generation=on_generation,cancel=cancel,target=target)
    return _continue(result,objective,bounds,seed=seed,batch=batch,cancel=cancel,
                     target=target,on_generation=on_generation)
