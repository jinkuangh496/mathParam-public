"""Optional quality pass for integer, binary and mixed real/integer problems.

Keep the typed portfolio's natural search, then check a coordinated lattice
neighborhood. A discrete change can look bad until the continuous coordinates
have been refitted. Only an actual improvement can reopen the DE search.
"""
from __future__ import annotations

import itertools
import math
import numpy as np

if __package__:
    from . import mixed_portfolio as mp
else:
    import mixed_portfolio as mp

core = mp.core


def _positions(box, z, rng):
    """Enumerate a local stencil. Never allocate a Cartesian lattice."""
    mixed = bool(len(box.real))
    binary = len(box.bits) == len(box.integer)
    axes = rng.permutation(box.integer)
    # Many simultaneous moves are economical only on small alphabets.
    widths = (8, 5) if mixed else (24, 20, 18, 16) if binary else (18, 12, 6)
    options = {}
    for i in axes[:max(widths)]:
        last = int(box.width[i])
        current = int(round(z[i]*last))
        if not mixed and last <= 8:
            choices = range(last+1)
        else:
            steps = (-1, 1, -2, 2) if mixed else (-1, 1, -2, 2, -4, 4, -8, 8)
            choices = (current+s for s in steps)
        options[i] = [(k/last) for k in choices if 0 <= k <= last and k != current]
    for count, active in enumerate(widths, 1):
        for subset in itertools.combinations(axes[:active], count):
            for values in itertools.product(*(options[i] for i in subset)):
                code = z.copy()
                code[list(subset)] = values
                yield code


def _incumbent(box, result, tol):
    g, h = np.asarray(result.inequalities), np.asarray(result.equalities)
    excess = float(np.maximum(0., g-tol).sum()+np.maximum(0., np.abs(h)-tol).sum())
    assert result.feasible == (excess == 0.)
    return core._Point(result.x.copy(), box.encode(result.x), result.fun,
                       g, h, result.max_violation, excess, result.residual)


def _scan(book, incumbent, rng):
    """Evaluate new discrete assignments and refine their free real slice."""
    book.phase = "integer_moves"
    book.best = incumbent
    book.shape = (len(incumbent.g), len(incumbent.h),
                  len(incumbent.residual) if incumbent.residual is not None else 0)
    for proposal in _positions(book.box, incumbent.z, rng):
        book.phase = "integer_moves"
        p = book(proposal, local=True)
        if p.valid and len(book.box.real):
            # All motion in a local solve is restricted to the real columns.
            book.phase = "conditional_fit"
            core._local(book, p, max(96, 36*len(book.box.real)), 1.e-7)


