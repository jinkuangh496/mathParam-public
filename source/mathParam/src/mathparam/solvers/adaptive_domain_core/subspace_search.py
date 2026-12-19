"""Black-box subspace estimators for objectives with localized regimes.

Neither a regime count nor any center is an input. Two different signals are
used: modulation of a detected jump, and deviations from quadratic behavior
on spheres. A proposed subspace never changes the objective or variable box.
"""
from __future__ import annotations
import itertools
import math
import numpy as np

if __package__:
    from . import wide_quality as w
    from . import regional_search as reg
else:
    import wide_quality as w
    import regional_search as reg


def _edges(book, origins, axes, lo, hi, steps):
    """Bracket a persistent discontinuity. Input segments lie in the box."""
    a = np.broadcast_to(lo, (len(origins),))
    b = np.broadcast_to(hi, (len(origins),))
    nodes = np.linspace(0., 1., 9)
    i = np.arange(len(origins))
    for _ in range(steps):
        t = a[:, None]+(b-a)[:, None]*nodes
        pts = origins[:, None, :]+t[:, :, None]*axes[:, None, :]
        y = book(np.clip(pts.reshape(-1, book.d), 0., 1.)).reshape(t.shape)
        with np.errstate(invalid="ignore", over="ignore"):
            dy = np.diff(y, axis=1)
        dy[~np.isfinite(dy)] = 0.
        j = np.argmax(abs(dy), axis=1)
        a, b = t[i, j], t[i, j+1]
    return .5*(a+b), dy[i,j]


def _discontinuities(book):
    d = book.d
    eye = np.eye(d)
    grid = np.linspace(-.32, .32, 513)
    point = np.full(d, .5)
    X = point+eye[:, None, :]*grid[None, :, None]
    values = book(X.reshape(-1, d)).reshape(d, -1)
    if not np.isfinite(values).all() or np.max(values) == np.min(values):
        return
    mag = max(1.e-250, np.max(abs(values)))
    normalized = values/mag
    delta = np.diff(normalized, axis=1)
    score = np.minimum(abs(delta[:, 1:-1]-delta[:, :-2]),
                       abs(delta[:, 1:-1]-delta[:, 2:]))
    r, j = np.unravel_index(np.argsort(-score, axis=None)[:5*d], score.shape)
    j += 1
    start = np.tile(point, (len(r), 1))
    t, height = _edges(book, start, eye[r], grid[j], grid[j+1], 15)
    signal = abs(height)/mag
    visible = ((signal > .005*score[r,j-1]) &
               (signal > 5.e-13*np.ptp(normalized)) & (signal > 2.e-14))
    for i, shift, jump in zip(r[visible], t[visible], height[visible], strict=True):
        yield i, point+shift*eye[i], jump


def _plane(book, position, axis, height):
    """Estimate the normal from changes in the crossing location."""
    eye = np.eye(book.d)
    basis = np.delete(eye, axis, axis=0)
    directions = np.vstack((basis,-basis))
    line = np.tile(eye[axis], (len(directions), 1))
    h = 1.e-7
    t, y = _edges(book, position+h*directions, line, -14*h, 14*h, 13)
    if np.min(abs(y)) < .8*abs(height):
        return None
    a,b = np.split(t,2)
    n = np.insert(-(a-b)/(2*h),axis,1.)
    n /= np.linalg.norm(n)
    for h in (.00005,.0003):
        q = position+h*(directions-(directions@n)[:,None]*n)
        normals = np.tile(n,(len(q),1))
        t, y = _edges(book,q,normals,-2.e-7,2.e-7,11)
        if np.min(abs(y)) < .5*abs(height):
            return None
        a,b = np.split(q+t[:,None]*normals,2)
        try:
            _,_,vt = np.linalg.svd(a-b,full_matrices=True)
        except np.linalg.LinAlgError:
            return None
        n = vt[-1]
    return n


def _height(book, x, normal):
    # Quadratic extrapolation of the two one-sided values to the same plane.
    differences = []
    for scale in (1.,2.,3.):
        v = scale*2.e-8*normal
        a,b = np.split(book(np.vstack((x+v,x-v))),2)
        if not (np.isfinite(a).all() and np.isfinite(b).all()):
            return None
        differences.append(a-b)
    return 3.*(differences[0]-differences[1])+differences[2]


