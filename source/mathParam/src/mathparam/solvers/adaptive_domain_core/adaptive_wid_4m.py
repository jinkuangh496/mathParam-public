"""Adaptive Wid 4M. Quality-oriented minimization with a hard ceiling.

Every evaluated vector is counted, including incomplete batches, probes,
restarts and local refinements. No reference point or known score is needed.
"""
from __future__ import annotations
from dataclasses import replace
import math
import operator
import numpy as np

if __package__:
    from . import adaptive_wid_quality as full
    from . import regional_search as region
    from . import ridge_search as ridge
else:
    import adaptive_wid_quality as full
    import regional_search as region
    import ridge_search as ridge

NAME="adaptive_wid_4m"
LIMIT=4_000_000
wide=full.wide
w=wide.w
BatchStop=w._End
mix=wide.adaptive
geometry=wide.space
prior=full.primary.prior


def minimize_typed(objective,bounds,*,max_evaluations=LIMIT,**options):
    """Typed scalar, raw constraints or least-squares residuals, with the same cap."""
    if __package__:
        from .typed_4m import minimize as solve
    else:
        from typed_4m import minimize as solve
    return solve(objective,bounds,max_evaluations=max_evaluations,**options)


class _Slice(Exception):
    pass


class _Ledger(wide._Check):
    def __init__(self,fn,box,batch,start,target,cancel,limit):
        super().__init__(fn,box,batch,start,target,cancel)
        self.limit=self.stop=limit
        self.fes.update(powell=0,multistart=0,grid=0,projection=0,interactions=0,sections=0,
                        block_local=0,block_de=0,block_covariance=0,agreement=0,projected_de=0)
        self.powell_steps=0
        self.phases=[]
        self.diagnostics={}
        self.begin((None,math.inf))

    def begin(self,point):
        self.local_z,self.local_best=point
        self.attempt_best=math.inf
        self.attempt_z=None

    def update(self,value,x,z,index):
        if value<self.attempt_best:
            self.attempt_z,self.attempt_best=z.copy(),value
        super().update(value,x,z,index)

    def _take(self,points,evaluate):
        remaining=self.stop-self.n
        if remaining>0:
            y=evaluate(points[:remaining])
            if len(points)<=remaining:
                return y
        if self.n>=self.limit:
            raise w._End("evaluation_limit")
        raise _Slice

    def __call__(self,z):
        return self._take(z,super().__call__)

    def actual(self,x):
        return self._take(x,super().actual)

    def part(self,name,allow,fn,*args):
        start,old=self.n,self.stop
        self.stop=min(old,self.n+max(0,int(allow)))
        complete=False
        try:
            if self.stop<=start:
                if self.n>=self.limit:
                    raise w._End("evaluation_limit")
                return None
            answer=fn(*args)
            complete=True
            return answer
        except _Slice:
            return None
        finally:
            self.stop=old
            if self.n>start:
                self.phases.append(dict(name=name,fe=self.n-start,total=self.n,complete=complete,
                    fun=None if self.x is None else float(self.best)))

    def incumbent(self):
        self.begin((self.z,self.best))


def _stream(seed,tag):
    rng=np.random.default_rng(seed)
    jump=getattr(rng.bit_generator,"jumped",None)
    return np.random.Generator(jump(tag)) if jump is not None else rng


def _round(book,rng,elite,parts,selectors,notice,first):
    i=book.rounds
    streams=[np.random.default_rng(int(s)) for s in rng.integers(2**62,size=14)]
    book.begin((None,math.inf))
    w._sweep(book,streams[0],max(40,2*book.d),elite,(0,1,0,2)[i%4],
             shape=(1.,1.,.75,1.3)[i%4])
    if book.z is None:
        return
    if not parts:
        parts.extend(region.groups(book,streams[1]))
    if first and len(parts)>1:
        book.incumbent()
        w._trust(book)
        w._micro(book)
        w._remember(elite,book.z,book.best,book.d)
        return
    anchor=book.candidate() if book.local_z is not None else (book.z,book.best)
    basin=mix._decision(book,selectors[0],streams[2:8],elite,parts,anchor,"explore",notice)
    if i%3!=1:
        basin=book.z,book.best
    chosen=mix._decision(book,selectors[1],streams[8:],elite,parts,basin,"refine",notice)
    book.begin(chosen)
    w._trust(book)
    w._micro(book)
    w._remember(elite,book.local_z,book.local_best,book.d)
    w._remember(elite,book.z,book.best,book.d)


