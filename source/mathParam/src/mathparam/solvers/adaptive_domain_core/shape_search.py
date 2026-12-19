"""Value-only specialists for oscillatory blocks and frequency changes."""
from __future__ import annotations

import math
import numpy as np

if __package__:
    from . import wide_quality as w
    from .regional_search import Section
else:
    import wide_quality as w
    from regional_search import Section


class _Frequency:
    """Score a local frequency signature. Only the raw ledger can set a record."""
    def __init__(self, book, rng, step, order, count, aggregate):
        self.book, self.d = book, book.d
        self.n = self.de_steps = 0
        self.start = self.point = None
        self.local_best = math.inf
        self.aggregate = aggregate
        self.margin = .06
        signs = rng.choice([-1.,1.], (count,self.d))
        directions = signs*rng.uniform(.5,1.5,signs.shape)
        self.motion = (np.arange(order+1)-order//2)[:,None,None]*directions[None]*step
        self.coeff = np.array([(-1.)**j*math.comb(order,j) for j in range(order+1)])
        self.coeff /= np.max(abs(self.coeff))

    def __call__(self,z):
        self.n += len(z)
        c = self.margin+(1.-2.*self.margin)*z
        y = self.book(c)
        n, k, d = self.motion.shape
        active = np.arange(n) != n//2
        points = c[None,None]+self.motion[active,:,None,:]
        v = np.empty((n,k,len(c)))
        v[active] = self.book(points.reshape(-1,d)).reshape(n-1,k,len(c))
        v[n//2] = y
        # The same center value serves all directions.
        with np.errstate(over="ignore", invalid="ignore",divide="ignore"):
            change = (v-y).reshape(n,-1)
            strength = abs((self.coeff@change).reshape(k,-1))
            if self.aggregate == "geometric":
                score = -np.mean(np.log(np.maximum(strength,1.e-250)),axis=0)
            else:
                score = -np.mean(strength,axis=0)
        score[~np.isfinite(score)] = math.inf
        j = int(np.argmin(score))
        if score[j] < self.local_best:
            self.local_best = float(score[j])
            self.point = c[j].copy()
        return score


def frequency_search(book, rng):
    """Look for basins in which rapidly varying components become visible."""
    if not 4 <= book.d <= 64:
        return 0
    book.phase = "frequency"
    points = rng.uniform(.25,.75,(12,book.d))
    delta = .001*rng.uniform(-1.,1.,book.d)
    y = book((points[None]+np.arange(-4,5)[:,None,None]*delta).reshape(-1,book.d))
    if not np.isfinite(y).all():
        return 0
    y = y.reshape(9,-1)
    normalized = y/max(1.e-250,np.max(abs(y)))
    variation = np.max(abs(np.diff(normalized,n=8,axis=0)))
    if variation < 1.e-12:
        return 0
    settings = ((.001,8,2,"mean"),(.0016,6,3,"geometric"),
                (.00075,8,3,"mean"),(.00135,10,2,"mean"))
    started = 0
    for step, order, count, method in settings:
        book.phase = "frequency"
        response = _Frequency(book,rng,step,order,count,method)
        w._sweep(response,rng,22,[],0,shape=.27)
        book.contrast_steps += response.de_steps
        if response.point is None:
            continue
        started += 1
        book.reset()
        book(response.point[None])
        book.phase = "covariance"
        _,_,n = w.covariance_search(book,rng,response.point,.033,
                                     patience=max(85,3*book.d),track_offspring=True)
        book.cma_steps += n
        w._trust(book)
        w._micro(book)
    book.local_z,book.local_best = book.z,book.best
    return started


def _reflect_fit(book, rng, x, radius):
    """Fit a possible reflection center by antisymmetric residuals."""
    d = len(x)
    offset = rng.normal(size=(3*d+3,d))*radius
    cloud = np.vstack((offset,-offset))
    def diff(y):
        z = y[:, None, :]+cloud[None]
        val = book(np.clip(z.reshape(-1,d),0.,1.)).reshape(len(y),2,-1)
        if not np.isfinite(val).all():
            return None
        return val[:,0]-val[:,1]
    h = min(1.e-6,radius*.01)
    delta = np.vstack((np.eye(d),-np.eye(d)))*h
    for _ in range(9):
        slope, current = diff(x+delta), diff(x[None])
        if slope is None or current is None:
            break
        J = (slope[:d]-slope[d:]).T/(2.*h)
        if not (np.isfinite(J).all() and np.isfinite(current).all()):
            break
        try:
            direction = np.linalg.lstsq(J,-current[0],rcond=1.e-9)[0]
        except np.linalg.LinAlgError:
            break
        if not np.isfinite(direction).all():
            break
        y = np.clip(x+np.array([1., .5, .25, .125, 1.5])[:,None]*direction,0.,1.)
        raw = diff(y)
        if raw is None or not np.isfinite(raw).all():
            break
        scale = max(np.max(abs(raw)),np.max(abs(current)),1.e-250)
        error = np.sum((raw/scale)**2,axis=1)
        j = int(np.argmin(error))
        if error[j] >= np.sum((current/scale)**2):
            break
        x = y[j]
        book(x[None])
        if np.max(abs(direction)) < 1.e-12:
            break


def _center_shift(book, rng, center, spread, derivative):
    """Antithetic mean shift on variation about the neighborhood median."""
    d = len(center)
    width = np.minimum(center-.0002,.9998-center)
    z = rng.normal(0.,spread,(4096,d))
    z = np.clip(z,-width,width)
    x = center+np.vstack((z,-z))
    if derivative:
        u = rng.normal(0.,.0002,z.shape)
        du = np.vstack((u,u))
        v = book(np.clip(x+du,0.,1.))-book(np.clip(x-du,0.,1.))
    else:
        v = book(x)
    if not np.isfinite(v).all():
        return None
    v /= max(np.max(abs(v)),1.e-250)
    if not derivative:
        v -= np.median(v)
    scale = np.max(abs(v))
    if scale == 0.:
        return None
    weight = abs(v/scale)**(2 if derivative else 3)
    a,b = np.split(weight,2)
    return (a-b)@z/weight.sum()


def _active(book, rng):
    x, value = book.candidate()
    u = rng.normal(size=(64,len(x)))
    near, far = [book(np.clip(x+step*u,0.,1.)) for step in (.005,.08)]
    if not (np.isfinite(near).all() and np.isfinite(far).all()):
        return False
    scale = max(np.max(abs(near)),np.max(abs(far)),abs(value),1.e-250)
    a,b = [np.median(abs(v/scale-value/scale)) for v in (near,far)]
    # In strongly quadratic regions far changes are much larger. Only pursue
    # this test when the response already varies substantially at small radii.
    return a > 1.e-12 and b < 5.*a


def symmetry_search(book, rng, parts):
    """Search selected small blocks. A center is useful only if actually good."""
    book.phase = "symmetry"
    n = 0
    for cols in parts:
        if not 2<=len(cols)<=14:
            continue
        book.local_z,book.local_best = book.z,book.best
        sub = Section(book,cols)
        if not _active(sub,rng):
            continue
        n += 1
        for derivative in (False,True):
            x = np.clip(sub.local_z,.001,.999)
            trail = []
            for h in np.geomspace(.085,.047,18):
                move = _center_shift(sub,rng,x,h,derivative)
                if move is None:
                    break
                x = np.clip(x+(2.2 if derivative else 3.1)*move,.001,.999)
                sub(x[None])
                trail.append(x)
                if len(trail)%3 == 0:
                    for start in (x, np.mean(trail[-6:],axis=0)):
                        for width in (.022,.049):
                            _reflect_fit(sub,rng,start,width)
        w._trust(sub)
        w._micro(sub)
    book.local_z,book.local_best = book.z,book.best
    return n