def _tangent_frame(book, x, normal):
    """Find a spectral gap after subtracting an isotropic tangential Hessian."""
    try:
        q = np.linalg.svd(normal[None],full_matrices=True)[2][1:]
    except np.linalg.LinAlgError:
        return None
    m = len(q)
    i,j = np.triu_indices(m,1)
    axes = np.vstack((q,q[i]+q[j]))
    prev = []
    for h in (.03,.015,.0075):
        delta = axes*h
        y = _height(book,np.vstack((x,x+delta,x-delta)),normal)
        if y is None or not np.isfinite(y).all():
            return None
        a,b = np.split(y[1:]-y[0],2)
        v = (a+b)/(h*h)
        H = np.diag(v[:m])
        H[i,j] = H[j,i] = .5*(v[m:]-v[i]-v[j])
        cur = [H]
        for step in range(len(prev)):
            cur.append(cur[-1]+(cur[-1]-prev[step])/(4.**(step+1)-1.))
        prev = cur
    if not np.isfinite(prev[-1]).all():
        return None
    try:
        values, columns = np.linalg.eigh(prev[-1])
    except np.linalg.LinAlgError:
        return None
    spread = abs(values-np.median(values))
    ids = np.argsort(-spread)
    energy = spread[ids]
    top = min(len(energy)-1, book.d//2)
    ratio = energy[:top]/np.maximum(energy[1:top+1],max(1.e-250,1.e-14*energy[0]))
    k = int(np.argmax(ratio))+1
    if ratio[k-1] < 50.:
        return None
    return np.vstack((normal, columns[:,ids[:k]].T @ q))


def _intersect(frames, d, tolerance):
    """Approximate affine intersection by stacking orthogonal projections."""
    if len(frames) < 2:
        return None
    A = np.zeros((d,d))
    b = np.zeros(d)
    for x, basis in frames:
        P = np.eye(d)-basis.T@basis
        A += P
        b += P@(x-.5)
    try:
        v, columns = np.linalg.eigh(A/len(frames))
    except np.linalg.LinAlgError:
        return None
    if not np.isfinite(v).all():
        return None
    k = int(np.sum(v<tolerance))
    if k>min(8,d//2) or k==d:
        return None
    fixed = columns[:,k:]
    origin = .5+fixed@((fixed.T@b)/(v[k:]*len(frames)))
    if not np.isfinite(origin).all() or np.max(abs(origin-.5))>1.:
        return None
    return origin, columns[:,:k].T


def _jumps(book):
    results = []
    seen = []
    for axis, position, size in _discontinuities(book):
        n = _plane(book,position,axis,size)
        if n is None:
            continue
        if any(abs(n@v)>.99999 and abs((position-a)@n)<1.e-5 for a,v in seen):
            continue
        seen.append((position,n))
        basis = _tangent_frame(book,position,n)
        if basis is not None:
            results.append((position,basis))
        if len(results)>=5 or len(seen)>=8:
            break
    estimate = _intersect(results,book.d,1.e-5)
    # Axis-aligned jumps can make all the original affine spaces pass through
    # the common grid origin. Reestimate the tangent curvature off that line.
    if results and (estimate is None or
                    len(estimate[1]) >= min(len(q)-1 for _,q in results)):
        for point, frame in list(results):
            normal = frame[0]
            v = np.roll(normal,1)
            v -= (v@normal)*normal
            length = np.linalg.norm(v)
            if length < 1.e-5:
                continue
            nearby = point+.08*v/length
            signal = _height(book,np.vstack((point,nearby)),normal)
            if signal is None or abs(signal[1])<.25*abs(signal[0]):
                continue
            extra = _tangent_frame(book,nearby,normal)
            if extra is not None and len(extra)==len(frame):
                results.append((nearby,extra))
        estimate = _intersect(results,book.d,1.e-5)
    return estimate


def _third(book, center):
    """Symmetric third-difference tensor with two Richardson refinements."""
    d = book.d
    triples = np.array(list(itertools.combinations_with_replacement(range(d),3)))
    signs = np.array(list(itertools.product([-1.,1.],repeat=3)))
    weights = np.prod(signs,axis=1)/8.
    offsets = np.einsum("ki,jil->jkl",signs,np.eye(d)[triples]).reshape(-1,d)
    prev = []
    for h in (.12,.06,.03):
        y = np.concatenate([book(center+h*offsets[i:i+2048])
                            for i in range(0,len(offsets),2048)]).reshape(-1,8)
        if not np.isfinite(y).all():
            return None
        with np.errstate(over="ignore",invalid="ignore"):
            cur = [((y-y[:,:1])@weights)/h**3]
            for step in range(len(prev)):
                cur.append(cur[-1]+(cur[-1]-prev[step])/(4.**(step+1)-1.))
        prev = cur
    T = np.empty((d,d,d))
    for perm in itertools.permutations(range(3)):
        T[tuple(triples[:,j] for j in perm)] = prev[-1]
    peak = np.max(abs(T))
    if not math.isfinite(peak) or peak==0.:
        return None
    T /= peak
    return T/np.linalg.norm(T)


def _rotate(T,Q):
    return np.einsum("ijk,ia,jb,kc->abc",T,Q,Q,Q,optimize=True)


def _residual(T,k):
    # Remove the projection onto sym(a x I) from the complementary cube.
    t = T[k:,k:,k:]
    d = len(t)
    a = np.trace(t,axis1=1,axis2=2)/(d+2.)
    P = np.einsum("i,jk->ijk",a,np.eye(d))
    r = t-P-P.transpose(1,0,2)-P.transpose(1,2,0)
    return float(np.sum(r*r)),r


def _normal_equations(T,k,residual):
    # Assemble J'J and J'r by contraction; no (d-k)^3 by k(d-k) matrix.
    M = T[:k,k:,k:]
    m = T.shape[0]-k
    tr = np.trace(M,axis1=1,axis2=2)
    I = np.eye(m)
    H = np.einsum("ab,ij->aibj",M.reshape(k,-1)@M.reshape(k,-1).T,I)
    H += 2.*np.einsum("ajl,bil->aibj",M,M,optimize=True)
    R = 2*M+np.einsum("a,ij->aij",tr,I)
    H -= np.einsum("ail,bjl->aibj",R,R,optimize=True)/(m+2.)
    gradient = M.reshape(k,-1)@residual.reshape(m,-1).T
    return H.reshape(k*m,k*m),gradient.ravel()


def _fit(T,k,rng,starts=4):
    """Fit the active space by damped Gauss-Newton on orthogonal frames."""
    d = len(T)
    best = None
    try:
        initial = np.linalg.svd(T.reshape(d,-1),full_matrices=False)[0]
        for j in range(starts):
            Q = initial if j==0 else np.linalg.qr(rng.normal(size=(d,d)))[0]
            projected = _rotate(T,Q)
            score,r = _residual(projected,k)
            for _ in range(42):
                H,g = _normal_equations(projected,k,r)
                H += np.eye(len(H))*max(1.e-14,score*.03)
                a = -np.linalg.solve(H,g).reshape(k,-1)
                if not np.isfinite(a).all():
                    break
                for length in (1.,.5,.2,.05):
                    step = length*a.T
                    new = np.linalg.qr(Q[:,:k]-Q[:,k:]@step,mode="complete")[0]
                    Y = _rotate(T,new)
                    val,z = _residual(Y,k)
                    if val < score:
                        break
                if val >= score:
                    break
                Q,projected,r,score = new,Y,z,val
                if np.linalg.norm(step)<1.e-8:
                    break
            if best is None or score < best[0]:
                best = score,Q[:,:k].T
    except np.linalg.LinAlgError:
        return None
    return best


def _cubic(book,rng):
    d = book.d
    center = np.full(d,.5)
    initial = _third(book,center)
    if initial is None:
        return None
    screen = _fit(initial,min(3,d//3),rng,starts=2)
    if screen is None or screen[0] > 5.e-5:
        return None
    # Permit several nuisance directions in addition to the common ones.
    rank = max(2,int(math.ceil(.30*d)))
    frames = []
    for index in range(5):
        if index:
            center = .5+rng.uniform(-.10,.10,d)
            T = _third(book,center)
        else:
            T = initial
        if T is None:
            return None
        estimate = _fit(T,rank,rng,starts=5)
        if estimate is not None and estimate[0] < .002:
            frames.append((center,estimate[1]))
    return _intersect(frames,d,.002)


def _polish(book, rng, point, sigma):
    book.phase = "subspace"
    book.local_z = None
    book.local_best = math.inf
    book(point[None])
    if book.local_z is None:
        return
    w._trust(book)
    book.phase = "covariance"
    _,_,steps = w.covariance_search(book,rng,book.local_z,sigma,
                           patience=max(80,3*book.d),track_offspring=True)
    book.cma_steps += steps
    w._trust(book)
    w._micro(book)


def _mesh(book, c, U):
    """Resolve distinct local minima in one or two inferred directions."""
    d = len(U)
    if d == 0:
        return [np.clip(c,0.,1.)]
    if d>2:
        return []
    n = 181 if d==2 else 513
    axis = np.linspace(-1.85,1.85,n)
    grid = np.stack(np.meshgrid(*([axis]*d)),axis=-1)
    points = c+grid.reshape(-1,d)@U
    valid = np.all((points>=0.) & (points<=1.),axis=1)
    if not valid.any():
        return []
    scores = np.full(len(points),np.inf)
    ids = np.flatnonzero(valid)
    for i in range(0,len(ids),2048):
        batch = ids[i:i+2048]
        scores[batch] = book(points[batch])
    scores = scores.reshape((n,)*d)
    pad = np.pad(scores,1,mode="constant",constant_values=np.inf)
    keep = np.isfinite(scores)
    for index in itertools.product(range(3),repeat=d):
        slices = tuple(slice(j,j+n) for j in index)
        keep &= scores<=pad[slices]
    ids = np.flatnonzero(keep)
    ids = ids[np.argsort(scores.ravel()[ids])]
    selected = []
    for idx in ids:
        if all(np.linalg.norm(points[idx]-p) > .03 for p in selected):
            selected.append(points[idx])
        if len(selected)>=8:
            break
    return selected


def _projected(book,c,U,rng):
    """Search an inferred subspace, then return to unrestricted coordinates."""
    candidates = _mesh(book,c,U)
    if len(U) > 0:
        def score(z):
            return book(np.clip(c+3.2*(z-.5)@U,0.,1.))
        reduced = w._Book(sum,[(0.,1.)]*len(U),score,None,None,None,None)
        reduced.fes["multistart"] = 0
        for _ in range(3 if len(U)>2 else 1):
            reduced.reset()
            reg.multistart(reduced,rng)
            if reduced.local_z is not None:
                candidates.append(np.clip(c+3.2*(reduced.local_z-.5)@U,0.,1.))
            reduced.reset()
            w._sweep(reduced,rng,30,[],0,shape=2.)
            w._trust(reduced)
            if reduced.local_z is not None:
                candidates.append(np.clip(c+3.2*(reduced.local_z-.5)@U,0.,1.))
        book.de_steps += reduced.de_steps
        book.cma_steps += reduced.cma_steps
    if book.z is not None and not any(np.array_equal(p,book.z) for p in candidates):
        candidates.append(book.z.copy())
    for x in candidates:
        _polish(book,rng,x,.0004 if len(U)<=2 else .002)
    book.local_z,book.local_best = book.z,book.best


def recover(book, rng):
    """Run appropriate probes, recording skipped or nonidentifiable models."""
    if not 6 <= book.d <= 36:
        return dict(signal="skipped", dimension=None)
    book.phase = "jump"
    pair = _jumps(book)
    kind = "jump"
    if pair is None and book.d >= 10:
        book.phase = kind = "cubic"
        pair = _cubic(book,rng)
    if pair is None:
        return dict(signal="none",dimension=None)
    c, U = pair
    book.phase = "subspace"
    _projected(book,c,U,rng)
    return dict(signal=kind,dimension=len(U))