def _project(book,seed):
    # The measured geometry selects the search direction. No metadata is used.
    if not 6<=book.d<=36:
        return
    rng=np.random.default_rng(wide._seeds(seed)[1])
    book.phase="jump"
    estimate=geometry._jumps(book)
    alternative=False
    signal="jump"
    if estimate is not None:
        alt,ranks=prior._confirm(book,len(estimate[1]))
        book.diagnostics["tangent_ranks"]=ranks
        if alt is not None:
            estimate=alt
            rng=_stream(seed,11)
            alternative=True
    elif book.d>=10:
        book.phase=signal="cubic"
        estimate=geometry._cubic(book,rng)
        if estimate is None and book.d>10:
            rng=_stream(seed,23)
            errors=[]
            estimate=full._recover(book,rng,errors)
            book.diagnostics["screen"]=errors
            signal="expanded"
    if estimate is None:
        book.diagnostics["signal"]="none"
        return
    center,U=estimate
    book.diagnostics.update(signal=signal,dimension=len(U),consensus=alternative)
    book.phase="subspace"
    geometry._projected(book,center,U,rng)
    if alternative and len(U):
        for _ in range(5):
            original=book.best
            prior._verify_region(book,center,U,rng)
            if book.best>=original:
                break
    wide._fine(book)


def _blocks(book,parts,rng,first):
    for j in rng.permutation(len(parts)):
        idx=parts[j]
        if len(idx)>16 or (not first and len(idx)==1):
            continue
        prior.blocks._refit(book,idx,rng,first)
    wide._fine(book)


def _smooth(book,rng):
    # Fresh local models anchored at the box centre and independent starts.
    for i in range(min(24,book.d+4)):
        book.reset()
        z=np.full(book.d,.5) if i==0 else rng.random(book.d)
        book.phase="multistart"
        book(z[None])
        w._trust(book)
    book.incumbent()


def _scatter(book,parts,rng):
    # On noisy-looking small blocks, first look for unusually deep valleys
    # independently of the current local well. Do not assume separability.
    book.phase="sections"
    for cols in sorted(parts,key=len):
        if not 2<=len(cols)<=9:
            continue
        book.incumbent()
        sub=region.Section(book,cols)
        if not wide.shape._active(sub,rng):
            continue
        if ridge._basis(sub,rng,sub.local_z) is not None:
            continue
        start=sub.local_best
        for _ in range(32):
            sub(rng.random((4096,sub.d)))
        if sub.local_best<start:
            w._trust(sub)
            _,_,steps=w.covariance_search(sub,rng,sub.local_z,.027,
                   patience=90,track_offspring=True)
            book.cma_steps+=steps
            w._trust(sub)
            w._micro(sub)
    book.incumbent()



def _line_floor(sub,points,normal,radius,rng):
    """Short independent searches on parallel lines with a final roundoff check."""
    left=np.full(len(points),-radius)
    right=-left
    def value(t):
        return sub(np.clip(points+t[:,None]*normal,0.,1.))
    p=.3819660112501051
    u=left+p*(right-left)
    v=right-p*(right-left)
    a,b=value(u),value(v)
    for _ in range(78):
        keep=a<=b
        left,right=np.where(keep,left,u),np.where(keep,v,right)
        if np.max(right-left)<1.e-16:
            break
        y=np.where(keep,left+p*(right-left),right-p*(right-left))
        fy=value(y)
        u,v=np.where(keep,y,v),np.where(keep,u,y)
        a,b=np.where(keep,fy,b),np.where(keep,a,fy)
    t=np.where(a<=b,u,v)
    sites=points+t[:,None]*normal
    jitter=rng.normal(size=(len(t),96,sub.d))*np.geomspace(4.e-17,1.5e-15,96)[None,:,None]
    y=sub(np.clip((sites[:,None]+jitter).reshape(-1,sub.d),0.,1.))
    return np.minimum(np.minimum(a,b),np.min(y.reshape(len(t),-1),axis=1))



