"""Global physical-evaluation cap for the existing typed portfolio."""
from dataclasses import replace
import operator

if __package__:
    from . import typed_solver
else:
    import typed_solver


MAX_FE = 4_000_000


def minimize(objective, bounds, *, max_evaluations=MAX_FE, integrality=None,
             binary=None, x0=None, constraint_tolerance=1.e-7, patience=20,
             seed=None, population_size=None, policy="adaptive", exploration=.24,
             discount=.9, beta=6., enumeration_threshold=4096, target=None,
             cancel=None, history=False, least_squares=False, on_generation=None,
             on_decision=None):
    """Stop before another model request after the global cap is reached.

    The existing solver's cancellation hook runs before every observation.
    Only actual objective calls consume the allowance, including invalid calls.
    """
    limit = operator.index(max_evaluations)
    if isinstance(max_evaluations, bool) or not 1 <= limit <= MAX_FE:
        raise ValueError("max_evaluations must be in 1..4000000")
    if not callable(objective) or (cancel is not None and not callable(cancel)):
        raise TypeError("expected an objective and an optional cancellation function")
    calls = 0
    capped = False

    def stop():
        nonlocal capped
        if calls >= limit:
            capped = True
            return True
        return cancel is not None and cancel()

    def observed(x):
        nonlocal calls
        if calls >= limit:
            raise RuntimeError("typed solver skipped its pre-evaluation check")
        calls += 1
        return objective(x)

    r = typed_solver.minimize(
        observed, bounds, integrality=integrality, binary=binary, x0=x0,
        constraint_tolerance=constraint_tolerance, patience=patience, seed=seed,
        population_size=population_size, policy=policy, exploration=exploration,
        discount=discount, beta=beta, enumeration_threshold=enumeration_threshold,
        target=target, cancel=stop, history=history, least_squares=least_squares,
        on_generation=on_generation, on_decision=on_decision)
    if (r.nfev != calls or calls != sum(r.details["fe_by_stage"].values())
            or calls != sum(p["nfev"] for p in r.details["phases"])):
        raise RuntimeError("typed callback accounting mismatch")
    details = dict(r.details, max_evaluations=limit, budget_interrupted=capped)
    reason = r.termination
    if capped:
        reason = "evaluation_limit"
        phases = [dict(p) for p in details["phases"]]
        for phase in phases:
            if phase["termination"] == "cancelled":
                phase["termination"] = reason
        details["phases"] = phases
    return replace(r, termination=reason, details=details)
