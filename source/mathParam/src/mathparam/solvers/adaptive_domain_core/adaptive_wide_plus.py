"""Full-space wide DE and two independent online operator portfolios.

Run minimize(loss, bounds, seed=..., patience=20). No evaluation ceiling.
Set policy="uniform" to ablate learning without removing any candidates.
"""
from __future__ import annotations

import math
import operator
import numpy as np

if __package__:
    from . import adaptive_wide as base
    from . import wide_quality as w
    from . import regional_search as region
    from .ridge_search import variable_projection
else:
    import adaptive_wide as base
    import wide_quality as w
    import regional_search as region
    from ridge_search import variable_projection


EXPLORE = ("restart_de", "contrast", "broad_cma", "grid", "multistart")
REFINE = ("projection", "powell", "local_cma", "rotated", "sections")


def inclusion_probability(p):
    """Probabilities of inclusion in two weighted draws without replacement."""
    p = np.asarray(p, dtype=float)
    if (p.ndim != 1 or len(p) < 2 or not np.all((p > 0.) & (p < 1.)) or
            not math.isclose(float(p.sum()), 1., rel_tol=1.e-12)):
        raise ValueError("strictly positive normalized weights required")
    # Sum the probabilities of each other item winning the first draw.
    # Use pairwise summation, not a difference between nearly equal sums.
    order = np.arange(len(p))
    return p * (1.+np.array([(p[order != i]/(1.-p[order != i])).sum()
                            for i in order]))


def _perform(book, name, rng, elite, parts):
    if name == "multistart":
        region.multistart(book, rng)
    elif name == "grid":
        region.cross_sections(book, rng)
    elif name == "sections":
        region.sections(book, rng, parts)
    elif name == "projection":
        variable_projection(book, rng, parts)
    else:
        base._perform(book, name, rng, elite)


def _decision(book, selector, streams, elite, parts, anchor, role, notify):
    ids, p = selector.select(streams[0])
    reference = book.best
    names = [selector.names[i] for i in ids]
    winner = anchor
    outcomes, costs = [], []
    for i, name in zip(ids, names, strict=True):
        book.begin(anchor)
        before = book.n
        _perform(book, name, streams[i+1], elite, parts)
        if book.n <= before:
            raise RuntimeError(f"no evaluations in {name}")
        costs.append(book.n-before)
        item = book.attempt_z, book.attempt_best
        outcomes.append(item)
        if item[1] < winner[1]:
            winner = item
    scores = np.array([entry[1] for entry in outcomes])
    costs = np.array(costs, dtype=np.int64)
    reward, new_p = selector.update(ids, p, anchor[1], reference, scores, costs)
    for x, score in outcomes:
        w._remember(elite, x, score, book.d)
    if notify is not None:
        as_map = base._as_map
        notify(dict(round=book.rounds+1, role=role, selected=names,
                    anchor=anchor[1], record=reference,
                    before=as_map(selector.names, p), after=as_map(selector.names, new_p),
                    inclusion=as_map(selector.names, inclusion_probability(p)),
                    value=as_map(names, scores, lambda y: float(y) if math.isfinite(y) else None),
                    reward=as_map(names, reward), fe=as_map(names, costs, int)))
    return winner


def minimize(objective, bounds, *, seed=None, x0=None, batch=None, patience=20,
             policy="adaptive", exploration=.30, discount=.90, beta=6.,
             cost_exponent=0., on_decision=None, on_generation=None, cancel=None,
             target=None):
    """Minimize a deterministic scalar objective on a finite continuous box.

    The first real evaluation is x0 if present. The optional batch callback
    receives an (n, d) matrix with fixed coordinates included. Each row costs
    one evaluation. No budget or target is required. Optional targets must be
    application criteria known to the caller. A complete round always includes
    a two-population wide DE search. Stop after more than patience consecutive
    rounds without *any* strict global improvement.

    on_decision receives round, role, selected names, first-draw probabilities
    before and after learning, actual inclusion probabilities, scores, FE and
    rewards. on_generation receives one event for every completed round.
    """
    patience = operator.index(patience)
    if patience < 1 or policy not in ("adaptive", "uniform"):
        raise ValueError("positive patience and policy='adaptive' or 'uniform' required")
    if not (1.e-8 <= exploration <= 1. and 0. < discount <= 1.
            and 0. <= beta <= 80. and 0. <= cost_exponent <= 1.):
        raise ValueError("invalid policy settings")
    if on_decision is not None and not callable(on_decision):
        raise TypeError("on_decision must be callable")
    book = base._Book(objective, bounds, batch, x0, target, cancel, on_generation)
    for name in ("powell", "multistart", "grid", "projection", "interactions", "sections"):
        book.fes[name] = 0
    book.powell_steps = 0
    settings = dict(exploration=exploration, discount=discount, beta=beta,
                    cost_exponent=cost_exponent)
    def selector(names):
        return base._Selector(names, policy, exploration, discount, beta, cost_exponent)
    explore, refine = selector(EXPLORE), selector(REFINE)
    elite = []
    parts = None
    rng = np.random.default_rng(seed)
    reason = "stagnation"
    try:
        book.begin((None, math.inf))
        if not book.d:
            book(np.empty((1, 0)))
            reason = "fixed_bounds"
        else:
            while book.stale <= patience:
                before = book.best
                index = book.rounds
                seeds = rng.integers(2**62, size=len(EXPLORE)+len(REFINE)+4)
                streams = [np.random.default_rng(int(s)) for s in seeds]
                book.begin((None, math.inf))
                w._sweep(book, streams[0], max(40, 2*book.d), elite,
                         (0, 1, 0, 2)[index % 4], shape=(1., 1., .75, 1.3)[index % 4])
                if book.z is not None:
                    if parts is None:
                        parts = region.groups(book, streams[1])
                    start = book.candidate() if book.local_z is not None else (book.z, book.best)
                    cut = 3+len(EXPLORE)
                    basin = _decision(book, explore, streams[2:cut], elite, parts,
                                      start, "explore", on_decision)
                    if index % 3 != 1:
                        basin = book.z, book.best
                    chosen = _decision(book, refine, streams[cut:], elite, parts,
                                       basin, "refine", on_decision)
                    book.begin(chosen)
                    w._trust(book)
                    w._micro(book)
                    w._remember(elite, book.local_z, book.local_best, book.d)
                    w._remember(elite, book.z, book.best, book.d)
                book.rounds += 1
                book.stale = 0 if book.best < before else book.stale+1
                book.episodes.append((book.n, book.best if book.z is not None else None,
                                      book.stale, book.de_steps, book.cma_steps))
                book.record("sweep")
    except w._End as stop:
        reason = str(stop)
    result = book.result(reason, "adaptive_wide_plus", patience)
    original_columns = np.flatnonzero(book.free)
    result.details.update(policy=policy, settings=settings,
                          operators=dict(explore=explore.report(), refine=refine.report()),
                          powell_sweeps=book.powell_steps,
                          groups=[] if parts is None else
                          [original_columns[p].tolist() for p in parts])
    return result
