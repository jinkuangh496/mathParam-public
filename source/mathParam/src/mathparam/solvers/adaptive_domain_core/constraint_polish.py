"""Budgeted, small dense SQP on the continuous face of a mixed problem."""
import numpy as np


def _step(B, grad, h, E, g, A, x):
    """Active-set approximation of one linearly constrained quadratic step."""
    n = len(x)
    # Ignore only locally constant rows when forming the step. All raw residuals
    # still enter the merit function and final acceptance test.
    eq = np.flatnonzero(np.linalg.norm(E, axis=1) > 1e-13)
    neq = len(eq)
    C = np.vstack((E[eq], A, -np.eye(n), np.eye(n)))
    rhs = np.concatenate((-h[eq], -g, x, 1.-x))
    active = list(range(neq))
    for _ in range(3*n+len(g)+4):
        solved = active.copy()
        J = C[active]
        K = np.block([[B, J.T], [J, np.zeros((len(J),len(J)))]])
        sol = np.linalg.lstsq(K, np.r_[-grad, rhs[active]], rcond=1e-12)[0]
        p, lam = sol[:n], sol[n:]
        gap = C @ p - rhs
        gap[active] = -np.inf
        gap[~np.any(C,axis=1)] = -np.inf
        j = int(np.argmax(gap))
        if gap[j] > 1e-10:
            active.append(j)
            continue
        if len(active)>neq and lam[neq:].min() < -1e-10:
            del active[neq+int(np.argmin(lam[neq:]))]
            continue
        break
    weights = np.zeros(len(h)+len(g))
    # Last add/remove may run into the iteration cap. Return the last solved system.
    for j, v in zip(solved, lam):
        if j < neq:
            weights[eq[j]] = v
        elif j < neq + len(g):
            weights[len(h)+j-neq] = max(0.,v)
    return p, weights


def polish_constraints(call, start, axes, limit):
    """Use only ledger observations. Fixed integers remain unchanged."""
    n = len(axes)
    if not n or n > 80 or limit < n+1:
        return
    x = start
    B = np.eye(n)
    last = None
    penalty = 1.
    for _ in range(50):
        if limit <= n:
            return
        base = np.r_[x.fun, x.h, x.g]
        jac = np.empty((len(base), n))
        for i, j in enumerate(axes):
            step = 1e-7 if x.z[j] < .5 else -1e-7
            z = x.z.copy()
            z[j] += step
            y = call(z)
            limit -= 1
            if not y.valid:
                return
            jac[:, i] = (np.r_[y.fun, y.h, y.g]-base)/step
        if not np.isfinite(jac).all():
            return
        grad, E, A = jac[0], jac[1:1+len(x.h)], jac[1+len(x.h):]
        if last is not None:
            s, previous, lam = last
            delta = (jac-previous).T @ np.r_[1.,lam]
            u = B @ s
            su, sd = s @ u, s @ delta
            if su > 1e-20:
                if sd < .2*su:
                    theta = .8*su/(su-sd)
                    delta = theta*delta+(1.-theta)*u
                if s @ delta > 0:
                    B += np.outer(delta,delta)/(s @ delta) - np.outer(u,u)/su
        try:
            p, lam = _step(B, grad, x.h, E, x.g, A, x.z[axes])
        except np.linalg.LinAlgError:
            return
        if not np.isfinite(p).all() or np.max(np.abs(p)) < 1e-12:
            return
        penalty = max(penalty, 1.5*np.max(np.abs(lam), initial=0.)+1)
        def violation(obs):
            return float(np.sum(np.abs(obs.h)) + np.sum(np.maximum(0.,obs.g)))
        start_v = violation(x)
        for k in range(14):
            if limit <= 0:
                return
            z = x.z.copy()
            z[axes] = np.clip(z[axes]+(2.**-k)*p, 0., 1.)
            s = z[axes]-x.z[axes]
            y = call(z)
            limit -= 1
            if not y.valid:
                continue
            merit_change = y.fun-x.fun + penalty*(violation(y)-start_v)
            if merit_change < -1e-5*float(s @ B @ s):
                last = s, jac, lam
                x = y
                break
        else:
            return
