"""Uncapped mixed-variable DE with a per-run portfolio of search operators.

Only deterministic models are supported. The existing evolved_de ledger
records every true objective/constraint evaluation. The public entry point
never accepts, invents or infers a total function-evaluation limit.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import operator

import numpy as np

if __package__:
    from . import evolved_de as core
else:
    import evolved_de as core


@dataclass(frozen=True)
class Result(core.Result):
    """Same point and accounting fields as evolved_de, plus search diagnostics."""
    details: dict


class _Book(core._Ledger):
    """Use the original typed evaluator and its exact observation ordering."""

    def __init__(self, box, objective, tol, target, cancel, history, residual):
        super().__init__(box, objective, math.inf, tol, target, cancel, history, residual)
        self.charges = {}
        self.phase = "initialize"
        self.fresh = None
        self.best_at = 0

    def __call__(self, z, *, local=False, exact=None):
        before, old = self.fe, self.best
        try:
            p = super().__call__(z, local=local, exact=exact)
        finally:
            # A target hit may interrupt the sweep inside the base ledger.
            self.charges[self.phase] = self.charges.get(self.phase, 0) + self.fe-before
            if self.best is not old:
                self.best_at = self.fe
        if self.fe > before and p.valid and (self.fresh is None or p.key < self.fresh.key):
            self.fresh = p
        return p

    def covered(self):
        return self.box.size is not None and self.fe == self.box.size


def _report(book, stage, stale, action):
    best = book.best
    return dict(stage=stage, generation=book.generations, stale=stale,
                fe=book.fe, invalid=book.invalid, cache_hits=book.hits,
                fun=best.fun if best else None,
                feasible=bool(best and not best.excess),
                max_violation=float(best.violation) if best else None, selected=action)


def _enumerate(book, progress):
    """Visit a finite lattice in mixed radix, without storing a grid."""
    book.phase = "enumerate"
    box = book.box
    if box.x0 is not None:
        book(box.encode(box.x0), exact=box.x0)
    digits = tuple(zip(np.flatnonzero(box.free), (int(v)+1 for v in box.width)))
    for code in range(box.size):
        if book.covered():
            break
        x = box.full.copy()
        for j, base in digits:
            code, digit = divmod(code, base)
            x[j] += digit
        if box.x0 is not None and np.array_equal(box.x0, x):
            continue
        book(box.encode(x), exact=x)
        if progress and (book.fe % 128 == 0 or book.covered()):
            progress(_report(book, "enumerate", 0, None))
    return "finite_domain_exhausted"


def _names(box):
    names = ["random_de", "immigrants"]
    if len(box.integer):
        names.append("lattice")
        if len(box.integer) >= 2:
            names.append("exchange")
    if len(box.real):
        names.extend(("polish", "coordinates"))
        if len(box.integer):
            names.append("slice")
    return names


def _gain(reference, observed):
    """Bounded ordinal credit. Never mix objective and feasibility units."""
    if observed is None:
        return 0.
    if reference is None or not reference.valid:
        return 1.
    if observed.key >= reference.key:
        return 0.
    if observed.excess < reference.excess:
        return 1. if not observed.excess else .8
    return .9 if not observed.excess else .3


class _Policy:
    def __init__(self, names, policy, exploration, discount, beta):
        self.names = list(names)
        self.policy = policy
        self.exploration, self.discount, self.beta = exploration, discount, beta
        self.total = np.zeros(len(names))
        self.mass = np.zeros(len(names))
        self.counts = dict.fromkeys(names, 0)
        self.records = dict.fromkeys(names, 0)

    def add_balance(self):
        # Only when a returned observation proves that constraints exist.
        if "balance" not in self.counts:
            self.names.append("balance")
            self.total = np.append(self.total, 0.)
            self.mass = np.append(self.mass, 0.)
            self.counts["balance"] = self.records["balance"] = 0

    def probabilities(self):
        n = len(self.names)
        if self.policy == "uniform" or self.exploration == 1.:
            return np.full(n, 1./n)
        mean = (.1+self.total)/(.5+self.mass)
        weight = np.exp(self.beta*(mean-mean.max()))
        return self.exploration/n + (1.-self.exploration)*weight/weight.sum()

    def draw(self, rng):
        p = self.probabilities()
        k = int(rng.choice(len(p), p=p))
        name = self.names[k]
        self.counts[name] += 1
        return name, p

    def learn(self, name, incumbent, median, fresh):
        k = self.names.index(name)
        gain = _gain(incumbent, fresh)
        reward = .75*gain + .25*_gain(median, fresh)
        self.records[name] += int(gain > 0)
        self.total *= self.discount
        self.mass *= self.discount
        self.total[k] += reward
        self.mass[k] += 1.
        return reward

    def mapping(self, p):
        return {name: float(x) for name, x in zip(self.names, p, strict=True)}

    def report(self, book):
        p = self.mapping(self.probabilities())
        return {name: dict(selected=self.counts[name], records=self.records[name],
                           fe=book.charges.get(name, 0), p_last=p[name]) for name in self.names}


def _population(points, n, incumbent):
    """Make duplicates compete for a single slot before allowing copies."""
    if incumbent is not None:
        points = [incumbent, *points]
    ranked = sorted(points, key=lambda p: p.key)
    seen = set()
    unique, repeated = [], []
    for p in ranked:
        key = p.x.tobytes()
        if key in seen:
            repeated.append(p)
        else:
            unique.append(p)
            seen.add(key)
        if len(unique) == n:
            break
    return sorted((unique + repeated)[:n], key=lambda p: p.key)


class _Variation:
    """One obligatory generation of integer-aware differential evolution."""

    def __init__(self, d):
        self.archive = np.empty((0, d))
        self.memory = np.tile([.55, .65], (6, 1))
        self.cursor = 0

    def apply(self, book, parents, rng):
        book.phase = "differential"
        n = len(parents)
        matrix = np.array([p.z for p in parents])
        ids = rng.permutation(n)
        z, scales, crosses = core._trials(matrix, np.arange(n), ids, self.archive,
                                          self.memory, book.box, rng, book.generations)
        children = core._batch(book, z, rng)
        accepted, old, new = [], [], []
        result = list(parents)
        for i, child in zip(ids, children, strict=True):
            parent = parents[i]
            if child.excess == parent.excess:
                old.append(parent.fun)
                new.append(child.fun)
            else:
                old.append(parent.excess)
                new.append(child.excess)
            if child.valid and child.key <= parent.key:
                if child.key < parent.key:
                    accepted.append(parent.z)
                result[i] = child
        if accepted:
            archive = np.vstack((self.archive, accepted))
            if len(archive) > n:
                archive = archive[rng.choice(len(archive), n, replace=False)]
            self.archive = archive
            self.cursor = core._learn(self.memory, self.cursor, np.array(old), np.array(new),
                                       scales, crosses)
        return _population(result, n, book.best)


def _balance(book, base, rng):
    """Secant estimates order integer repairs. Never infer a feasible value."""
    box = book.box
    idx = rng.permutation(box.integer)[:12]
    z = base.z.copy()
    # A feasible anchor may need a coordinated move to improve its objective.
    if not base.excess and len(idx) > 1:
        j = idx[0]
        count = int(box.width[j])+1
        current = int(round(z[j]*box.width[j]))
        draw = int(rng.integers(count-1))
        z[j] = (draw + (draw >= current)) / box.width[j]
        base = book(z, local=True)
    if not base.valid:
        return []
    candidates = [base]
    residuals = np.r_[base.g, base.h]
    order = np.argsort(-np.r_[np.maximum(0., base.g), abs(base.h)])[:3]
    for j in idx:
        origin = int(round(base.z[j]*box.width[j]))
        delta = 1 if origin < box.width[j] else -1
        q = base.z.copy()
        q[j] = (origin + delta) / box.width[j]
        p = book(q, local=True)
        if not p.valid:
            continue
        candidates.append(p)
        shifted = np.r_[p.g, p.h]
        attempts = set()
        for k in order:
            r0, r1 = float(residuals[k]), float(shifted[k])
            slope = (r1-r0)/delta
            if slope == 0. or not math.isfinite(slope):
                continue
            estimate = min(box.width[j], max(0., origin - r0/slope))
            attempts.update((math.floor(estimate), math.ceil(estimate)))
        for position in sorted(attempts - {origin, origin+delta}):
            q[j] = position / box.width[j]
            candidates.append(book(q, local=True))
    return candidates


def _arm(book, name, pop, rng, variation):
    box, n = book.box, len(pop)
    top = pop[0]
    axes = box.integer
    q = len(box.real)
    if name == "random_de":
        matrix = np.array([p.z for p in pop])
        z, _, _ = core._proposals(rng, matrix, np.arange(n), variation.archive,
                                  np.arange(n), variation.memory, True)
        return core._batch(book, z, rng)
    if name == "immigrants":
        return core._batch(book, box.sample(rng, n), rng)
    if not top.valid:
        return []
    if name == "polish":
        base = top if rng.random()<.5 else pop[int(rng.integers(max(1,n//3)))]
        return [core._local(book, base, max(80, 32*q), 1e-7)]
    if name == "coordinates":
        count = min(n, 2*q+6)
        z = np.tile(top.z, (count,1))
        selected = rng.choice(box.real, size=count)
        step = 10.**rng.uniform(-9., -.4, size=count)*rng.choice([-1., 1.], size=count)
        z[np.arange(count),selected] = np.clip(z[np.arange(count),selected]+step,0.,1.)
        return core._batch(book, z, rng)
    if name == "slice":
        # Re-optimize continuous coordinates for two different integer blocks.
        results = []
        for k in (1, 2):
            z = top.z.copy()
            chosen = rng.choice(axes, size=min(k, len(axes)), replace=False)
            for j in chosen:
                if k == 1:
                    sign = rng.choice((-1.,1.))
                    x = z[j] + sign/box.width[j]
                    z[j] = x if 0. <= x <= 1. else z[j] - sign/box.width[j]
                else:
                    z[j] = rng.integers(int(box.width[j])+1)/box.width[j]
            p = book(np.clip(z,0.,1.),local=True)
            results.append(core._local(book,p,max(64, 20*q)))
        return results
    base = top if rng.random()<.6 else pop[int(rng.integers(max(1,n//2)))]
    if not base.valid:
        base = top
    if name == "lattice":
        return core._neighborhood(book, base, rng, min(80, max(16, 5*len(axes))))
    if name == "balance":
        return _balance(book, base, rng)
    if name == "exchange":
        # Paired unit transfers preserve an integer sum or a binary cardinality.
        x = base.x[box.free]
        inc = axes[x[axes] < box.high[axes]]
        dec = axes[x[axes] > box.low[axes]]
        children = []
        for _ in range(n):
            if not len(inc) or not len(dec):
                break
            donor = rng.choice(dec)
            receivers = inc[inc != donor]
            if not len(receivers):
                continue
            recipient = rng.choice(receivers)
            z = base.z.copy()
            z[donor] -= 1./box.width[donor]
            z[recipient] += 1./box.width[recipient]
            children.append(book(np.clip(z,0.,1.),local=True))
        return children
    raise ValueError("unknown operator")


def minimize(objective, bounds, *, integrality=None, binary=None, x0=None,
             constraint_tolerance=1e-7, patience=20, seed=None, population_size=None,
             policy="adaptive", exploration=.24, discount=.9, beta=6.,
             enumeration_threshold=4096, target=None, cancel=None, history=False,
             least_squares=False, on_generation=None, on_decision=None):
    """Minimize a scalar, an atomic (f,g,h) observation or a residual vector.

    Require g <= 0 and h == 0 within the specified tolerance. Pass one boolean
    mask per variable type and finite bounds. True binary axes imply integers.
    Use least_squares=True only for a plain residual vector. Only a feasible
    target hit can terminate early. Without a feasible point, result.x is
    diagnostic only. Always check result.feasible.

    A complete round makes one DE generation and chooses one specialist.
    Stop when strictly more than patience full rounds fail to improve the
    feasible-first incumbent. No global FE threshold or generation cap.
    Small purely discrete boxes are enumerated instead of searched. Set
    enumeration_threshold=0 to disable this shortcut. Cancellation is
    checked before requesting an observation, including cache lookups.
    """
    patience = operator.index(patience)
    threshold = operator.index(enumeration_threshold)
    tol = float(constraint_tolerance)
    if policy not in ("adaptive", "uniform") or patience < 1 or threshold < 0:
        raise ValueError("expected an adaptive/uniform policy, positive patience and threshold >= 0")
    if not (math.isfinite(tol) and tol >= 0. and 0. < exploration <= 1.
            and 0. < discount <= 1. and 0. <= beta <= 80.):
        raise ValueError("invalid tolerance or probability controls")
    if target is not None and not math.isfinite(target):
        raise ValueError("target must be finite")
    if not callable(objective) or any(fn is not None and not callable(fn)
                                      for fn in (cancel, on_generation, on_decision)):
        raise TypeError("expected callable objective and optional callbacks")

    # Only a mathParam two-pass fit binds a population transfer. Standalone
    # users of the solver keep the same initialization and random streams.
    transfer = None
    if __package__ == "mathparam.solvers.adaptive_domain_core":
        from ...fit_population import current
        transfer = current()
    box = core._Box(bounds, integrality, binary, x0)
    size = max(18, 6*box.d) if population_size is None else operator.index(population_size)
    if size < 1:
        raise ValueError("population_size must be positive")
    n = max(4, size)
    book = _Book(box, objective, tol, target, cancel, history, least_squares)
    selector = _Policy(_names(box), policy, exploration, discount, beta)
    stale = 0
    rng = np.random.default_rng(seed)
    branch = "search"
    reason = "stagnation"

    try:
        if not box.d:
            branch = reason = "fixed_bounds"
            book(np.empty(0), exact=box.x0)
            if on_generation is not None:
                on_generation(_report(book, branch, stale, None))
        elif box.size is not None and box.size <= threshold:
            branch = "enumerate"
            reason = _enumerate(book, on_generation)
        else:
            previous = transfer.restore("mpde") if transfer else None
            if previous is None:
                first = box.sample(rng, n)
                if box.x0 is None:
                    first[0] = .5
                pop = [book(z, exact=box.x0 if i == 0 else None)
                       for i, z in enumerate(first)]
                variation = _Variation(box.d)
            else:
                # Restore coordinates and adaptation, never a sampled score or
                # stopping decision. The new book starts with an empty cache.
                rng.bit_generator.state = previous["rng_state"]
                variation = previous["variation"]
                selector = previous["selector"]
                selector.counts = dict.fromkeys(selector.names, 0)
                selector.records = dict.fromkeys(selector.names, 0)
                n = len(previous["population"])
                pop = [book(box.encode(x), exact=x) for x in previous["population"]]
            pop = _population(pop, n, book.best)
            capture = transfer is not None and transfer.phase == "sampled"

            def save_population():
                transfer.save("mpde", np.array([p.x for p in pop]), bounds=bounds,
                              variation=variation, selector=selector, rng_state=rng.bit_generator.state)

            if capture:
                save_population()
            while stale <= patience and not book.covered():
                old = book.best
                # Each operator receives an independent per-round stream.
                streams = rng.integers(2**62, size=4)
                pop = variation.apply(book, pop, np.random.default_rng(streams[0]))
                if len(box.integer) and book.shape and sum(book.shape[:2]):
                    selector.add_balance()
                name, probs = selector.draw(np.random.default_rng(streams[1]))
                anchor, second = book.best, pop[n//2]
                book.phase, book.fresh = name, None
                start = book.fe
                trials = _arm(book, name, pop, np.random.default_rng(streams[2]), variation)
                gain = selector.learn(name, anchor, second, book.fresh)
                if on_decision is not None:
                    event = _report(book, "decision", stale, name)
                    event.update(round=book.generations+1, before=selector.mapping(probs),
                                 after=selector.mapping(selector.probabilities()),
                                 charged=book.fe-start, reward=gain)
                    on_decision(event)
                pop = _population(pop+trials, n, book.best)
                # Short per-slice polishing stages share the same ledger.
                # This baseline step is independent of the operator policy.
                if len(box.real) and book.best is not None and book.generations % 5 == 0:
                    book.phase = "base_polish"
                    p = core._local(book, book.best, max(96, 32*len(box.real)))
                    pop = _population(pop+[p], n, book.best)
                if (stale+1) % 6 == 0 and book.best is old:
                    book.phase = "restart"
                    stream = np.random.default_rng(streams[3])
                    k = max(1, n//3)
                    pop = _population(pop[:-k] + [book(z) for z in box.sample(stream,k)],
                                      n, book.best)
                    book.restarts += 1
                stale = stale+1 if book.best is old else 0
                book.generations += 1
                if capture:
                    save_population()
                if on_generation is not None:
                    on_generation(_report(book, "round", stale, name))
            if book.covered():
                reason = "finite_domain_exhausted"
    except core._Stop as stop:
        reason = str(stop)

    result = book.result(reason)
    details = dict(policy=policy, branch=branch, patience=patience, final_stale=stale,
                   population=n if branch=="search" else None,
                   fe_by_stage=book.charges.copy(), best_at=book.best_at,
                   operators=selector.report(book) if branch=="search" else {},
                   finite_domain_size=box.size, all_points_visited=book.covered(),
                   complete_finite_check=book.covered() and book.invalid == 0)
    return Result(**vars(result), details=details)
