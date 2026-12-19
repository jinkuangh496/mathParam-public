"""Mixed-integer differential evolution for deterministic finite-box problems.

Copy the portable/ directory. Requires Python 3.10+ and NumPy. No SDK, SciPy,
application services or external solver. See README.md for the callback contract.
"""
from __future__ import annotations

import itertools
import math
import operator
from dataclasses import dataclass

import numpy as np

if __package__:
    from .hybrid_de import _learn, _polish, _proposals
    from .constraint_polish import polish_constraints
    from .residual_polish import polish_residual
else:
    from hybrid_de import _learn, _polish, _proposals
    from constraint_polish import polish_constraints
    from residual_polish import polish_residual


@dataclass(frozen=True)
class Result:
    x: np.ndarray | None
    fun: float
    feasible: bool
    max_violation: float
    inequalities: tuple
    equalities: tuple
    termination: str
    nfev: int
    generations: int
    local_evaluations: int
    restarts: int
    invalid: int
    cache_hits: int
    history: tuple  # (FE, original objective, maximum raw violation)
    residual: np.ndarray | None


@dataclass(slots=True)
class _Point:
    x: np.ndarray
    z: np.ndarray
    fun: float
    g: np.ndarray
    h: np.ndarray
    violation: float
    excess: float
    residual: np.ndarray | None = None

    @property
    def valid(self):
        return math.isfinite(self.fun)

    @property
    def key(self):
        return self.excess, self.fun


class _Stop(Exception):
    pass


def _vector(raw):
    arr = np.asarray(raw)
    if arr.ndim != 1 or np.iscomplexobj(arr):
        raise TypeError("expected a real one-dimensional vector")
    return arr.astype(float, copy=True)


class _Box:
    def __init__(self, bounds, integrality, binary, x0):
        a = np.array(bounds, dtype=float, copy=True)
        if a.ndim != 2 or a.shape[1] != 2 or not len(a) or not np.isfinite(a).all():
            raise ValueError("bounds must be nonempty finite pairs")
        lo, hi = a.T
        def mask(v):
            m = np.zeros(len(a), bool) if v is None else np.asarray(v)
            if m.shape != lo.shape or m.dtype.kind != "b":
                raise ValueError("type masks must be boolean vectors matching bounds")
            return m
        bits = mask(binary)
        integer = mask(integrality) | bits
        lo[bits] = np.maximum(0.,lo[bits])
        hi[bits] = np.minimum(1.,hi[bits])
        if (np.abs(a[integer]) >= 2**52).any():
            raise ValueError("integer endpoints must have magnitude below 2**52")
        lo[integer], hi[integer] = np.ceil(lo[integer]), np.floor(hi[integer])
        with np.errstate(over="ignore"):
            width = hi-lo
        if (width<0).any() or not np.isfinite(width).all():
            raise ValueError("empty domain or unrepresentable interval")
        free = width>0
        self.full, self.free = lo, free
        self.low, self.width, self.high = lo[free], width[free], hi[free]
        self.d = len(self.width)
        self.integer = np.flatnonzero(integer[free])
        self.real = np.flatnonzero(~integer[free])
        self.bits = self.integer[self.width[self.integer]==1]
        self.size = None if len(self.real) else math.prod(int(w)+1 for w in self.width)
        self.x0 = None
        if x0 is not None:
            x = np.array(x0, dtype=float, copy=True)
            if (x.shape!=lo.shape or not np.isfinite(x).all() or (x<lo).any() or (x>hi).any()
                    or (np.rint(x[integer]) != x[integer]).any()):
                raise ValueError("infeasible x0")
            self.x0 = x

    def encode(self, x):
        return (x[self.free]-self.low)/self.width

    def decode(self, z):
        p = self.low+self.width*z
        if len(self.integer):
            p[self.integer] = np.rint(p[self.integer])
        x = self.full.copy()
        x[self.free] = np.where(z>=1., self.high, np.clip(p,self.low,self.high))
        return x

    def sample(self, rng, n):
        # Latin hypercube for real axes, equal cell mass on integer lattices.
        z = rng.random((n,self.d))
        for j in range(self.d):
            z[:,j] = (rng.permutation(n)+z[:,j])/n
        idx = self.integer
        z[:,idx] = np.floor(z[:,idx]*(1+self.width[idx]))/self.width[idx]
        return z


