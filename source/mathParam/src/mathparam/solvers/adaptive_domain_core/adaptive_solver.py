"""Quality-first public entry point with a final conditional block search.

The full-space adaptive run never restricts a variable to a guessed block.
If mixed differences suggest smaller interacting groups, separately evolve
them against the incumbent, always checking the original full objective.
"""
from __future__ import annotations

import numpy as np

if __package__:
    from . import wide
    from .regional_search import Section
else:
    import wide
    from regional_search import Section

w = wide.w
minimize_typed = wide.minimize_typed


def _refit(book, indices, rng, initial):
    """Refit a conditional block. Zero or inactive directions elsewhere
    must not make the within-block change-of-basis problem singular.
    """
    d = len(indices)
    book.local_z,book.local_best = book.z,book.best
    sub = Section(book,indices)
    book.phase = "block_local"
    if d==1:
        if initial:
            w._axis_search(sub,rng,np.eye(1))
            w._trust(sub)
        return
    w._field(sub,rng)
    w._trust(sub)
    w._micro(sub)
    # Fresh populations have their own local record. A good inherited point
    # should not suppress the evolution of a more distant alternative.
    for trial in range(3 if initial else 1):
        local = w._Book(sum,[(0.,1.)]*d,sub,None,None,None,None)
        book.phase = "block_de"
        shape = (1.,2.,.8)[trial] if initial else float(rng.choice((.7,1.,1.4)))
        w._sweep(local,rng,max(55,4*d),[],0,shape=shape)
        book.de_steps += local.de_steps
        if local.local_z is None:
            continue
        book.phase = "block_local"
        w._trust(local)
        w._axis_search(local,rng,np.eye(d))
        w._field(local,rng)
        book.phase = "block_covariance"
        sigma = (.031,.095,.006)[trial] if initial else 10.**rng.uniform(-3.,-.75)
        _,_,steps = w.covariance_search(local,rng,local.local_z,sigma,
                                        patience=max(60,5*d),track_offspring=True)
        book.cma_steps += steps
        book.phase = "block_local"
        w._trust(local)
        w._micro(local)


def _continue(result, objective, bounds, *, seed, batch, cancel, target, on_generation):
    if result.termination!="stagnation" or result.x is None:
        return result
    raw = result.details["groups"]
    eligible = [part for part in raw if 1 <= len(part) <= 16]
    if len(raw)<2 or not any(len(part)>1 for part in eligible):
        return result
    book = wide._Check(objective,bounds,batch,result.x,target,cancel)
    free = {int(j):i for i,j in enumerate(np.flatnonzero(book.free))}
    parts = [np.asarray([free[j] for j in part]) for part in eligible]
    book.fes.update(block_de=0,block_local=0,block_covariance=0)
    patience = result.details["patience"]
    rng = np.random.default_rng(seed)
    jump = getattr(rng.bit_generator,"jumped",None)
    if jump is not None:
        rng = np.random.Generator(jump(7))
    rounds = []
    reason = "stagnation"
    # A new search scale can need several attempts before the first gain.
    # The incoming paid point serves as the comparison baseline.
    stale = 0
    try:
        book.phase = "recheck"
        if book(book.start[None])[0] != result.fun:
            raise ValueError("inconsistent evaluation at incumbent")
        while True:
            start = book.best
            first = not rounds
            for i in rng.permutation(len(parts)):
                _refit(book,parts[i],rng,first)
            wide._fine(book)
            if book.best < start:
                stale = 0
            else:
                stale += 1
            rounds.append((book.n,book.best,stale))
            if on_generation is not None:
                on_generation(dict(stage="block",phase="block",
                    generation=result.generations+len(rounds),stale=stale,
                    fe=result.nfev+book.n,fun=book.best))
            if stale>patience:
                break
    except w._End as stop:
        reason = str(stop)
    changed = book.best < result.fun
    costs = result.details["fe_by_stage"].copy()
    for stage,n in book.fes.items():
        costs[stage] = costs.get(stage,0)+n
    phases = result.details["phases"] + [dict(name="blocks",fe=book.n,
        generations=len(rounds),termination=reason,fun=book.best if book.x is not None else None,
        detail=dict(episodes=rounds,fe_by_stage=book.fes,de_generations=book.de_steps,
                    covariance_generations=book.cma_steps,final_stale=stale))]
    info = dict(result.details,mode="adaptive_solver",phases=phases,fe_by_stage=costs,
                best_at=result.nfev+book.at if changed else result.details["best_at"],
                de_generations=result.details["de_generations"]+book.de_steps,
                covariance_generations=result.details["covariance_generations"]+book.cma_steps,
                final_stale=stale)
    info["structural"] = dict(result.details["structural"], conditional_blocks=len(parts))
    if sum(costs.values())!=result.nfev+book.n:
        raise RuntimeError("inconsistent accounting")
    return w.Result(book.x.copy() if changed else result.x.copy(),
                    book.best if changed else result.fun,result.nfev+book.n,
                    result.local_evaluations+book.n-book.fes["block_de"],
                    result.generations+len(rounds),reason,result.invalid+book.invalid,info)


def minimize(objective, bounds, *, seed=None, x0=None, batch=None, patience=20,
             policy="adaptive", exploration=.30, discount=.90, beta=6.,cost_exponent=0.,
             on_decision=None, on_generation=None, cancel=None, target=None):
    """Deterministic continuous box minimization. No global evaluation cap.

    For general constraints or discrete parameters use minimize_typed.
    Patience counts complete rounds, not individual trial batches. A strict
    improvement in the conditional verification reopens the search.
    """
    r = wide.minimize(objective,bounds,seed=seed,x0=x0,batch=batch,patience=patience,
                      policy=policy,exploration=exploration,discount=discount,beta=beta,
                      cost_exponent=cost_exponent,on_decision=on_decision,
                      on_generation=on_generation,cancel=cancel,target=target)
    return _continue(r,objective,bounds,seed=seed,batch=batch,cancel=cancel,
                     target=target,on_generation=on_generation)
