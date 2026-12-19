"""Public continuous quality solver with a structural check at stagnation.

Requires only NumPy and the files in this package. Use minimize_typed for
integer, binary, mixed or constrained objectives. Keep the two domains explicit.
"""
from __future__ import annotations

import math
import numpy as np

if __package__:
    from . import adaptive_wide_plus as adaptive
    from . import wide_quality as w
    from . import shape_search as shape
    from . import subspace_search as space
else:
    import adaptive_wide_plus as adaptive
    import wide_quality as w
    import shape_search as shape
    import subspace_search as space


def minimize_typed(objective, bounds, **options):
    """Typed search with feasible-first selection and conditional real refits."""
    if __package__:
        from .typed_solver import minimize as typed
    else:
        from typed_solver import minimize as typed
    return typed(objective, bounds, **options)


class _Check(w._Book):
    """A charged structural pass. Final resolution probes use physical floats."""
    def __init__(self, objective, bounds, batch, x0, target, cancel):
        super().__init__(objective,bounds,batch,x0,target,cancel,None)
        for key in ("recheck","symmetry","frequency","jump","cubic","subspace","physical"):
            self.fes[key] = 0

    def actual(self,points):
        """Evaluate already decoded points without a lossy unit-box round trip."""
        x = np.clip(points,self.lo,self.hi)
        if not np.isfinite(x).all():
            raise ValueError("nonfinite physical point")
        if self.batch is not None:
            self.check()
            y = np.asarray(self.batch(x.copy()))
            if y.shape != (len(x),) or np.iscomplexobj(y):
                raise ValueError("batch must return one real scalar per row")
            y = y.astype(float,copy=True)
            self.n += len(x)
            self.fes["physical"] += len(x)
            bad = ~np.isfinite(y)
            self.invalid += int(bad.sum())
            y[bad] = math.inf
            j = int(y.argmin())
            self.update(float(y[j]),x[j],(x[j,self.free]-self.low)/self.width,
                        self.n-len(x)+j+1)
            return y
        y = np.empty(len(x))
        for i, row in enumerate(x):
            self.check()
            self.n += 1
            self.fes["physical"] += 1
            try:
                raw = self.objective(row.copy())
                if not isinstance(raw,(int,float,np.floating,np.integer)):
                    raise TypeError("objective must return one real scalar")
                y[i] = float(raw)
            except ArithmeticError:
                y[i] = math.inf
            if not math.isfinite(y[i]):
                y[i] = math.inf
                self.invalid += 1
            self.update(float(y[i]),row,(row[self.free]-self.low)/self.width,self.n)
        return y


def _fine(book):
    """Test single and simultaneous last-bit moves, including a local cone fit."""
    d = book.d
    if not 1 <= d <= 64:
        return
    cols = np.flatnonzero(book.free)
    _, exp = np.frexp(book.width)
    offsets = np.ldexp(np.ones((d,1)), exp[:,None]-np.arange(18,77))
    ids = np.arange(d)
    for _ in range(12):
        x, before = book.x.copy(),book.best
        u = x[cols]
        with np.errstate(over="ignore",under="ignore"):
            moves = np.column_stack((u[:,None]+offsets,u[:,None]-offsets,
                                     np.nextafter(u,np.inf),np.nextafter(u,-np.inf)))
        moves = np.clip(moves,book.low[:,None],book.high[:,None])
        # Chunk the coordinate trials even when some columns are fixed.
        values = []
        for begin in range(0,d,8):
            part = ids[begin:begin+8]
            trial = np.tile(x,(len(part),moves.shape[1],1))
            trial[np.arange(len(part)),:,cols[part]] = moves[part]
            values.append(book.actual(trial.reshape(-1,len(x))).reshape(len(part),-1))
        values = np.vstack(values)
        k = offsets.shape[1]
        j = np.argmin(values,axis=1)
        combined = x.copy()
        combined[cols] = np.where(values[ids,j] < before,moves[ids,j],u)
        if not np.array_equal(combined,x):
            book.actual(combined[None])
        # For f ~ c + a ||x-x*|| the odd part estimates displacement
        # and the even change between h and h/2 estimates a*h.
        pos,neg = values[:,:k],values[:,k:2*k]
        with np.errstate(over="ignore",invalid="ignore",divide="ignore"):
            den = (pos[:,:-1]-pos[:,1:])+(neg[:,:-1]-neg[:,1:])
            displacement = (pos[:,:-1]-neg[:,:-1])/(2.*den)
        ok = (den>0.) & np.isfinite(displacement) & (abs(displacement)<=1.)
        change = offsets[:,:-1]*np.where(ok,displacement,0.)
        trials = np.tile(x,(k-1,1))
        with np.errstate(over="ignore"):
            trials[:,cols] = u-change.T
        valid = np.any(trials!=x,axis=1)
        if valid.any():
            book.actual(trials[valid])
        if book.best >= before:
            break


def _seeds(seed):
    # The initial run receives the user's exact seed. All subsequent streams
    # are private to this call and independent of each other's consumption.
    generator = np.random.default_rng(seed)
    jump = getattr(generator.bit_generator,"jumped",None)
    if jump is not None:
        generator = np.random.Generator(jump())
    return list(map(int,generator.integers(1<<62,size=4)))