class _Ledger:
    def __init__(self, box, objective, budget, tol, target, cancel, history, residual):
        self.box, self.objective, self.budget = box, objective, budget
        self.tol, self.target, self.cancel = tol, target, cancel
        self.history, self.record, self.ls = [], history, residual
        self.shape = None
        self.best = None
        self.cache = {} if len(box.integer) else None
        self.fe = self.hits = self.local = self.invalid = 0
        self.generations = self.restarts = 0

    def __call__(self, z, *, local=False, exact=None):
        if self.fe >= self.budget:
            raise _Stop("evaluation_limit")
        if self.cancel is not None and self.cancel():
            raise _Stop("cancelled")
        x = self.box.decode(z) if exact is None else exact.copy()
        if not np.isfinite(x).all():
            raise FloatingPointError('non-finite trial coordinate')
        if self.cache is not None:
            # Normalize signed zero for exact physical-coordinate keys.
            x[x==0.] = 0.
            key = x.tobytes()
            if key in self.cache:
                self.hits += 1
                return self.cache[key]
        self.fe += 1
        self.local += int(local)
        res = None
        try:
            raw = self.objective(x.copy())
            if self.ls:
                res = _vector(raw)
                if not len(res):
                    raise ValueError("empty residual")
                f, g, h = float(res @ res), (), ()
            elif isinstance(raw, tuple):
                f,g,h = raw
            else:
                f,g,h = raw,(),()
            if np.ndim(f)!=0 or np.iscomplexobj(f):
                raise TypeError("return a real scalar or (f, g, h)")
            f = float(f)
            g,h = _vector(g),_vector(h)
            shape = len(g),len(h),len(res) if res is not None else 0
            if self.shape is not None and self.shape != shape:
                raise ValueError("callback dimensions changed")
            self.shape = shape
            if not math.isfinite(f) or not np.isfinite(g).all() or not np.isfinite(h).all():
                raise ArithmeticError()
            if len(g)+len(h):
                violation = max(0., g.max(initial=0.), np.abs(h).max(initial=0.))
                excess = float(np.maximum(0.,g-self.tol).sum()
                               + np.maximum(0.,np.abs(h)-self.tol).sum())
            else:
                violation = excess = 0.
        except ArithmeticError:
            self.invalid += 1
            f = violation = excess = math.inf
            g,h,res = np.empty(0),np.empty(0),None
        obs = _Point(x, self.box.encode(x), f,g,h,float(violation),excess,res)
        if self.cache is not None:
            self.cache[key] = obs
        if obs.valid and (self.best is None or obs.key < self.best.key):
            self.best = obs
            if self.record:
                self.history.append((self.fe, f, obs.violation))
            if not excess and self.target is not None and f <= self.target:
                raise _Stop("target_reached")
        return obs

    def result(self, reason):
        p = self.best
        if p is None and reason!="cancelled":
            reason = "no_finite_value"
        return Result(None if p is None else p.x.copy(), p.fun if p else math.inf,
                      bool(p and not p.excess), p.violation if p else math.inf,
                      tuple(map(float,p.g)) if p else (), tuple(map(float,p.h)) if p else (),
                      reason, self.fe, self.generations, self.local, self.restarts, self.invalid,
                      self.hits, tuple(self.history), p.residual if p else None)


def _local(book, base, quota, step=2e-6):
    """Keep the integer configuration fixed during each continuous solve."""
    axes = book.box.real
    if not base.valid or not len(axes) or quota <= len(axes):
        return base
    winner = base
    def call(z):
        nonlocal winner
        obs = book(z,local=True)
        if obs.key < winner.key:
            winner = obs
        return obs
    if book.ls:
        polish_residual(lambda z: call(z).residual, base.z, base.residual, axes, quota)
    elif len(base.g)+len(base.h):
        polish_constraints(call,base,axes,quota)
    else:
        _polish(lambda z,local: call(z).fun,base.z,base.fun,axes,quota,diff_step=step)
    return winner


