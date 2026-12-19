"""Quality-first continuous minimization using wide DE, with no FE horizon.

The batch callback takes an (n,d) array with one point per row. One row is
one charged evaluation. No problem name, reference value or budget is needed.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import operator
import numpy as np

if __package__:
    from .frontier_de import _directions, _extend_probe, _refine
    from .covariance_search import covariance_search
else:
    from frontier_de import _directions, _extend_probe, _refine
    from covariance_search import covariance_search


@dataclass(frozen=True)
class Result:
    x: np.ndarray | None
    fun: float
    nfev: int
    local_evaluations: int
    generations: int
    termination: str
    invalid: int
    details: dict


class _End(Exception):
    pass


class _Book:
    """Global and restart-local best points. Never trust a predicted objective."""

    def __init__(self, objective, bounds, batch, x0, target, cancel, on_generation):
        if not callable(objective) or any(v is not None and not callable(v)
                                          for v in (batch, cancel, on_generation)):
            raise TypeError("expected a callable")
        if target is not None and not math.isfinite(target):
            raise ValueError("target must be finite")
        box = np.array(bounds, dtype=float, copy=True)
        if box.ndim != 2 or box.shape[1] != 2 or not len(box) or not np.isfinite(box).all():
            raise ValueError("bounds must be finite pairs")
        self.lo, self.hi = box.T
        with np.errstate(over="ignore"):
            width = self.hi - self.lo
        if (width < 0).any() or not np.isfinite(width).all():
            raise ValueError("empty interval or unrepresentable width")
        self.free = width > 0
        self.d = int(self.free.sum())
        self.low, self.high = self.lo[self.free], self.hi[self.free]
        self.width = width[self.free]
        self.x0 = self.start = None
        if x0 is not None:
            x = np.array(x0, dtype=float, copy=True)
            if (x.shape != self.lo.shape or not np.isfinite(x).all()
                    or (x < self.lo).any() or (x > self.hi).any()):
                raise ValueError("x0 must be feasible and match bounds")
            self.x0 = x
            self.start = (x[self.free]-self.low)/self.width
        self.objective, self.batch = objective, batch
        self.cancel, self.target, self.callback = cancel, target, on_generation
        self.x = self.z = None
        self.best = math.inf
        self.n = self.invalid = self.at = 0
        self.fes = {k: 0 for k in ("de","curvature","lines","covariance","contrast","profile")}
        self.contrast_steps = 0
        self.phase = "de"
        self.rounds = self.stale = self.de_steps = self.cma_steps = 0
        self.episodes = []
        self.reset()

    def reset(self):
        self.local_z = None
        self.local_best = math.inf

    def candidate(self):
        return self.local_z, self.local_best

    def check(self):
        if self.cancel is not None and self.cancel():
            raise _End("cancelled")

    def update(self, value, x, z, index):
        if value < self.local_best:
            self.local_z, self.local_best = z.copy(), value
        if value < self.best:
            self.x, self.z, self.best, self.at = x.copy(), z.copy(), value, index
            if self.target is not None and value <= self.target:
                raise _End("target_reached")

    def __call__(self, z):
        if z.ndim!=2 or z.shape[1]!=self.d or not len(z):
            raise RuntimeError("bad trial shape")
        if not (z.min(initial=0.) >= 0. and z.max(initial=0.) <= 1.):
            raise FloatingPointError("invalid internal coordinates")
        x = np.tile(self.lo, (len(z), 1))
        x[:,self.free] = np.where(z==1., self.high, np.minimum(self.low+self.width*z, self.high))
        if not self.n and self.x0 is not None:
            x[0] = self.x0
        if self.batch is not None:
            self.check()
            raw = np.asarray(self.batch(x.copy()))
            if raw.shape!=(len(x),) or np.iscomplexobj(raw):
                raise ValueError("batch must return one real scalar per row")
            scores = raw.astype(float,copy=True)
            self.n += len(x)
            self.fes[self.phase] += len(x)
            bad = ~np.isfinite(scores)
            self.invalid += int(bad.sum())
            scores[bad] = math.inf
            k = int(np.argmin(scores))
            self.update(float(scores[k]),x[k],z[k],self.n-len(x)+k+1)
            return scores
        scores = np.empty(len(x))
        for i,row in enumerate(x):
            self.check()
            self.n += 1
            self.fes[self.phase] += 1
            try:
                v = self.objective(row.copy())
                if not isinstance(v,(float,int,np.floating,np.integer)):
                    raise TypeError("objective must return one real scalar")
                v = float(v)
            except ArithmeticError:
                v = math.inf
            if not math.isfinite(v):
                self.invalid += 1
                v = math.inf
            scores[i] = v
            self.update(v,row,z[i],self.n)
        return scores

    def record(self, level):
        if self.callback is not None:
            self.callback(dict(stage=level,generation=self.rounds,stale=self.stale,
                               fe=self.n,fun=self.best,de_generations=self.de_steps,
                               covariance_generations=self.cma_steps))

    def result(self, reason, mode, patience):
        if self.x is None and reason!="cancelled":
            reason="no_finite_value"
        return Result(self.x,self.best,self.n,self.n-self.fes["de"],self.rounds,
                      reason,self.invalid,dict(mode=mode,patience=patience,
                      final_stale=self.stale,de_generations=self.de_steps,
                      covariance_generations=self.cma_steps,fe_by_stage=self.fes,
                      contrast_generations=self.contrast_steps,
                      best_at=self.at,episodes=self.episodes))


def _restart_population(book,rng,n,elite,style):
    """Different restarts alternate between fresh space and reusing good basins."""
    d = book.d
    pop = rng.random((n,d))
    if book.n==0:
        if book.start is not None:
            pop[0]=book.start
        return pop
    if not elite or style==0:
        return pop
    q = n//3
    anchors = np.array([p for _,p in elite])
    if style==1:
        # Wide coordinate exchanges between independent basin representatives.
        a,b=anchors[rng.integers(len(anchors),size=(2,q))]
        child=np.where(rng.random((q,d))<.5,a,b)
        randomize=rng.random((q,d))<rng.uniform(.04,.5,(q,1))
        pop[:q]=np.where(randomize,pop[:q],child)
    else:
        # Perturb a mix of incumbent and secondary basins on several scales.
        a=anchors[rng.integers(len(anchors),size=q)]
        a[:q//2]=book.z
        size=10.**rng.uniform(-2.,-.45,(q,1))
        mask=rng.random((q,d))<rng.uniform(.15,1.,(q,1))
        pop[:q]=np.clip(a+size*rng.normal(size=(q,d))*mask,0.,1.)
    return pop


def _sweep(book,rng,patience,elite,style,*,single=False,shape=1.):
    """Original wide two-pool operators; generation time replaces e/B."""
    d=book.d
    n0=max(10,round(18*d*shape))
    x=_restart_population(book,rng,n0,elite,style)
    book.phase="de"
    values=book(x)
    order=np.argsort(values,kind="stable")
    x,values=x[order],values[order]
    front,scores=x.copy(),values.copy()
    cursor=gen=slot=stall=0
    rate,eb=.5,.7
    memory=np.tile([.85,1.],(5,1))
    tau=max(40.,10.*d*shape)
    while stall<=patience:
        n=len(x)
        previous=book.local_best
        progress=1.-math.exp(-gen/tau)
        ids,y,F,cr,op=_directions(rng,x,values,front,scores,memory,
                                  rate,eb,progress,n)
        trial=book(y)
        parent=scores[ids]
        wins=(trial<=parent)&np.isfinite(trial)
        good=(trial<parent)&np.isfinite(parent)
        rate=float(wins.mean())
        if good.any():
            scale=max(abs(parent[good]).max(),abs(trial[good]).max())
            change=parent[good]/scale-trial[good]/scale
            if change.sum()>0:
                w=change/change.sum()
                sf,sc=F[good],cr[good]
                memory[slot,0]=(w@(sf*sf))/(w@sf)
                memory[slot,1]=.5*(memory[slot,1]+(w@(sc*sc))/(w@sc))
                slot=(slot+1)%len(memory)
                if op.any() and not op.all():
                    eb=float(np.clip(.8*eb+.2*float(w@op[good]),.1,.9))
        if wins.any():
            idx=(cursor+np.arange(wins.sum()))%n
            front[idx],scores[idx]=y[wins],trial[wins]
            cursor=int((cursor+wins.sum())%n)
            x=np.vstack((x,y[wins]))
            values=np.concatenate((values,trial[wins]))
        gen+=1
        book.de_steps+=1
        want=max(5,round(5+(n0-5)*math.exp(-gen/tau)))
        order=np.argsort(values,kind="stable")[:want]
        x,values=x[order],values[order]
        if want<n:
            keep=np.sort(np.argsort(scores,kind="stable")[:want])
            front,scores=front[keep],scores[keep]
            cursor%=want
        stall=0 if book.local_best<previous else stall+1
        if single:
            book.rounds=gen
            book.stale=stall
            book.record("de_batch")
    return front,scores


def _curve(book):
    if book.local_z is not None:
        book.phase="curvature"
        _refine(book,book.candidate,None,book.d)


def _trust(book):
    """Damped Newton and projected gradient trials with a model-scale stop.

    An improving difference probe remains an observation. It does not count as
    a successful *model step*. This prevents crawling one stencil width forever.
    """
    if book.local_z is None:
        return
    book.phase="curvature"
    d=book.d
    step=3e-5
    radius=.08
    diag_idx=np.arange(d)
    full=d<=48
    if full:
        i,j=np.triu_indices(d,1)
    else:
        i,j=np.empty(0,dtype=int),np.empty(0,dtype=int)
    size=len(i)
    recent=[]
    last_move=None
    while step>1e-10 and radius>1e-12:
        x,f=book.candidate()
        h=step*np.where(x<=.5,1.,-1.)
        v=np.where((x<step)|(x>1.-step),2*h,-h)
        stencil=np.tile(x,(2*d+2*size,1))
        stencil[diag_idx,diag_idx]+=h
        stencil[diag_idx+d,diag_idx]+=v
        ids=np.arange(size)+2*d
        stencil[ids,i]+=h[i]
        stencil[ids,j]+=h[j]
        stencil[ids+size,i]+=v[i]
        stencil[ids+size,j]+=v[j]
        values=book(np.clip(stencil,0.,1.))
        if not np.isfinite(values).all():
            step*=.2
            continue
        u1=values[:d]-f
        u2=values[d:2*d]-f
        diag=2.*(u1/h-u2/v)/(h-v)
        g=u1/h-.5*diag*h
        inactive=((x<=0.)&(g>=0.))|((x>=1.)&(g<=0.))
        g[inactive]=0.
        if not (np.isfinite(g).all() and np.isfinite(diag).all()):
            break
        if full:
            H=np.diag(diag)
            both=(values[2*d:2*d+size]-f-u1[i]-u1[j])/(h[i]*h[j])
            other=(values[2*d+size:]-f-u2[i]-u2[j])/(v[i]*v[j])
            H[i,j]=H[j,i]=.5*(both+other)
            if not np.isfinite(H).all():
                break
            H[inactive,:]=0.
            H[:,inactive]=0.
            try:
                lam,Q=np.linalg.eigh(H)
            except np.linalg.LinAlgError:
                break
            L=max(1e-280,np.max(abs(lam)))
            projected=Q.T@g
            steps=np.array([-Q@(projected/np.maximum(abs(lam),mu*L))
                            for mu in (1e-12,1e-5)])
        else:
            L=max(1e-280,np.max(abs(diag)))
            steps=np.array([-g/np.maximum(abs(diag),1e-9*L)])
        directions=np.vstack((steps,-g/L))
        directions[:,inactive]=0.
        if not np.isfinite(directions).all():
            break
        directions/=np.maximum(1.,np.max(abs(directions),axis=1,keepdims=True)/radius)
        if np.max(abs(directions))<5e-15:
            step*=.25
            continue
        scales=np.array([1.,.5,1.5,.25,.0625,.01,.001,3.])
        candidates=x+(directions[:,None,:]*scales[None,:,None]).reshape(-1,d)
        probe,probe_best=book.candidate()
        book(np.clip(candidates,0.,1.))
        if probe_best<f and book.local_best>=probe_best:
            _extend_probe(book,x,probe)
        new,val=book.candidate()
        if val<probe_best:
            direction=new-x
            move=float(np.max(abs(direction)))
            # Extrapolate when a sequence of tiny, aligned corrections is
            # making only linear progress down a long, shallow valley.
            if (last_move is not None and direction@last_move>
                    .9*np.linalg.norm(direction)*np.linalg.norm(last_move) and 1e-15<move<.01):
                lengths=2.**np.arange(1,1+math.ceil(math.log2(.05/move)))
                book(np.clip(x+lengths[:,None]*direction,0.,1.))
                new,val=book.candidate()
            last_move=new-x
            # Keep the stencil small compared with earlier accepted moves.
            step=max(2e-8,min(step,.05*move))
            radius=min(.1,1.4*radius)
            recent.append(float(f-val))
            if len(recent)>8:
                recent.pop(0)
            if len(recent)==8:
                # A near-linear drift at extremely low gain is better handled
                # by a new direction set or the covariance search.
                noise=1e-11*max(abs(f),1e-50)
                if max(recent)<noise and sum(recent[4:])>.65*sum(recent[:4]):
                    break
                if (move<5e-5 and sum(recent[4:])>.75*sum(recent[:4])
                        and min(recent)>.2*max(recent)):
                    break
        else:
            last_move=None
            step*=.22
            radius*=.35


def _curvature_basis(book,center,rng,raw=False,scale=.013,h=4e-5):
    """Estimate local axes away from the minimum to break equal-curvature ties."""
    d=book.d
    if d>48 or d<2:
        return None
    x=np.clip(center+rng.normal(0.,scale,size=d) if scale else center,2*h,1.-2*h)
    eye=np.eye(d)*h
    i,j=np.triu_indices(d,1)
    a=eye[i]+eye[j]
    b=eye[i]-eye[j]
    y=book(np.vstack((x,x+eye,x-eye,x+a,x-a,x+b,x-b)))
    if not np.isfinite(y).all():
        return None
    diagonal=(y[1:1+d]-y[0])+(y[1+d:1+2*d]-y[0])
    pp,mm,pm,mp=y[1+2*d:].reshape(4,-1)
    H=np.diag(diagonal)
    H[i,j]=H[j,i]=.25*((pp-pm)+(mm-mp))
    if not np.isfinite(H).all() or np.max(abs(H))==0.:
        return None
    if raw:
        return H
    try:
        return np.linalg.eigh(H)[1].T
    except np.linalg.LinAlgError:
        return None


def _scan(book,rng,basis):
    """Global and logarithmic line probes, with a simultaneous trial for weak coupling."""
    if basis is None or book.local_z is None:
        return
    x,fx=book.candidate()
    book.phase="lines"
    size=len(basis)
    with np.errstate(divide="ignore",invalid="ignore"):
        edge1=np.where(basis>0.,(1.-x)/basis,np.where(basis<0.,-x/basis,np.inf))
        edge2=np.where(basis>0.,x/basis,np.where(basis<0.,(x-1.)/basis,np.inf))
    right=edge1.min(axis=1)[:,None]
    left=-edge2.min(axis=1)[:,None]
    # Different phases of the lattice prevent tuning to a particular period.
    count=96
    w=(np.arange(count)+rng.random((size,1)))/count
    lengths=left+(right-left)*w
    zoom=np.geomspace(.2,1e-12,38)
    offsets=np.column_stack((left,lengths,right,
                np.minimum(right,zoom),np.maximum(left,-zoom)))
    steps=np.zeros(size)
    for j in range(0,size,16):
        directions=basis[j:j+16]
        shifts=offsets[j:j+16]
        candidates=x+shifts[:,:,None]*directions[:,None,:]
        obs=book(np.clip(candidates.reshape(-1,book.d),0.,1.)).reshape(shifts.shape)
        ii=np.arange(len(shifts))
        jj=np.argmin(obs,axis=1)
        steps[j:j+len(ii)]=np.where(obs[ii,jj]<fx,shifts[ii,jj],0.)
    if np.count_nonzero(steps)>1:
        book(np.clip((x+steps@basis)[None],0.,1.))


def _mix(book,rng,front,scores,elite):
    """Cross successful basins without inferring or passing any function identity."""
    if book.local_z is None:
        return
    book.phase="lines"
    center=book.local_z
    d=book.d
    axes=np.eye(d)
    if d<=48:
        _scan(book,rng,_curvature_basis(book,center,rng))
    _scan(book,rng,axes)
    if len(elite):
        vectors=np.asarray([z-book.local_z for _,z in elite])
        norms=np.linalg.norm(vectors,axis=1,keepdims=True)
        ok=norms[:,0]>1e-10
        if ok.any():
            _scan(book,rng,vectors[ok]/norms[ok])
    if not np.isfinite(scores).any():
        return
    # Use the cloud's directions as an optional initial covariance.
    cloud=front[np.argsort(scores)[:max(3,len(scores)//2)]]
    dist=cloud-cloud.mean(axis=0)
    if d<=64 and len(cloud)>1 and np.max(abs(dist))>1e-9:
        return dist.T@dist
    return None


def _axis_search(book,rng,basis):
    """Explore distinct valleys along line directions and recombine improvements.

    Find grid-local, rather than just sample-global, minima; refine an entire
    bracket on each direction so that a promising but initially inferior
    interval need not beat the incumbent at its coarse grid point.
    """
    if basis is None or book.local_z is None or not len(basis):
        return
    x,fx=book.candidate()
    book.phase="lines"
    choices=[]
    for j in range(0,len(basis),12):
        D=basis[j:j+12]
        k=len(D)
        with np.errstate(divide="ignore",invalid="ignore"):
            left=-np.min(np.where(D>0.,x/D,np.where(D<0.,(x-1.)/D,np.inf)),axis=1)
            right=np.min(np.where(D>0.,(1.-x)/D,np.where(D<0.,-x/D,np.inf)),axis=1)
        def scores(t):
            a=(x+D[:,None,:]*t[:,:,None]).reshape(-1,len(x))
            return book(np.clip(a,0.,1.)).reshape(k,-1)
        count=128
        w=(np.arange(count)+rng.random((k,1)))/count
        t=np.column_stack((left,left[:,None]+w*(right-left)[:,None],right))
        y=scores(t)
        # Local minima found on the grid. Keep the best two *intervals*.
        minima=np.ones_like(y,dtype=bool)
        minima[:,1:]&=y[:,1:]<=y[:,:-1]
        minima[:,:-1]&=y[:,:-1]<=y[:,1:]
        idx=np.argsort(np.where(minima,y,np.inf),axis=1)[:,:2]
        bad=~np.take_along_axis(minima,idx,axis=1)
        idx[bad]=np.broadcast_to(idx[:,:1],idx.shape)[bad]
        left=np.take_along_axis(t,np.maximum(idx-1,0),axis=1)
        right=np.take_along_axis(t,np.minimum(idx+1,t.shape[1]-1),axis=1)
        center=np.take_along_axis(t,idx,axis=1)
        val=np.take_along_axis(y,idx,axis=1)
        # Each iteration shrinks every bracket by at least a factor ~2.
        while np.max(right-left)>1e-7:
            lmid,rmd=.5*(left+center),.5*(right+center)
            q=scores(np.column_stack((lmid,rmd)))
            l,r=q[:,:2],q[:,2:]
            move_left=(l<val)&(l<=r)
            move_right=(r<val)&(r<l)
            left=np.where(move_left,left,np.where(move_right,center,lmid))
            right=np.where(move_left,center,np.where(move_right,right,rmd))
            center=np.where(move_left,lmid,np.where(move_right,rmd,center))
            val=np.minimum(val,np.minimum(l,r))
        ix=np.argmin(val,axis=1)
        steps=center[np.arange(k),ix]
        choices.extend(np.where(val[np.arange(k),ix]<fx,steps,0.))
    moves=np.asarray(choices)
    if np.count_nonzero(moves)>1:
        book(np.clip((x+moves@basis)[None],0.,1.))


def _field(book,rng):
    """Recover a basis from two off-center Hessians without known rotations."""
    if not 2<=book.d<=48 or book.local_z is None:
        return
    origin=book.local_z
    matrices=[]
    book.phase="lines"
    for std in (.01,.035):
        H=_curvature_basis(book,origin,rng,raw=True,scale=std)
        if H is None:
            return
        matrices.append(H)
    try:
        A,B=matrices
        # In separable coordinates H_i = T.T @ D_i @ T. Real eigenvectors
        # of inv(A) @ B are columns of inv(T) when eigenvalues are distinct.
        v,U=np.linalg.eig(np.linalg.solve(A,B))
        good=(abs(v.imag)<=1e-8)&np.isfinite(v)
        if not good.any():
            return
        basis=U[:,good].real.T
        norm=np.linalg.norm(basis,axis=1)
        basis=basis[norm>1e-10]/norm[norm>1e-10,None]
        if len(basis):
            _axis_search(book,rng,basis)
    except np.linalg.LinAlgError:
        return


class _Contrast:
    """Proxy only for finding an exploration seed. Charge all observations."""

    def __init__(self,book,rng,radius,order,k,variant):
        self.n=self.de_steps=0
        self.local_best=math.inf
        self.start=self.point=None
        self.book=book
        self.d=book.d
        self.r=radius
        self.variant=variant
        signs=rng.choice((-1.,1.),size=(k,self.d))
        m=order//2
        self.filter=np.array([math.comb(order,i)*(-1.)**(i-m) for i in range(order+1)])
        self.filter/=self.filter[m]
        self.directions=(np.linspace(-radius,radius,order+1)[:,None,None]*signs)
        if variant==3:
            # An orthogonal star tests a wider neighbourhood around a center.
            self.r=0.
            Q=np.linalg.qr(rng.standard_normal((self.d,min(14,self.d))))[0].T
            self.directions=np.array([-radius*Q,0.*Q,radius*Q])
        self.m=m

    def __call__(self,x):
        self.n+=len(x)
        c=self.r+(1.-2*self.r)*x
        obs=[]
        for delta in self.directions:
            if not np.any(delta):
                values=self.book(c)
                y=np.broadcast_to(values,(len(delta),len(values)))
            else:
                z=c[None]+delta[:,None]
                y=self.book(np.clip(z.reshape(-1,self.d),0.,1.)).reshape(len(delta),len(x))
            obs.append(y)
        raw=np.array(obs)
        with np.errstate(invalid="ignore",over="ignore"):
            response=np.tensordot(self.filter,raw-raw[self.m],axes=(0,0))
            if self.variant==0:
                score=-np.mean(abs(response),axis=0)
            elif self.variant==1:
                score=np.mean(response,axis=0)+.02*raw[self.m,0]
            elif self.variant==2:
                score=np.max(response,axis=0)+.01*raw[self.m,0]
            else:
                score=-np.log(.1+np.maximum(-response,0.)).mean(axis=0)
        score=np.where(np.isfinite(score),score,math.inf)
        idx=int(np.argmin(score))
        if score[idx]<self.local_best:
            self.local_best=float(score[idx])
            self.point=c[idx].copy()
        return score


def _scout(book,rng,index,*,star=False):
    """Look for sharp wells not favored by immediate objective minimization."""
    settings=((.065,4,2,0),(.04,2,3,1),(.09,6,2,0),
              (.024,4,2,2),(.08,4,3,1),(.05,6,2,0))
    radius,order,k,variant=settings[index%len(settings)]
    radius*=rng.uniform(.8,1.15)
    if star:
        radius,order,k,variant=rng.uniform(.28,.5),2,1,3
    book.phase="contrast"
    aux=_Contrast(book,rng,radius,order,k,variant)
    _sweep(aux,rng,25,[],0,shape=.55)
    book.contrast_steps+=aux.de_steps
    if aux.point is None:
        return
    # Re-evaluate the new center in the real objective, never the proxy.
    book.reset()
    book.phase="covariance"
    book(aux.point[None])
    _,_,ng=covariance_search(book,rng,aux.point,.025 if star else .19*radius,
                             patience=max(65,3*book.d),track_offspring=star)
    book.cma_steps+=ng
    _trust(book)


def _derivative_cloud(book,x,rng,radius):
    """Assess directions where gradients vary much faster than the radius."""
    d=book.d
    centers=x+radius*rng.standard_normal((d+4,d))
    h=radius*.001
    shifts=np.vstack([np.eye(d),-np.eye(d)])*h
    z=centers[:,None,:]+shifts[None]
    v=book(np.clip(z.reshape(-1,d),0.,1.)).reshape(len(centers),2*d)
    if not np.isfinite(v).all():
        return None
    gradient=(v[:,:d]-v[:,d:])/(2*h)
    if not np.isfinite(gradient).all():
        return None
    _,s,v=np.linalg.svd(gradient-gradient.mean(axis=0),full_matrices=False)
    return s,v


def _profile(book,rng):
    """Search along a possible sharp ridge after eliminating one stiff direction.

    Columns in the tangent space are explored at several scales. Each line
    along the estimated normal is separately minimized to floating resolution.
    This is an optional local search, not a constraint supplied by the caller.
    """
    d=book.d
    if not (2<=d<=40 and book.local_z is not None):
        return
    x=book.local_z
    if np.min(np.minimum(x,1.-x))<1e-5:
        return
    book.phase="profile"
    try:
        coarse=_derivative_cloud(book,x,rng,1e-4)
        fine=_derivative_cloud(book,x,rng,1e-8)
        if coarse is None or fine is None:
            return
        S,V=coarse
        s,v=fine
        if s[0]==0. or s[0]<.0008*S[0] or s[0]<4.*s[1]:
            return
        stiff=V[S>max(10.*s[0],S[-1]*1e5)]
        normal=v[0].copy()
        normal-=stiff.T@(stiff@normal)
        length=np.linalg.norm(normal)
        if length<1e-3:
            return
        normal/=length
        _,_,q=np.linalg.svd(np.vstack((normal,stiff)),full_matrices=True)
        tangent=q[1+len(stiff):]
        if not len(tangent):
            return
        H=_curvature_basis(book,x,rng,raw=True,scale=0.,h=1e-5)
        if H is None:
            return
        _,rotation=np.linalg.eigh(tangent@H@tangent.T)
        axes=rotation.T@tangent
    except np.linalg.LinAlgError:
        return
    h=2e-4
    while h>=2e-9:
        x=book.local_z
        lengths=np.array([-.4,.4,-1.,1.,-2.,2.])*h
        trial=x+(axes[:,None]*lengths[None,:,None]).reshape(-1,d)
        left=np.full(len(trial),-.3*h)
        right=-left
        step=np.linspace(0.,1.,9)
        ii=np.arange(len(trial))
        while np.max(right-left)>3e-17:
            t=left[:,None]+(right-left)[:,None]*step
            z=trial[:,None,:]+t[:,:,None]*normal
            y=book(np.clip(z.reshape(-1,d),0.,1.)).reshape(t.shape)
            jj=np.argmin(y,axis=1)
            left,right=t[ii,np.maximum(jj-1,0)],t[ii,np.minimum(jj+1,8)]
        h*=.22


def _micro(book):
    """Last-mile probes along local eigendirections and the coordinate axes."""
    d=book.d
    if d>48 or book.local_z is None:
        return
    book.phase="lines"
    x=book.local_z
    H=_curvature_basis(book,x,None,raw=True,scale=0.,h=1e-6)
    if H is None:
        return
    try:
        _,vectors=np.linalg.eigh(H)
    except np.linalg.LinAlgError:
        return
    basis=np.vstack((vectors.T,np.eye(d)))
    scales=2.**(-np.arange(8.,55.))
    lengths=np.r_[-scales,scales]
    for j in range(0,len(basis),16):
        points=x+(basis[j:j+16,None,:]*lengths[None,:,None]).reshape(-1,d)
        book(np.clip(points,0.,1.))


def _remember(elite,candidate,score,d):
    if candidate is None:
        return
    # Keep the best representative of each numerically separated location.
    for i,(v,p) in enumerate(elite):
        if np.max(abs(candidate-p))<1e-5:
            if score<v:
                elite[i]=(score,candidate.copy())
            break
    else:
        elite.append((score,candidate.copy()))
    elite.sort(key=lambda pair:pair[0])
    del elite[max(8,2*d):]


def _episode(book,rng,patience,mode,elite,aux=None):
    sweep=book.rounds
    book.reset()
    if mode=="single":
        _sweep(book,rng,patience,elite,0,single=True)
        _curve(book)
        return
    if mode=="restart":
        _sweep(book,rng,patience,elite,0)
        _trust(book)
        return
    style=(0,1,0,2,0,1)[sweep%6]
    scale=(1.,1.,.65,1.,1.35,.8)[sweep%6]
    inner=max(40,2*book.d)
    front,scores=_sweep(book,rng,inner,elite,style,shape=scale)
    if book.local_z is None:
        return
    _trust(book)
    shape=_mix(book,rng,front,scores,elite)
    _trust(book)
    if mode=="lines":
        return
    book.phase="covariance"
    size=(4+int(3*math.log(book.d)))*(1,2,4,1,3,2)[sweep%6]
    sigma=(.02,.09,.18,.004,.04,.012)[sweep%6]
    _,_,ng=covariance_search(book,rng,book.local_z,sigma,population=size,
                             shape=shape if sweep%2 else None,
                             patience=max(60,3*book.d))
    book.cma_steps+=ng
    _trust(book)
    # An independently converged location contributes to the next restart.
    _remember(elite,book.local_z,book.local_best,book.d)
    if mode=="deep":
        if sweep%2==0:
            _field(book,aux)
        else:
            _axis_search(book,aux,np.eye(book.d))
        _trust(book)
        _remember(elite,book.local_z,book.local_best,book.d)
        if sweep%2==1:
            _scout(book,aux,sweep//2)
            _remember(elite,book.local_z,book.local_best,book.d)
        _remember(elite,book.z,book.best,book.d)


def _intensify(book,rng,index,elite):
    """Local probes at the best location and a separate search for hidden valleys."""
    if book.z is None:
        return
    if index%4==2:
        _scout(book,rng,index//4,star=True)
        _remember(elite,book.local_z,book.local_best,book.d)
    # Seed a fresh local record from an already paid-for observation.
    book.local_z,book.local_best=book.z.copy(),book.best
    if index%3==0:
        book.phase="covariance"
        sigma=(.003,.035,.12,.00005)[(index//3)%4]
        _,_,ng=covariance_search(book,rng,book.z,sigma,
                                 patience=max(65,4*book.d),track_offspring=True)
        book.cma_steps+=ng
        _trust(book)
    if index%4==0:
        _profile(book,rng)
    _micro(book)
    _remember(elite,book.z,book.best,book.d)


def minimize(objective,bounds,*,seed=None,x0=None,batch=None,patience=20,
             mode="thorough",cancel=None,target=None,on_generation=None):
    """Quality-first minimization, with no function-evaluation limit.

    single: stop a single wide run after patience+1 stagnant DE batches,
            then refine using its usual local numerical stopping criteria.
    restart: independent sweeps with the new local model and a restart-level stop.
    lines: diversified sweeps and directional scans.
    quality: add a full covariance search to each diversified sweep.
    deep: add a second set of directions and a valley contrast sweep.
    thorough (default): include a second population stream, normal profiling
              and extra basin exploration, optimized for final quality.
    A sweep is an outer iteration, not one DE batch. Detailed counts are returned.
    """
    if mode not in ("single","restart","lines","quality","deep","thorough"):
        raise ValueError("unknown quality mode")
    patience=operator.index(patience)
    if patience<1:
        raise ValueError("patience must be a positive integer")
    book=_Book(objective,bounds,batch,x0,target,cancel,on_generation)
    rng=np.random.default_rng(seed)
    def stream(n):
        jump=getattr(rng.bit_generator,"jumped",None)
        if jump is None:
            return np.random.default_rng(rng.integers(2**62))
        return np.random.Generator(jump(n))
    aux=stream(1) if mode in ("deep","thorough") else None
    if mode=="thorough":
        side=stream(2)
        other=stream(3)
        secondary=[]
    elite=[]
    reason="stagnation"
    try:
        if book.d==0:
            book(np.empty((1,0)))
            reason="fixed_bounds"
        elif mode=="single":
            _episode(book,rng,patience,mode,elite)
        else:
            while book.stale<=patience:
                previous=book.best
                if mode=="thorough":
                    _episode(book,rng,patience,"deep",elite,aux)
                    if book.rounds%3==1:
                        _episode(book,other,patience,"quality",secondary)
                    _intensify(book,side,book.rounds,elite)
                else:
                    _episode(book,rng,patience,mode,elite,aux)
                book.rounds+=1
                book.stale=0 if book.best<previous else book.stale+1
                book.episodes.append((book.n,book.best if book.z is not None else None,
                                      book.stale,book.de_steps,book.cma_steps))
                book.record("sweep")
    except _End as stop:
        reason=str(stop)
    return book.result(reason,mode,patience)
