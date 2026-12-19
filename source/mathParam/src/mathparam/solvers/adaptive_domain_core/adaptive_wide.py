"""Adaptive portfolio for quality-first wide DE.

Optional components compete from the same anchor within each role. Credit
uses only real scores and charged function evaluations, never the target
value, benchmark name, landscape label, or elapsed time. NumPy only.
"""
from __future__ import annotations

import math
import operator
import numpy as np

if __package__:
    from . import wide_quality as w
    from .direction_search import direction_search
else:
    import wide_quality as w
    from direction_search import direction_search


EXPLORE=("restart_de","contrast","broad_cma")
REFINE=("newton","powell","local_cma","rotated")


def _probability(values, exploration, beta):
    weights=np.exp(beta*(values-np.max(values)))
    return exploration/len(weights)+(1.-exploration)*(weights/weights.sum())


def _gain(before, values):
    """Fraction of the largest observed reduction from a common reference."""
    good=values<before
    out=np.zeros_like(values)
    if not good.any():
        return out
    if not np.isfinite(before):
        out[good]=1.
        return out
    delta=before-values[good]
    if not np.isfinite(delta).all():
        scale=max(abs(before),np.max(np.abs(values[good])))
        delta=before/scale-values[good]/scale
    if delta.max()>0:
        out[good]=np.sqrt(delta/delta.max())
    return out


def _reward(local,record,values,costs,exponent):
    # Only real improvements earn credit. A global record accounts for
    # most credit, but improving a restart can be useful in a new basin.
    global_gains=_gain(record,values)
    local_gains=_gain(local,values)
    raw=.6*global_gains+.4*local_gains
    factor=np.clip((np.median(costs)/costs)**exponent,.85,1.10)
    return np.minimum(1.,raw*factor)


def _as_map(names,values,fn=float):
    return {k:fn(v) for k,v in zip(names,values,strict=True)}


class _Selector:
    """Discounted real improvement per opportunity with a positive selection floor."""

    def __init__(self, names, policy, exploration, discount, beta, exponent):
        self.names=names
        self.policy=policy
        self.exploration=exploration
        self.discount=discount
        self.beta=beta
        self.exponent=exponent
        n=len(names)
        self.total=np.zeros(n)
        self.weight=np.zeros(n)
        self.count=np.zeros(n,dtype=int)
        self.calls=np.zeros(n,dtype=np.int64)
        self.improved=np.zeros(n,dtype=int)
        self.records=np.zeros(n,dtype=int)
        self.minimum=self.maximum=np.full(n,1./n)
        self.mass=np.zeros(n)
        self.rewards=np.zeros(n)
        self.views=0

    def probabilities(self):
        if self.policy=="uniform":
            return np.full(len(self.names),1./len(self.names))
        quality=(self.total+.1)/(self.weight+.5)
        return _probability(quality,self.exploration,self.beta)

    def select(self,rng):
        p=self.probabilities()
        # Independent exponential clocks: the first draw has probability p.
        # The second is without replacement. It is not another independent p.
        clocks=rng.exponential(size=len(p))/p
        order=np.argsort(clocks,kind="stable")
        return order[:2],p

    def update(self,ids,p,local,record,values,costs):
        rewards=_reward(local,record,values,costs,self.exponent)
        self.total*=self.discount
        self.weight*=self.discount
        self.weight[ids]+=1.
        self.total[ids]+=rewards
        self.count[ids]+=1
        self.calls[ids]+=costs
        self.improved[ids]+=values<local
        self.records[ids]+=values<record
        self.rewards[ids]+=rewards
        self.mass+=p
        self.views+=1
        new=self.probabilities()
        self.minimum=np.minimum(self.minimum,new)
        self.maximum=np.maximum(self.maximum,new)
        return rewards,new

    def report(self):
        return {name:dict(selected=int(self.count[i]),fe=int(self.calls[i]),
                          improvements=int(self.improved[i]),records=int(self.records[i]),
                          reward=float(self.rewards[i]/max(1,self.count[i])),
                          p_mean=float(self.mass[i]/max(1,self.views)),
                          p_min=float(self.minimum[i]),p_max=float(self.maximum[i]),
                          p_last=float(self.probabilities()[i]))
                for i,name in enumerate(self.names)}


class _Book(w._Book):
    def begin(self,anchor):
        self.local_z,self.local_best=anchor
        self.attempt_z=None
        self.attempt_best=math.inf

    def update(self,value,x,z,index):
        if value<self.attempt_best:
            self.attempt_z,self.attempt_best=z.copy(),value
        super().update(value,x,z,index)


def _covariance(book,rng,broad):
    d=book.d
    book.phase="covariance"
    size=(4+int(3*math.log(d)))*int(rng.choice([1,2,3,4] if broad else [1,2]))
    if broad:
        center=rng.random(d) if rng.random()<.5 else book.local_z
        sigma=rng.uniform(.07,.29)
    else:
        center=book.local_z
        sigma=10.**rng.uniform(-5.,-1.9)
    _,_,steps=w.covariance_search(book,rng,center,sigma,population=size,
                         patience=max(65,3*d),track_offspring=True)
    book.cma_steps+=steps