def _joint(sub,rng,h,frame):
    normal,T=frame
    size=len(T)
    x,f=sub.candidate()
    i,j=np.triu_indices(size,1)
    directions=np.vstack((T,-T,T[i]+T[j],-T[i]-T[j],T[i]-T[j],T[j]-T[i]))
    v=_line_floor(sub,x+h*directions,normal,.5*h,rng)
    y=ridge._differences(v,f)
    if y is None:
        return
    up,down=y[:size],y[size:2*size]
    g=.5*(up-down)
    H=np.diag(up+down)
    a,b,c,d=y[2*size:].reshape(4,-1)
    H[i,j]=H[j,i]=.25*(a+b-c-d)
    try:
        L,Q=np.linalg.eigh(H)
    except np.linalg.LinAlgError:
        return
    scale=np.max(abs(L))
    if scale<1.e-100:
        return
    steps=[]
    for cutoff in (1.e-13,1.e-9,1.e-4):
        change=-h*(Q@((Q.T@g)/np.maximum(abs(L),cutoff*scale)))@T
        change/=max(1.,np.max(abs(change))/.01)
        factors=np.array([1.,.5,1.2,.75,.25,.05])
        steps.extend(factors[:,None]*change)
    _line_floor(sub,x+steps,normal,max(h,np.max(abs(np.array(steps)))),rng)


def _gentle(sub,rng):
    x=sub.local_z
    m=sub.d
    if m<4 or np.min(np.minimum(x,1.-x))<1.e-4:
        return
    offsets=rng.standard_normal((8*m,m))
    scale=3.e-6
    points=x+offsets*scale
    h=2.e-10
    steps=np.vstack((np.eye(m),-np.eye(m)))*h
    y=sub(np.clip((points[:,None]+steps).reshape(-1,m),0.,1.)).reshape(-1,2*m)
    if not np.isfinite(y).all():
        return
    g=y[:,:m]-y[:,m:]
    g/=max(np.max(abs(g)),1.e-250)
    F=np.column_stack((np.ones(len(points)),offsets))
    try:
        remainder=g-F@np.linalg.lstsq(F,g,rcond=1.e-10)[0]
        _,s,V=np.linalg.svd(remainder,full_matrices=False)
    except np.linalg.LinAlgError:
        return
    if s[0]<1.e-10:
        return
    ratio=s[:-1]/np.maximum(s[1:],s[0]*1.e-14)
    idx=int(np.argmax(ratio))+1
    if ratio[idx-1]<25. or idx>=m:
        return
    directions=V[idx:]
    for h in (5.e-5,1.e-5,2.e-6,5.e-7,1.e-7):
        x,f=sub.candidate()
        trial=np.vstack((directions,-directions))
        scores=sub(np.clip(x+h*trial,0.,1.))
        delta=ridge._differences(scores,f)
        if delta is None:continue
        a,b=np.split(delta,2)
        shift=np.clip(.5*(b-a)/np.maximum(a+b,.0001),-4.,4.)
        steps=h*shift[:,None]*directions
        sub(np.clip(x+np.vstack((steps,np.outer([1.,.5,1.5,.75],steps.sum(axis=0)))),0.,1.))

def _tangent(book,parts,rng):
    """Refit steep normal coordinates at every tangent trial."""
    for cols in sorted(parts,key=len):
        if not 2<=len(cols)<=24:
            continue
        book.phase="projection"
        book.incumbent()
        sub=region.Section(book,cols)
        frame=ridge._basis(sub,rng,sub.local_z)
        if frame is None:
            continue
        _gentle(sub,rng)
        if 7<=len(cols)<=16:
            for h in (8.e-5,1.e-5):
                _joint(sub,rng,h,frame)
                update=ridge._basis(sub,rng,sub.local_z)
                if update is not None:frame=update
        for k,h in enumerate(np.geomspace(.004,2.e-11,24)):
            normal,axes=frame
            c,y=sub.candidate()
            m=len(axes)
            trial=c+h*np.vstack((axes,-axes))
            observed=_line_floor(sub,trial,normal,.55*h,rng)
            delta=ridge._differences(observed,y)
            if delta is None:
                continue
            u,v=np.split(delta,2)
            den=u+v
            scale=np.maximum(abs(u)+abs(v),1.e-14)
            good=den>.0001*scale
            offsets=np.zeros(m)
            offsets[good]=np.clip(.5*(v[good]-u[good])/den[good],-3.,3.)
            shifts=offsets[:,None]*axes
            combined=shifts.sum(axis=0)
            factors=np.array([1.,.5,1.5,.8,.25,1.1,2.])
            lines=np.vstack((factors[:,None]*combined,shifts[good]))
            _line_floor(sub,c+h*lines,normal,.65*h,rng)
            if sub.local_best<y:
                update=ridge._basis(sub,rng,sub.local_z)
                if update is not None:
                    frame=update
        w._micro(sub)
    book.incumbent()

