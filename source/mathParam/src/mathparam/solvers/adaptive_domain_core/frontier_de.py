"""Two-pool differential evolution with end-of-run curvature refinement.

Continuous single objective, finite closed bounds. The default NumPy implementation
is independent of any benchmark suite. See the accompanying method and notices.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import operator
import numpy as np


@dataclass(frozen=True)
class Result:
    x: np.ndarray | None
    fun: float
    nfev: int
    local_evaluations: int
    generations: int
    termination: str
    invalid: int


class _End(Exception):
    pass


def _directions(rng, main, vals, front, scores, memory, rate, eb, fraction, count):
    """Rank-biased differential moves plus a second, ordered three-donor operator."""
    n, d = main.shape
    # The main pool is sorted. Rank the rolling front only for sampling a donor.
    rank = np.argsort(scores,kind="stable")
    ids = rng.integers(n,size=count)
    k = max(2,int(.7*n*math.exp(-7.*rate)))
    p = rng.integers(k,size=count)
    p = np.where(p==ids, (p+1)%k, p)
    # Inverse CDF of a truncated exponential over ranks.
    v = -np.log1p(-rng.random(count)*(1.-math.exp(-3.)))*n/3.
    a = rank[np.minimum(n-1,v.astype(int))]
    b = rng.integers(n,size=count)
    for _ in range(5):
        collision = (b==a) | (b==p)
        if not collision.any():
            break
        b[collision] = rng.integers(n,size=collision.sum())
    for shift in (1,1):
        b = np.where((b==a)|(b==p),(b+shift)%n,b)

    source = front[ids]
    mu = .4+.25*math.tanh(5.*rate)
    slots = memory[rng.integers(len(memory),size=count)]
    F = np.clip(rng.normal(mu,.02,count),.05,1.)
    cr = np.clip(rng.normal(slots[:,1],.05),0.,1.)
    delta = main[p]-source+front[a]-main[b]
    use = rng.random(count)<(eb if fraction>=.60 else 0.)
    loc = np.flatnonzero(use)
    if len(loc):
        # Favor the best of three and move in the direction middle - worst.
        group = np.stack((main[p[loc]],front[a[loc]],main[b[loc]]),axis=1)
        order = np.argsort(np.column_stack((vals[p[loc]],scores[a[loc]],vals[b[loc]])),axis=1)
        first,mid,last = np.take_along_axis(group,order[:,:,None],axis=1).transpose(1,0,2)
        delta[loc] = first-source[loc]+mid-last
        F[loc] = np.clip(slots[loc,0]+.1*rng.standard_cauchy(len(loc)),.05,1.)
        cr[loc] = np.clip(rng.normal(slots[loc,1],.1),0.,1.)
    mask = rng.random((count,d))<cr[:,None]
    mask[np.arange(count),rng.integers(d,size=count)] = True
    y = source+F[:,None]*delta*mask
    perturb = rng.random(count)<.06
    if perturb.any():
        y[perturb] += (~mask[perturb]) * np.clip(rng.standard_cauchy((perturb.sum(),d)),-1e4,1e4)*.0005
    # Parent-midpoint repair, also for Cauchy perturbations.
    y = np.where(y<0.,source*.5,np.where(y>1.,.5*(source+1.),y))
    return ids,y,F,mask.mean(axis=1),use


def _evolve(evaluate,rng,d,budget,n0,start,completed):
    """Synchronous generations. Keep a survivor pool and a rolling successful pool."""
    n0 = min(n0,budget)
    x = rng.random((n0,d))
    if start is not None:
        x[0] = start
    values = evaluate(x)
    used = n0
    order = np.argsort(values,kind="stable")
    x,values = x[order],values[order]
    front,scores = x.copy(),values.copy()
    cursor = slot = 0
    rate, eb = .5,.7
    memory = np.tile([.85,1.],(5,1))
    while used<budget:
        n = len(x)
        count = min(n,budget-used)
        ids,y,F,cr,op = _directions(rng,x,values,front,scores,memory,rate,eb,used/budget,count)
        trial = evaluate(y)
        used += count
        parent = scores[ids]
        wins = (trial<=parent) & np.isfinite(trial)
        good = (trial<parent) & np.isfinite(parent)
        rate = float(wins.mean())
        if good.any():
            scale = max(abs(parent[good]).max(),abs(trial[good]).max())
            change = parent[good]/scale-trial[good]/scale
            if change.sum()>0:
                w = change/change.sum()
                sf,sc = F[good],cr[good]
                memory[slot,0] = (w @ (sf*sf))/(w@sf)
                memory[slot,1] = .5*(memory[slot,1]+(w @ (sc*sc))/(w@sc))
                slot = (slot+1)%len(memory)
                if op.any() and not op.all():
                    # Exponential smoothing leaves both operators a chance.
                    eb = np.clip(.8*eb+.2*float(w@op[good]),.1,.9)
        if wins.any():
            idx = (cursor+np.arange(wins.sum()))%n
            front[idx],scores[idx] = y[wins],trial[wins]
            cursor = int((cursor+wins.sum())%n)
            x = np.vstack((x,y[wins]))
            values = np.concatenate((values,trial[wins]))
        want = max(5,round(n0+(5-n0)*used/budget))
        order = np.argsort(values,kind="stable")[:want]
        x,values = x[order],values[order]
        if want<n:
            keep = np.sort(np.argsort(scores,kind="stable")[:want])
            front,scores = front[keep],scores[keep]
            cursor %= want
        completed()


def _extend_probe(evaluate, x, probe):
    """Try all dyadic distances along a winning stencil ray up to the box."""
    delta=probe-x
    length=float(np.max(abs(delta)))
    if not length>0.:
        return
    direction=delta/length
    with np.errstate(divide="ignore",invalid="ignore"):
        edge=np.where(direction>0.,(1.-x)/direction,
                      np.where(direction<0.,-x/direction,np.inf))
    stop=float(edge.min())
    if not stop>length:
        return
    exponents=math.ceil(math.log2(stop)-math.log2(length))
    distances=np.r_[np.ldexp(length,np.arange(1,exponents)),stop]
    evaluate(np.clip(x+distances[:,None]*direction,0.,1.))


def _refine(eval_points,incumbent,remaining,d):
    """Bound-aware local quadratic model. All stencil and line probes cost FE."""
    radius = .04
    rows,cols = np.triu_indices(d,1) if d<=60 else (None,None)
    full = d<=60
    h = 5e-5
    small_steps = 0
    while remaining is None or remaining()>0:
        x,f = incumbent()
        if x is None:
            return
        m = math.inf if remaining is None else remaining()
        if m<2*d:
            # Spend the partial final batch on the first available coordinates.
            z = np.tile(x,(m,1))
            ii = np.arange(m)
            z[ii,ii%d] += np.where(ii<d,h,-h)
            eval_points(np.clip(z,0.,1.))
            return
        # Feasible central differences, or two same-sided points at a boundary.
        sign = np.where(x<.5,1.,-1.)
        a = h*sign
        b = np.where((x<h)|(x>1.-h),2*a,-a)
        extra = len(rows) if full and m>=2*d+len(rows)+1 else 0
        z = np.tile(x,(2*d+extra,1))
        j = np.arange(d)
        z[j,j]+=a
        z[j+d,j]+=b
        if extra:
            ir = np.arange(extra)+2*d
            z[ir,rows]+=a[rows]
            z[ir,cols]+=a[cols]
        obs = eval_points(np.clip(z,0.,1.))
        if not np.isfinite(obs).all() or (remaining is not None and remaining()==0):
            return
        sa,sb = (obs[:d]-f)/a,(obs[d:2*d]-f)/b
        diag = 2.*(sa-sb)/(a-b)
        grad = sa-.5*a*diag
        if not np.isfinite(diag).all() or not np.isfinite(grad).all():
            return
        active = ((x==0.)&(grad>0.))|((x==1.)&(grad<0.))
        grad[active]=0.
        if full:
            H = np.diag(diag)
            if extra:
                H[rows,cols] = (obs[2*d:]-obs[rows]-obs[cols]+f)/(a[rows]*a[cols])
                H[cols,rows] = H[rows,cols]
            if not np.isfinite(H).all():
                return
            H[active,:]=0.
            H[:,active]=0.
            try:
                val,vec = np.linalg.eigh(H)
            except np.linalg.LinAlgError:
                return
            floor = max(1e-15,np.max(abs(val))*1e-12)
            move = -vec @ ((vec.T@grad)/np.maximum(abs(val),floor))
        else:
            diag[active]=0.
            floor = max(1e-15,np.max(abs(diag))*1e-12)
            move = -grad/np.maximum(abs(diag),floor)
        move[active]=0.
        move /= max(1.,float(np.max(abs(move)))/radius)
        factors = np.array([1.,.5,.25,.125,.0625,1.5,.01,.001])
        if remaining is not None:
            factors = factors[:remaining()]
        steps = x+factors[:,None]*move
        reference=f
        if remaining is None:
            probe,reference=incumbent()
        eval_points(np.clip(steps,0.,1.))
        best = incumbent()[1]
        if remaining is None and reference<f and best>=reference:
            # A difference probe alone is not a successful model step. If
            # following its direction fails, contract rather than drifting.
            _extend_probe(eval_points,x,probe)
            best=incumbent()[1]
        if remaining is None and best<reference:
            # In a very flat valley sub-stencil model steps can register tiny
            # strict improvements for hours. Try extrapolation before the
            # position-resolution test. Only the unbudgeted adapter uses it.
            p=incumbent()[0]
            if np.max(abs(p-x))<=1e-6:
                _extend_probe(eval_points,x,p)
                p,best=incumbent()
            small_steps=small_steps+1 if np.max(abs(p-x))<=1e-6 else 0
            if small_steps>20:
                return
        else:
            small_steps=0
        if best < reference:
            radius = min(.1,radius*1.35)
            h = max(3e-8,h*.45)
        else:
            radius *= .25
            h *= .2
            if h<1e-8 or radius<1e-8:
                return


def minimize(objective,bounds,*,max_evaluations=10000,seed=None,x0=None,
             variant="wide",batch=None,target=None,cancel=None,patience=20,
             on_generation=None):
    """Minimize a deterministic scalar. Optional batch takes (n,d), returns (n,).

    Real finite bounds only. Use evolved_de for general constraints and discrete
    variables. A stop target is checked between batches if batch is specified.
    Set max_evaluations=None for the new quality-first wide search without
    an FE cap (requires wide_quality.py and covariance_search.py alongside).
    Its patience applies to full restarted sweeps. The default FE-limited
    method is preserved when a positive budget is given.
    """
    if max_evaluations is None:
        if variant!="wide":
            raise ValueError("use variant='wide' or wide_quality.minimize for uncapped search")
        if __package__:
            from .wide_quality import minimize as quality_search
        else:
            from wide_quality import minimize as quality_search
        return quality_search(objective,bounds,seed=seed,x0=x0,batch=batch,patience=patience,
                              on_generation=on_generation,target=target,cancel=cancel)
    if patience!=20 or on_generation is not None:
        raise ValueError("patience and on_generation apply to max_evaluations=None")
    specs={"rank":(12,.13),"compact":(7,.14),"wide":(18,.12),"global":(12,0.),
           "wide_global":(18,0.)}
    if variant not in specs:
        raise ValueError("unknown variant")
    mult,frac = specs[variant]
    budget = operator.index(max_evaluations)
    if budget<1 or (target is not None and not math.isfinite(target)):
        raise ValueError("positive FE limit and finite target required")
    if not callable(objective) or (batch is not None and not callable(batch)) or (cancel is not None and not callable(cancel)):
        raise TypeError("expected callable")
    box = np.array(bounds,dtype=float,copy=True)
    if box.ndim!=2 or box.shape[1]!=2 or not len(box) or not np.isfinite(box).all():
        raise ValueError("bounds must be finite pairs")
    lo,hi = box.T
    with np.errstate(over="ignore"):
        width = hi-lo
    if (width<0).any() or not np.isfinite(width).all():
        raise ValueError("invalid bounds")
    free = width>0
    d = int(free.sum())
    init = None
    if x0 is not None:
        x0 = np.array(x0,dtype=float,copy=True)
        if x0.shape!=lo.shape or not np.isfinite(x0).all() or (x0<lo).any() or (x0>hi).any():
            raise ValueError("invalid initial point")
        init = (x0[free]-lo[free])/width[free]
    rng = np.random.default_rng(seed)
    n = invalid = local = generations = 0
    working_local=False
    best_x=best_z=None
    best=math.inf

    def completed():
        nonlocal generations
        generations+=1

    def evaluate(z):
        nonlocal n,invalid,local,best,best_x,best_z
        if n+len(z)>budget:
            raise RuntimeError("internal batch exceeds budget")
        if not np.isfinite(z).all() or np.any((z<0.)|(z>1.)):
            raise ArithmeticError("invalid normalized point")
        x = np.tile(lo,(len(z),1))
        x[:,free]=np.where(z==1.,hi[free],np.minimum(hi[free],lo[free]+width[free]*z))
        if not n and x0 is not None:
            x[0]=x0
        if batch is not None:
            if cancel is not None and cancel():
                raise _End("cancelled")
            raw = np.asarray(batch(x.copy()))
            if raw.shape!=(len(x),) or np.iscomplexobj(raw):
                raise ValueError("expected one real scalar per row")
            values = raw.astype(float,copy=True)
            n+=len(x)
            if working_local:
                local+=len(x)
            bad = ~np.isfinite(values)
            invalid+=int(bad.sum())
            values[bad]=math.inf
            k = int(np.argmin(values))
            if values[k]<best:
                best,best_x,best_z=float(values[k]),x[k].copy(),z[k].copy()
                if target is not None and best<=target:
                    raise _End("target_reached")
        else:
            values = np.empty(len(x))
            for i,row in enumerate(x):
                if cancel is not None and cancel():
                    raise _End("cancelled")
                n+=1
                local+=int(working_local)
                try:
                    value=objective(row.copy())
                    if not isinstance(value,(float,int,np.floating,np.integer)):
                        raise TypeError("expected a real scalar")
                    value=float(value)
                except ArithmeticError:
                    value=math.inf
                if not math.isfinite(value):
                    invalid+=1
                    value=math.inf
                values[i]=value
                if value<best:
                    best,best_x,best_z=value,row.copy(),z[i].copy()
                    if target is not None and best<=target:
                        raise _End("target_reached")
        return values

    reason="evaluation_limit"
    try:
        if not d:
            evaluate(np.empty((1,0)))
            reason="fixed_bounds"
        else:
            reserve = int(frac*budget)
            if reserve<2*d+1 or budget-reserve<10:
                reserve=0
            n0=max(10,mult*d)
            _evolve(evaluate,rng,d,budget-reserve,n0,init,completed)
            if n<budget:
                working_local=True
                _refine(evaluate,lambda:(best_z,best),lambda:budget-n,d)
            # Spend any unused refinement budget on multi-scale sparse probes.
            while n<budget:
                m=min(budget-n,2*d+8)
                if best_z is None:
                    q=rng.random((m,d))
                else:
                    sigma=10.**rng.uniform(-7.,-1.,(m,1))
                    noise=rng.normal(size=(m,d))*sigma
                    mask=rng.random((m,d))<.25
                    mask[np.arange(m),rng.integers(d,size=m)]=True
                    q=np.clip(best_z+noise*mask,0.,1.)
                evaluate(q)
    except _End as stop:
        reason=str(stop)
    if best_x is None and reason!="cancelled":
        reason="no_finite_value"
    return Result(best_x,best,n,local,generations,reason,invalid)