def _neighborhood(book, base, rng, limit):
    """Screen coordinated moves by first-order changes on the integer lattice.

    Prediction only orders proposals. Decisions use actual, budgeted observations.
    """
    box = book.box
    integer = box.integer
    if not len(integer) or not base.valid:
        return []
    # Bound the number of columns used by the interaction model.
    axes = rng.permutation(integer)[:18]
    moves, probes = [], []
    for j in axes:
        for sign in (-1,1):
            value = base.x[box.free][j] + sign
            if not box.low[j] <= value <= box.high[j]:
                continue
            z = base.z.copy()
            z[j] = (value-box.low[j])/box.width[j]
            p = book(z, local=True)
            if p.valid:
                moves.append((j,z[j]))
                probes.append(p)
            if len(probes)>=limit:
                return probes
    if len(moves)<2:
        return probes
    def features(p):
        return np.r_[p.fun,p.g,p.h]
    center = features(base)
    change = np.array([features(p)-center for p in probes])
    active = np.arange(len(moves))
    if len(active)>18:
        active = rng.choice(active,18,replace=False)
    # Estimate the merit of 2-, 3-, and 4-coordinate exchanges. Larger
    # neighborhoods are screened only; no objective is inferred from a model.
    order = 4 if len(base.h)+len(base.g) or len(box.bits) else 2
    combos = np.vstack([np.array([(*v,*([-1]*(order-k))) for v in itertools.combinations(active,k)])
                        for k in range(2,min(order,len(active))+1)])
    columns = np.array([a for a,b in moves]+[-1])[combos]
    keep = np.ones(len(combos),bool)
    for j in range(order):
        for k in range(j):
            keep &= (columns[:,j]<0) | (columns[:,j]!=columns[:,k])
    combos = combos[keep]
    if not len(combos):
        return probes
    pred = center + np.vstack((change,np.zeros_like(center)))[combos].sum(axis=1)
    ng = len(base.g)
    costs = (np.maximum(0.,pred[:,1:1+ng]-book.tol).sum(axis=1)
             + np.maximum(0.,np.abs(pred[:,1+ng:])-book.tol).sum(axis=1))
    rank = np.lexsort((pred[:,0],costs))
    for ix in rank[:limit-len(probes)]:
        z = base.z.copy()
        for m in combos[ix]:
            if m>=0:
                j,v = moves[m]
                z[j] = v
        probes.append(book(z,local=True))
    return probes

def _trials(pop, score, ids, archive, memory, box, rng, generation):
    trial, F, CR = _proposals(rng,pop,score,archive,ids,memory,False)
    parent = pop[ids]
    # Occasionally cross over in coordinates aligned with population variation.
    # Do not rotate lattice coordinates or the box itself.
    real = box.real
    if 2 <= len(real) <= 64 and generation%4==3:
        cloud = pop[:,real]
        delta = cloud-cloud.mean(axis=0)
        try:
            _, axes = np.linalg.eigh(delta.T @ delta)
        except np.linalg.LinAlgError:
            axes = None
        if axes is not None:
            moves = (trial[:,real]-parent[:,real]) @ axes
            mask = rng.random(moves.shape)<.65
            trial[:,real] = np.clip(parent[:,real]+(moves*mask) @ axes.T, 0., 1.)
    j = box.integer
    if len(j):
        # Stochastic rounding of the displacement avoids a dead zone around
        # lattice points. A binary sub-block also uses XOR differential moves.
        levels = box.width[j]
        values = trial[:,j]*levels
        rounded = np.floor(values+rng.random(values.shape))
        trial[:,j] = np.minimum(rounded,levels)/levels
        b = box.bits
        if len(b):
            a,c = rng.integers(len(pop),size=(2,len(ids)))
            guide = pop[np.argmin(score),b]
            xor = np.where((pop[a][:,b]!=pop[c][:,b]) &
                           (rng.random((len(ids),len(b)))<F[:,None]),1.-guide,guide)
            swap = (rng.random((len(ids),1))<.3) & (rng.random(xor.shape)<CR[:,None])
            trial[:,b] = np.where(swap,xor,trial[:,b])
        stuck = np.flatnonzero(np.all(trial==parent,axis=1))
        if len(stuck):
            pick = rng.choice(j,size=len(stuck))
            step = rng.choice((-1,1),size=len(stuck))/box.width[pick]
            v = trial[stuck,pick]
            trial[stuck,pick] = np.where((v+step<0)|(v+step>1),v-step,v+step)
    return trial,F,CR