def _weak_plane(book,parts,rng):
    """Find flat directions masked by other coordinates with a sharp local cusp."""
    book.phase="projection"
    for indices in parts:
        if not 2<=len(indices)<=36:
            continue
        book.incumbent()
        probe=region.Section(book,indices)
        x,f=probe.candidate()
        step=2.e-7
        eye=np.eye(probe.d)
        directions=np.vstack((eye,-eye))
        vals=probe(np.clip(x+step*np.vstack((directions,2.*directions)),0.,1.))
        with np.errstate(over="ignore",invalid="ignore"):
            small,large=np.split(vals-f,2)
            linear=(small>2.e-12*max(abs(f),1.e-12))&(abs(large-2.*small)<.006*small)
        cols=indices[linear[:probe.d]&linear[probe.d:]]
        if len(cols)<2 or len(cols)>18:
            continue
        book.incumbent()
        sub=region.Section(book,cols)
        m=len(cols)
        for spread in (1.e-5,4.e-5,2.e-6):
            origin=sub.local_z
            if np.min(np.minimum(origin,1.-origin))<6.*spread:
                continue
            dx=rng.normal(size=(max(64,12*m),m))
            points=origin+spread*dx
            trial=points[:,None]+np.vstack((np.eye(m),-np.eye(m)))[None]*(.001*spread)
            y=sub(np.clip(trial.reshape(-1,m),0.,1.)).reshape(len(dx),2*m)
            if not np.isfinite(y).all():
                continue
            y/=max(1.e-250,np.max(abs(y)))
            G=y[:,:m]-y[:,m:]
            F=np.column_stack((np.ones(len(dx)),dx))
            try:
                residual=G-F@np.linalg.lstsq(F,G,rcond=1.e-10)[0]
                _,s,U=np.linalg.svd(residual,full_matrices=False)
            except np.linalg.LinAlgError:
                continue
            if s[0]<1.e-15:
                continue
            jumps=s[:-1]/np.maximum(s[1:],s[0]*1.e-13)
            k=int(jumps.argmax())+1
            if jumps[k-1]<50.:
                continue
            basis=U[k:]
            for radius in (5e-4,1.e-4,2.e-5,5.e-6,1.e-6,2.e-7,5.e-8):
                x,f=sub.candidate()
                values=sub(np.clip(x+radius*np.vstack((basis,-basis)),0.,1.))
                change=ridge._differences(values,f)
                if change is None:continue
                u,v=np.split(change,2)
                lengths=np.clip(.5*(v-u)/np.maximum(u+v,.0001),-4.,4.)
                steps=radius*lengths[:,None]*basis
                candidates=np.vstack((steps,np.outer([1.,.5,1.5,.75,.25],steps.sum(axis=0))))
                sub(np.clip(x+candidates,0.,1.))
    book.incumbent()

def _finish(book):
    book.incumbent()
    w._trust(book)
    w._micro(book)
    wide._fine(book)


