"""Public adaptive differential evolution, for real boxes and typed models.

Use minimize for continuous bounded scalar objectives. Use minimize_typed
when there are integer flags, binary flags, residuals or constraints.
"""
from __future__ import annotations
from collections import Counter
import math
import numpy as np

if __package__:
    from . import adaptive_solver as blocks
    from . import ridge_search as ridge
else:
    import adaptive_solver as blocks
    import ridge_search as ridge

wide = blocks.wide
space = wide.space
minimize_typed = blocks.minimize_typed


def _majority(frames, d, prior_dimension):
    """A weak but reproducible direction may be missing on a few planes."""
    sizes = Counter(len(rows) for _,rows in frames)
    if len(sizes)<2:
        return None
    rank, votes = sizes.most_common(1)[0]
    if votes < 3 or 2*votes <= len(frames):
        return None
    shared = [(x,Q) for x,Q in frames if len(Q)==rank]
    new = space._intersect(shared,d,1.e-5)
    if new is None or len(new[1])<=prior_dimension:
        return None
    return new


def _confirm(book,previous):
    """Check agreement of separate tangent estimates, without user labels."""
    book.phase = "agreement"
    frames = []
    seen = []
    for axis,x,jump in space._discontinuities(book):
        normal = space._plane(book,x,axis,jump)
        if normal is None:
            continue
        if any(abs(normal@v)>.99999 and abs((x-a)@normal)<1.e-5 for a,v in seen):
            continue
        seen.append((x,normal))
        Q = space._tangent_frame(book,x,normal)
        if Q is not None:
            frames.append((x,Q))
        if len(frames)>=5 or len(seen)>=8:
            break
    return _majority(frames,book.d,previous),[len(Q)-1 for _,Q in frames]


def _verify_region(book,center,basis,rng):
    """One independent DE sweep in the expanded subspace and a full-box check."""
    def raw(z):
        return book(np.clip(center+3.2*(z-.5)@basis,0.,1.))
    sub = wide.w._Book(sum,[(0.,1.)]*len(basis),raw,None,None,None,None)
    book.phase = "projected_de"
    wide.w._sweep(sub,rng,35,[],0,shape=float(rng.choice((.85,1.25,1.8))))
    book.de_steps += sub.de_steps
    book.phase = "projection"
    wide.w._trust(sub)
    book.local_z,book.local_best = book.z,book.best
    frame = ridge._basis(book,rng,book.local_z)
    if frame is not None:
        for h in 2.**(-np.arange(17.,50.,2.)):
            for _ in range(2):
                before = book.local_best
                ridge._radial_step(book,h,frame)
                if book.local_best>=before:
                    break
                new = ridge._basis(book,rng,book.local_z)
                if new is not None:
                    frame = new
    wide._fine(book)


def _continue(result, objective, bounds, *, seed, batch, target, cancel, on_generation):
    """Final rank agreement check. The block and jump cases are disjoint."""
    if (result.termination!="stagnation" or result.x is None or
            result.details.get("structural",{}).get("signal")!="jump"):
        return result
    check = wide._Check(objective,bounds,batch,result.x,target,cancel)
    check.fes.update(agreement=0,projected_de=0,projection=0)
    patience = result.details["patience"]
    old = result.details["structural"]["dimension"]
    stable = result.details["final_stale"]
    estimates = []
    episodes = []
    reason = "stagnation"
    rng = np.random.default_rng(seed)
    jump = getattr(rng.bit_generator,"jumped",None)
    if jump is not None:
        rng = np.random.Generator(jump(11))
    dimension = None
    start_fe, start_value = 0, result.fun
    try:
        check.phase = "recheck"
        if check(check.start[None])[0]!=result.fun:
            raise ValueError("inconsistent objective value on recheck")
        alt,estimates = _confirm(check,old)
        if alt is not None:
            center,basis = alt
            dimension = len(basis)
            space._projected(check,center,basis,rng)
        start_fe,start_value = check.n,check.best
        if alt is not None or check.best<result.fun:
            # The incumbent is the baseline for this new search, including
            # any real improvement made during the initial diagnostics.
            stable = 0
            while stable <= patience:
                before = check.best
                if alt is not None:
                    if stable > 0 and stable%8==0:
                        space._projected(check,center,basis,rng)
                    _verify_region(check,center,basis,rng)
                else:
                    check.reset()
                    wide.w._sweep(check,rng,max(40,2*check.d),[],0)
                    wide.w._trust(check)
                    wide._fine(check)
                stable = 0 if check.best<before else stable+1
                episodes.append((check.n,check.best,stable))
                if on_generation is not None:
                    on_generation(dict(stage="agreement",phase="agreement",
                        generation=result.generations+len(episodes),
                        fe=result.nfev+check.n,stale=stable,fun=check.best))
    except wide.w._End as signal:
        reason = str(signal)
    improved = check.best < result.fun
    fees = result.details["fe_by_stage"].copy()
    for name,value in check.fes.items():
        fees[name] = fees.get(name,0)+value
    total = result.nfev+check.n
    if total!=sum(fees.values()):
        raise RuntimeError("inconsistent rank-check fees")
    if not episodes and on_generation is not None:
        on_generation(dict(stage="agreement",phase="agreement",generation=result.generations,
                           fe=total,stale=stable,fun=min(check.best,result.fun)))
    tail = dict(name="agreement",fe=check.n,generations=len(episodes),termination=reason,
                fun=check.best if math.isfinite(check.best) else None,
                detail=dict(episodes=episodes,start_fe=start_fe,start_value=start_value,
                            fe_by_stage=check.fes,de_generations=check.de_steps,
                            covariance_generations=check.cma_steps,final_stale=stable))
    info = dict(result.details,mode="adaptive_de",phases=[*result.details["phases"],tail],
                best_at=result.nfev+check.at if improved else result.details["best_at"],
                de_generations=result.details["de_generations"]+check.de_steps,
                covariance_generations=result.details["covariance_generations"]+check.cma_steps,
                final_stale=stable,fe_by_stage=fees)
    info["structural"] = dict(result.details["structural"],measured_ranks=estimates,
                              alternative_dimension=dimension)
    return wide.w.Result(check.x.copy() if improved else result.x.copy(),
            min(check.best,result.fun),total,
            result.local_evaluations+check.n-check.fes["projected_de"]-check.fes["de"],
            result.generations+len(episodes),reason,result.invalid+check.invalid,info)


def minimize(objective, bounds, *, seed=None, x0=None, batch=None, patience=20,
             policy="adaptive", exploration=.30, discount=.90, beta=6.,
             cost_exponent=0., on_decision=None, on_generation=None,
             cancel=None, target=None):
    """Minimize on finite real intervals. There is no total FE cap.

    Every run begins with the same adaptive two-population search. After
    stagnation use measured interaction and jump information for additional
    checks. No reference value or problem class is needed. Optional target
    and cancellation are application-level stops. The result contains the
    best point actually evaluated; nfev counts all scored rows.
    """
    result = blocks.minimize(objective,bounds,seed=seed,x0=x0,batch=batch,patience=patience,
               policy=policy,exploration=exploration,discount=discount,beta=beta,
               cost_exponent=cost_exponent,on_decision=on_decision,on_generation=on_generation,
               cancel=cancel,target=target)
    return _continue(result,objective,bounds,seed=seed,batch=batch,target=target,
                     cancel=cancel,on_generation=on_generation)