def minimize(objective, bounds, *, integrality=None, binary=None, x0=None,
             constraint_tolerance=1.e-7, patience=20, seed=None, population_size=None,
             policy="adaptive", exploration=.24, discount=.9, beta=6.,
             enumeration_threshold=4096, target=None, cancel=None, history=False,
             least_squares=False, on_generation=None, on_decision=None):
    """Like mixed_portfolio.minimize, with conditional refits after stagnation.

    There is no total evaluation bound. Each portfolio search has fresh
    memories and a new cache. If refitting neighboring discrete assignments
    improves the feasible-first key, resume DE with the better point as x0.
    A successful target, cancellation, fixed bounds, or exhaustion of a small
    finite domain still terminates immediately. Deterministic objectives only.
    """
    box = core._Box(bounds, integrality, binary, x0)
    tol = float(constraint_tolerance)
    if any(cb is not None and not callable(cb) for cb in (on_generation,on_decision)):
        raise TypeError("callbacks must be callable")
    total = local = invalid = saved = generations = restarts = 0
    best_at = 0
    prior = None
    phases = []
    ledger = []
    charges = {}
    operators = {}
    rng = np.random.default_rng(seed)
    jump = getattr(rng.bit_generator, "jumped", None)
    if jump is not None:
        rng = np.random.Generator(jump())
    run_seed = seed
    resume = x0

    def forward(cb):
        if cb is None:
            return None
        def note(event):
            msg = dict(event)
            msg.update(fe=event["fe"]+total, generation=event["generation"]+generations,
                       phase=len(phases)+1, invalid=event["invalid"]+invalid,
                       cache_hits=event["cache_hits"]+saved)
            if "round" in msg:
                msg["round"] += generations
            cb(msg)
        return note

    def merge(r, actual_best, stage):
        nonlocal total, local, invalid, saved, generations, restarts, best_at
        for i, (n, f, cv) in enumerate(r.history):
            # The first row of a reopened search revalidates its starting point.
            if prior is not None and i == 0 and stage == "portfolio":
                continue
            ledger.append((total+n, f, cv))
        if actual_best:
            best_at = total+actual_best
        total += r.nfev
        generations += r.generations
        local += r.local_evaluations
        saved += r.cache_hits
        invalid += r.invalid
        restarts += r.restarts
        phases.append(dict(stage=stage, nfev=r.nfev, generation=r.generations,
                           termination=r.termination,
                           fun=r.fun if math.isfinite(r.fun) else None,
                           feasible=r.feasible))

    def add_charges(items):
        for tag, n in items.items():
            charges[tag] = charges.get(tag,0)+n

    def finish(solution, reason, de, final_stale):
        assert total == sum(charges.values())
        by_phase = dict(policy=policy, branch=de.details["branch"], phases=phases,
                        policy_runs=sum(p["stage"] == "portfolio" for p in phases),
                        best_at=best_at, fe_by_stage=charges, patience=int(patience),
                        final_stale=final_stale, operators=operators,
                        finite_domain_size=box.size,
                        all_points_visited=de.details["all_points_visited"],
                        complete_finite_check=de.details["complete_finite_check"] and not invalid)
        data = vars(solution).copy()
        data.update(nfev=total, local_evaluations=local, invalid=invalid, cache_hits=saved,
                    generations=generations, restarts=restarts, termination=reason,
                    details=by_phase, history=tuple(ledger))
        return mp.Result(**data)

    while True:
        de = mp.minimize(objective, bounds, integrality=integrality, binary=binary,
            x0=resume, constraint_tolerance=tol, patience=patience, seed=run_seed,
            population_size=population_size, policy=policy, exploration=exploration,
            discount=discount, beta=beta, enumeration_threshold=enumeration_threshold,
            target=target, cancel=cancel, history=history, least_squares=least_squares,
            on_generation=forward(on_generation), on_decision=forward(on_decision))
        add_charges(de.details["fe_by_stage"])
        for name, item in de.details["operators"].items():
            q = operators.setdefault(name,dict(selected=0,records=0,fe=0))
            for k in ("selected","records","fe"):
                q[k] += item[k]
            q["p_last"] = item["p_last"]
        new = _incumbent(box, de, tol) if de.x is not None else None
        improved = new is not None and (prior is None or new.key < prior.key)
        merge(de, de.details["best_at"] if improved else 0, "portfolio")
        if new is None and prior is not None:
            # Cancellation can occur before an incumbent is re-evaluated.
            return finish(previous, de.termination, de, de.details["final_stale"])
        if prior is not None and new.key > prior.key:
            raise RuntimeError("objective changed while rechecking an incumbent")
        if (de.termination != "stagnation" or not len(box.integer)
                or de.x is None or de.details["all_points_visited"]):
            return finish(de, de.termination, de, de.details["final_stale"])
        extra = mp._Book(box, objective, tol, target, cancel, history, least_squares)
        reason = "neighborhood"
        try:
            _scan(extra, new, rng)
        except core._Stop as stop:
            reason = str(stop)
        best = extra.result(reason)
        merge(best, extra.best_at, "conditional")
        add_charges(extra.charges)
        changed = extra.best.key < new.key
        if reason != "neighborhood":
            return finish(best, reason, de, 0 if changed else de.details["final_stale"])
        if on_generation is not None:
            on_generation(dict(stage=reason, generation=generations, phase=len(phases),
                               fe=total, invalid=invalid, cache_hits=saved,
                               fun=best.fun, feasible=best.feasible, max_violation=best.max_violation,
                               selected=None, stale=0 if changed else de.details["final_stale"]))
        if not changed:
            return finish(de, de.termination, de, de.details["final_stale"])
        prior, resume, previous = extra.best, best.x, best
        run_seed = int(rng.integers(1 << 62))
        restarts += 1