def _merge(first, check, last, info, reason):
    result = first
    if check.x is not None and check.fun < result.fun:
        result = check
    if last is not None and last.x is not None and last.fun < result.fun:
        result = last
    fees = {}
    n = local = invalid = generations = steps = cma = at = 0
    records = []
    for name, stage in (("initial",first),("check",check),("restart",last)):
        if stage is None:
            continue
        if stage is result:
            at = n+stage.details["best_at"]
        for key, value in stage.details["fe_by_stage"].items():
            fees[key] = fees.get(key,0)+value
        records.append(dict(name=name, fe=stage.nfev, generations=stage.generations,
                            fun=stage.fun if math.isfinite(stage.fun) else None,
                            termination=stage.termination, detail=stage.details))
        n += stage.nfev
        local += stage.local_evaluations
        invalid += stage.invalid
        generations += stage.generations
        steps += stage.details["de_generations"]
        cma += stage.details["covariance_generations"]
    if n != sum(fees.values()):
        raise RuntimeError("inconsistent evaluation count")
    final = last if last is not None else first
    details = dict(mode="wide", patience=first.details["patience"],
        final_stale=(0 if reason!="stagnation" else final.details["final_stale"]),
        best_at=at, fe_by_stage=fees, phases=records, structural=info,
        de_generations=steps, covariance_generations=cma,
        policy=first.details["policy"], groups=first.details["groups"],
        operators=final.details["operators"])
    return w.Result(result.x.copy(),result.fun,n,local,generations,reason,invalid,details)


def _resume(first, objective, bounds, *, seed, batch, on_decision, on_generation,
            cancel, target):
    """Continue a verified first stage with the same model and bound ordering."""
    if first.termination != "stagnation" or first.x is None:
        return first
    if first.details.get("mode") != "adaptive_wide_plus":
        raise ValueError("missing initial adaptive search")
    patience = first.details["patience"]
    seeds = _seeds(seed)
    book = _Check(objective,bounds,batch,first.x,target,cancel)
    info = dict(symmetry=0, frequency=0, signal="none", dimension=None)
    indices = {int(column):i for i,column in enumerate(np.flatnonzero(book.free))}
    parts = [np.array([indices[j] for j in cols]) for cols in first.details["groups"]]
    if sorted(j for a in parts for j in a) != list(range(book.d)):
        raise ValueError("inconsistent active columns in initial record")
    reason = "stagnation"
    try:
        book.phase = "recheck"
        observed = book(book.start[None])[0]
        if observed != first.fun:
            raise ValueError("the objective changed when rechecking the incumbent")
        if len(parts)>1 or book.d<=14:
            info["symmetry"] = shape.symmetry_search(book,np.random.default_rng(seeds[0]),parts)
        if len(parts) == 1:
            info.update(space.recover(book,np.random.default_rng(seeds[1])))
            info["frequency"] = shape.frequency_search(book,np.random.default_rng(seeds[2]))
        _fine(book)
    except w._End as stop:
        reason = str(stop)
    check = book.result("checked" if reason=="stagnation" else reason,"check",patience)
    changed = check.x is not None and check.fun < first.fun
    if on_generation is not None:
        on_generation(dict(stage="check",generation=first.generations,phase="check",
                           stale=0 if changed else first.details["final_stale"],
                           fe=first.nfev+check.nfev,fun=min(first.fun,check.fun)))
    last = None
    if changed and reason=="stagnation":
        def decision(e):
            if on_decision is not None:
                on_decision(dict(e,phase="restart",round=e["round"]+first.generations))
        def notify(e):
            if on_generation is not None:
                on_generation(dict(e,phase="restart",generation=e["generation"]+first.generations,
                                   fe=e["fe"]+first.nfev+check.nfev))
        last = adaptive.minimize(objective,bounds,seed=seeds[3],batch=batch,x0=check.x,
            patience=patience,policy=first.details["policy"],**first.details["settings"],
            target=target,cancel=cancel,on_generation=notify,on_decision=decision)
        reason = last.termination
    return _merge(first,check,last,info,reason)


def minimize(objective, bounds, *, seed=None, x0=None, batch=None, patience=20,
             policy="adaptive", exploration=.30, discount=.90, beta=6.,
             cost_exponent=0., on_decision=None, on_generation=None, cancel=None,
             target=None):
    """Maximize final quality for deterministic bounded continuous minimization.

    A full adaptive run is followed by a one-time structural check. If any
    real score improved, another complete adaptive run starts at that point,
    so a successful probe cannot bypass the requested stagnation test.
    The total number of function evaluations is not bounded.
    """
    for cb in (on_decision,on_generation):
        if cb is not None and not callable(cb):
            raise TypeError("callbacks must be callable")
    def tag(callback):
        if callback is not None:
            return lambda e:callback(dict(e,phase="initial"))
        return None
    first = adaptive.minimize(objective,bounds,seed=seed,x0=x0,batch=batch,
            patience=patience,policy=policy,exploration=exploration,discount=discount,
            beta=beta,cost_exponent=cost_exponent,target=target,cancel=cancel,
            on_generation=tag(on_generation),on_decision=tag(on_decision))
    return _resume(first,objective,bounds,seed=seed,batch=batch,on_decision=on_decision,
                   on_generation=on_generation,cancel=cancel,target=target)