def minimize(objective,bounds,*,max_evaluations=LIMIT,seed=None,x0=None,batch=None,patience=20,
             policy="adaptive",exploration=.30,discount=.90,beta=6.,cost_exponent=0.,
             on_decision=None,on_generation=None,cancel=None,target=None):
    """Minimize on finite real intervals. max_evaluations can be lowered.

    The solver stops on stagnation, exhaustion of the allowance or
    completion of the planned checks. Unused room is not padded.
    A supplied target or cancellation callback can shorten a run. Batches
    are clipped to available evaluations before calling the host.
    """
    if isinstance(max_evaluations,(bool,np.bool_)):
        raise TypeError("max_evaluations must be an integer")
    B=operator.index(max_evaluations)
    if not 1<=B<=LIMIT:
        raise ValueError("max_evaluations must be in 1..4000000")
    patience=operator.index(patience)
    if patience<1 or policy not in ("adaptive","uniform"):
        raise ValueError("invalid patience or policy")
    if not (1.e-8<=exploration<=1. and 0.<discount<=1. and 0.<=beta<=80. and 0.<=cost_exponent<=1.):
        raise ValueError("invalid selection settings")
    for cb in (on_decision,on_generation):
        if cb is not None and not callable(cb):
            raise TypeError("expected a callable")
    book=_Ledger(objective,bounds,batch,x0,target,cancel,B)
    d=book.d
    selectors=[mix.base._Selector(names,policy,exploration,discount,beta,cost_exponent)
               for names in (mix.EXPLORE,mix.REFINE)]
    elite=[]
    parts=[]
    rng=np.random.default_rng(seed)
    subrng=_stream(seed,7)
    seeds=wide._seeds(seed)
    reason="stagnation"

    def decision(event):
        if on_decision is not None:
            on_decision(dict(event,phase="portfolio",total=book.n))

    def cycle(name,allow,fn,*args):
        before=book.best
        old=book.n
        book.part(name,allow,fn,*args)
        if book.n==old:
            return False
        book.rounds+=1
        book.stale=0 if book.best<before else book.stale+1
        if on_generation is not None:
            on_generation(dict(stage=name,phase=name,generation=book.rounds,fe=book.n,
                     fun=book.best,stale=book.stale))
        return True

    try:
        if not d:
            book.part("fixed",B,book,np.empty((1,0)))
            reason="fixed_bounds"
        else:
            reserve=min(B//10,max(500,420*d+45*d*d))
            warm=min(B-reserve,int((.25 if B>=3000000 else .12)*B))
            if B<max(25000,150*d*d):
                warm=B-reserve
            while book.n<warm and book.stale<=patience:
                cycle("portfolio",warm-book.n,_round,book,rng,elite,parts,selectors,decision,True)
                if len(parts)>1:
                    break
            if book.z is not None:
                book.incumbent()
                if not parts:
                    parts.extend(book.part("group",min(B//12,10000),region.groups,book,subrng) or
                                 [np.arange(d)])
                start_score=book.best
                if len(parts)>1:
                    reserve=max(reserve,int(B*.065))
                    book.part("blocks",min(B*.35,B-reserve-book.n),_blocks,book,parts,subrng,True)
                    book.part("scatter",min(B*.075,B-reserve-book.n),_scatter,book,parts,_stream(seed,27))
                    book.incumbent()
                    book.part("symmetry",min(B*.13,B-reserve-book.n),wide.shape.symmetry_search,book,np.random.default_rng(seeds[0]),parts)
                    book.incumbent()
                    book.part("projection",min(B*.16,B-reserve-book.n),ridge.variable_projection,book,subrng,parts)
                else:
                    book.part("geometry",min(B*(.49 if B>=3000000 else .87),B-reserve-book.n),_project,book,seed)
                    book.incumbent()
                    book.diagnostics["frequency"]=book.part("frequency",min(B*.28,B-reserve-book.n),
                            wide.shape.frequency_search,book,np.random.default_rng(seeds[2]))
                    if (book.d>=2 and book.d<=36 and not book.diagnostics.get("frequency")
                            and book.diagnostics.get("signal","none")=="none"):
                        book.part("starts",min(B*.18,B-reserve-book.n),_smooth,book,_stream(seed,31))
                book.part("resolve",min(B*.025,B-reserve-book.n),wide._fine,book)
                if book.best<start_score:
                    book.stale=0
                w._remember(elite,book.z,book.best,d)
            while book.n<B-reserve and book.stale<=patience:
                if len(parts)>1 and book.rounds%2:
                    if cycle("blocks",B-reserve-book.n,_blocks,book,parts,subrng,False):
                        continue
                cycle("portfolio",B-reserve-book.n,_round,book,rng,elite,parts,selectors,decision,False)
            # A reserved local pass needs an incumbent. If the initial
            # observations were all invalid, try a fresh region instead.
            while book.z is None and book.n<B and book.stale<=patience:
                book.phase="de"
                size=min(B-book.n,256)
                book.part("recover",size,book,rng.random((size,d)))
            if book.z is not None:
                previous=book.best
                if len(parts)>1:
                    book.part("weak",min(B*.006,B-book.n-max(100,d*300)),_weak_plane,book,parts,_stream(seed,41))
                    book.part("tangent",min(B*.06,B-book.n-max(100,d*300)),_tangent,book,parts,_stream(seed,37))
                book.part("polish",B-book.n,_finish,book)
                if book.best<previous:
                    book.stale=0
            if book.n>=B:
                reason="evaluation_limit"
            elif book.stale<=patience:
                reason="schedule_complete"
    except w._End as stop:
        reason=str(stop)
    if book.x is not None and not math.isfinite(book.best):
        raise ArithmeticError("inconsistent best score")
    if book.n!=sum(book.fes.values()) or book.n!=sum(s["fe"] for s in book.phases) or book.n>B:
        raise RuntimeError("inconsistent objective call accounting")
    r=book.result(reason,NAME,patience)
    nonlocal_fe=sum(book.fes[k] for k in ("de","projected_de","block_de","contrast","frequency","multistart","grid"))
    r=replace(r,local_evaluations=book.n-nonlocal_fe)
    ids=np.flatnonzero(book.free)
    r.details.update(max_evaluations=B,policy=policy,phases=book.phases,structural=book.diagnostics,
                     operators=dict(explore=selectors[0].report(),refine=selectors[1].report()),
                     groups=[ids[x].tolist() for x in parts])
    return r