def _batch(book, proposals, rng):
    """Vectorize decoding. Inject fresh donors when lattice diversity collapses."""
    box = book.box
    x = np.tile(box.full,(len(proposals),1))
    vals = box.low+box.width*proposals
    vals[:,box.integer] = np.rint(vals[:,box.integer])
    x[:,box.free] = np.where(proposals>=1.,box.high,np.clip(vals,box.low,box.high))
    if box.size is not None:
        x[x==0.] = 0.
        duplicate = [i for i,v in enumerate(x) if v.tobytes() in book.cache]
        if len(duplicate)*2 >= len(proposals):
            # Diversify half of redundant trials. The other half retain the
            # ability to copy a better previously seen point into a worse row.
            inject = duplicate[::2]
            x[np.ix_(inject,box.free)] = rng.integers(box.low.astype(np.int64),
                        box.high.astype(np.int64)+1, size=(len(inject),box.d))
    return [book(z,exact=v) for z,v in zip(proposals,x)]


def _search(book, rng, size):
    box, B = book.box, book.budget
    d = box.d
    if not d:
        book(np.empty(0))
        return "fixed_bounds"
    # If and only if exhaustive checking fits the stated FE budget.
    if box.size is not None and box.size<=B:
        if box.x0 is not None:
            book(box.encode(box.x0),exact=box.x0)
        # Mixed radix iteration without materializing the Cartesian product.
        digits = list(zip(np.flatnonzero(box.free),box.width.astype(int)+1))
        for code in range(box.size):
            if book.fe==box.size:
                break
            x = box.full.copy()
            for j, radix in digits:
                code, digit = divmod(code,int(radix))
                x[j] += digit
            book(box.encode(x),exact=x)
        return "finite_domain_exhausted"
    n0 = max(4,min(B,size))
    initial = box.sample(rng,n0)
    if box.x0 is None:
        initial[0] = .5
    pop = [book(z, exact=box.x0 if i==0 else None) for i,z in enumerate(initial)]
    memory = np.tile([.55,.65],(6,1))
    archive = np.empty((0,d))
    cursor = stale = blocked = 0
    seen_centers = set()
    # Stages are scheduled by FE, never by the number of cache lookups.
    milestones = [0.,.13,.36,.63,.81] if len(box.real) else []
    smooth = (not len(box.integer) and not book.ls and book.best is not None
              and not (len(book.best.g)+len(book.best.h)))
    if smooth:
        milestones = [0., .37, .77]
    next_discrete = 0
    while book.fe < B:
        before = book.fe
        start = book.best
        pop.sort(key=lambda p:p.key)
        if start is not None and milestones and book.fe >= B*milestones[0]:
            phase = milestones.pop(0)
            cap = min(B-book.fe,max(10,int(B*(.08 if phase==0 else .13))))
            step = 2e-6
            if smooth:
                cap = min(B-book.fe,int(B*(.18 if phase==0 else .145)))
                step = {0.:2e-6, .37:5e-8, .77:1e-9}[phase]
            candidate = start
            if phase in (.13,.63) and len(pop)>3:
                candidate = pop[int(rng.integers(1, min(5,len(pop))))]
            winner = _local(book,candidate,cap,step)
            if winner.key < pop[-1].key:
                pop[-1] = winner
        if start is not None and len(box.integer) and book.fe >= next_discrete:
            # Examine distinct lattice configurations, including nonincumbent starts.
            k = box.integer
            pool = [book.best]+pop[:max(3,len(pop)//2)]
            center = next((p for p in pool if p.valid and p.z[k].tobytes() not in seen_centers),None)
            if center is not None:
                seen_centers.add(center.z[k].tobytes())
                quota = max(12,min(96,B//24))
                neighbors = _neighborhood(book,center,rng,quota)
                if len(box.real):
                    # Rank diverse discrete neighbors by predicted feasibility
                    # and by objective, then re-optimize continuous variables.
                    by_cost = sorted(neighbors,key=lambda p:p.fun)
                    by_feas = sorted(neighbors,key=lambda p:p.key)
                    options = []
                    for p in (by_cost[:2]+by_feas[:2]+neighbors[:2]):
                        if p.valid and all(not np.array_equal(p.z[k],q.z[k]) for q in options):
                            options.append(p)
                    for p in options[:4]:
                        neighbors.append(_local(book,p,min(60,max(8,B//50))))
                valid = [p for p in neighbors if p.valid]
                pop = sorted(pop+valid,key=lambda p:p.key)[:len(pop)]
            next_discrete = book.fe+max(10,B//(12 if len(box.real) else 36))
        if book.fe>=B:
            break
        if book.best is not None and book.best.key < min(p.key for p in pop):
            pop[-1] = book.best
        n = len(pop)
        scores = np.array([p.key for p in pop])
        rank = np.lexsort((scores[:,1],scores[:,0])).argsort()
        points = np.array([p.z for p in pop])
        ids = rng.permutation(n)[:B-book.fe]
        proposals,F,CR = _trials(points,rank,ids,archive,memory,box,rng,book.generations)
        children = _batch(book,proposals,rng)
        # Learn from each pair on its own comparable scale (constraint first).
        old, new, accepted = [],[],[]
        for i,p in zip(ids,children):
            parent = pop[i]
            if p.excess==parent.excess:
                old.append(parent.fun)
                new.append(p.fun)
            else:
                old.append(parent.excess)
                new.append(p.excess)
            if p.valid and p.key<=parent.key:
                if p.key < parent.key:
                    accepted.append(parent.z)
                pop[i] = p
        if accepted:
            archive = np.vstack((archive,accepted))
            cursor = _learn(memory,cursor,np.asarray(old),np.asarray(new),F,CR)
        book.generations += 1
        stale = 0 if book.best is not start else stale+1
        blocked = blocked+1 if book.fe==before else 0
        floor = min(n0,max(6,2*len(box.integer)))
        want = round(n0+(floor-n0)*book.fe/B)
        pop = sorted(pop,key=lambda p:p.key)[:want]
        if len(archive)>want:
            archive = archive[rng.choice(len(archive),want,replace=False)]
        if (stale>=12 or blocked) and book.fe<B:
            # Retain the elite, re-seed the tail. Cached all-integer draws
            # cannot consume FE, so bound no-progress cycles explicitly.
            count = max(1,len(pop)//3)
            pop[-count:] = [book(z) for z in box.sample(rng,count)]
            book.restarts += 1
            stale = 0
            if blocked >= 8 and book.fe==before:
                return "no_new_points"
    return "evaluation_limit"


def minimize(objective, bounds, *, integrality=None, binary=None, x0=None,
             constraint_tolerance=1e-7, max_evaluations=10000, seed=None,
             population_size=None, target=None, cancel=None, history=False,
             least_squares=False):
    """Minimize a scalar or atomic (value, inequalities, equalities) callback.

    g(x) <= 0, h(x) == 0, using the stated absolute feasibility tolerance.
    With least_squares=True, return the residual vector instead. The callback
    must be deterministic. Check result.feasible before using result.x.
    """
    box = _Box(bounds,integrality,binary,x0)
    budget = operator.index(max_evaluations)
    size = max(18,6*box.d) if population_size is None else operator.index(population_size)
    tol = float(constraint_tolerance)
    if budget<1 or size<4 or not math.isfinite(tol) or tol<0:
        raise ValueError("positive FE budget, population >= 4 and nonnegative finite tolerance required")
    if target is not None and not math.isfinite(target):
        raise ValueError("target must be finite")
    if not callable(objective) or (cancel is not None and not callable(cancel)):
        raise TypeError("invalid callback")
    book = _Ledger(box,objective,budget,tol,target,cancel,history,least_squares)
    try:
        status = _search(book,np.random.default_rng(seed),size)
    except _Stop as stop:
        status = str(stop)
    return book.result(status)