def _perform(book,name,rng,elite):
    d=book.d
    if name=="restart_de":
        book.reset()
        w._sweep(book,rng,max(35,2*d),elite,int(rng.integers(2)),
                 shape=float(rng.choice([.55,.8,1.25,1.6])))
    elif name=="broad_cma":
        _covariance(book,rng,True)
    elif name=="contrast":
        w._scout(book,rng,int(rng.integers(6)),star=bool(rng.random()<.22))
    elif name=="powell":
        basis=None
        if d<=48 and rng.random()<.5:
            book.phase="lines"
            basis=w._curvature_basis(book,book.local_z,rng)
        book.phase="powell"
        _,_,n=direction_search(book,rng,book.local_z,directions=basis,patience=1)
        book.powell_steps+=n
    elif name=="local_cma":
        _covariance(book,rng,False)
    elif name=="rotated":
        book.phase="lines"
        basis=w._curvature_basis(book,book.local_z,rng)
        w._scan(book,rng,basis)
        w._field(book,rng)
        w._axis_search(book,rng,np.eye(d))
    elif name=="newton":
        w._trust(book)
        w._profile(book,rng)
        w._micro(book)
    else:
        raise ValueError("unknown strategy")


def _race(book,selector,randoms,elite,anchor,role,on_decision):
    ids,prior=selector.select(randoms[0])
    record=book.best
    values=[]
    costs=[]
    points=[]
    winner=anchor
    for i in ids:
        book.begin(anchor)
        start=book.n
        _perform(book,selector.names[i],randoms[i+1],elite)
        if book.n<=start:
            raise RuntimeError("unscored operator")
        candidate=book.attempt_z,book.attempt_best
        costs.append(book.n-start)
        points.append(candidate)
        values.append(book.attempt_best)
        if candidate[1]<winner[1]:
            winner=candidate
    paid=np.array(costs,dtype=np.int64)
    scores=np.asarray(values,float)
    rewards,posterior=selector.update(ids,prior,anchor[1],record,scores,paid)
    for z,f in points:
        w._remember(elite,z,f,book.d)
    if on_decision is not None:
        names=[selector.names[i] for i in ids]
        on_decision(dict(round=book.rounds+1,role=role,anchor=anchor[1],
                         record=record,selected=names,
                         before=_as_map(selector.names,prior),after=_as_map(selector.names,posterior),
                         value=_as_map(names,values,lambda x:x if math.isfinite(x) else None),
                         reward=_as_map(names,rewards),fe=_as_map(names,costs,int)))
    return winner


def minimize(objective,bounds,*,seed=None,x0=None,batch=None,patience=20,
             policy="adaptive",exploration=.24,discount=.90,beta=6.,cost_exponent=.05,
             on_decision=None,on_generation=None,cancel=None,target=None):
    """Uncapped continuous wide with separate exploration/refinement decisions.

    policy='uniform' holds the draw distribution constant and runs the same
    candidates, stopping criteria, ranking rules and opportunity count.
    Per-run learning only. No benchmark inputs or cross-run state are used.
    """
    patience=operator.index(patience)
    if patience<1 or policy not in ("adaptive","uniform"):
        raise ValueError("positive patience and policy='adaptive' or 'uniform' required")
    if not (0.<exploration<=1 and 0.<discount<=1 and 0.<=beta<=80 and 0.<=cost_exponent<=1):
        raise ValueError("invalid portfolio controls")
    if on_decision is not None and not callable(on_decision):
        raise TypeError("on_decision must be callable")
    book=_Book(objective,bounds,batch,x0,target,cancel,on_generation)
    book.fes["powell"]=0
    book.powell_steps=0
    def build(group):
        return _Selector(group,policy,exploration,discount,beta,cost_exponent)
    explore,polish=build(EXPLORE),build(REFINE)
    rng=np.random.default_rng(seed)
    elite=[]
    reason="stagnation"
    try:
        book.begin((None,math.inf))
        if not book.d:
            book(np.empty((1,0)))
            reason="fixed_bounds"
        else:
            while book.stale<=patience:
                previous=book.best
                sweep=book.rounds
                # Each arm gets a stream indexed by round and role, not by the
                # order in which previous operators consumed their variates.
                streams=[np.random.default_rng(int(v)) for v in
                         rng.integers(2**62,size=len(EXPLORE)+len(REFINE)+3)]
                book.begin((None,math.inf))
                w._sweep(book,streams[0],max(40,2*book.d),elite,(0,1,0,2)[sweep%4],
                         shape=(1.,1.,.75,1.3)[sweep%4])
                # On an all-invalid restart, use an earlier valid incumbent if available.
                if book.z is not None:
                    start=book.candidate() if book.local_z is not None else (book.z,book.best)
                    a=2+len(EXPLORE)
                    best=_race(book,explore,streams[1:a],elite,start,"explore",on_decision)
                    # Revisit the incumbent periodically. Otherwise refine the new basin.
                    if sweep%3==2:
                        best=book.z,book.best
                    best=_race(book,polish,streams[a:],elite,best,"refine",on_decision)
                    book.begin(best)
                    w._trust(book)
                    w._micro(book)
                    w._remember(elite,book.local_z,book.local_best,book.d)
                    w._remember(elite,book.z,book.best,book.d)
                book.rounds+=1
                book.stale=0 if book.best<previous else book.stale+1
                book.episodes.append((book.n,book.best if book.z is not None else None,
                                      book.stale,book.de_steps,book.cma_steps))
                book.record("sweep")
    except w._End as stop:
        reason=str(stop)
    result=book.result(reason,policy,patience)
    result.details.update(operators=dict(explore=explore.report(),refine=polish.report()),
                          powell_sweeps=book.powell_steps,
                          settings=dict(exploration=exploration,discount=discount,beta=beta,
                                        cost_exponent=cost_exponent))
    return result
