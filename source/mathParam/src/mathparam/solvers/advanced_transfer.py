"""Carry unit-box populations, their coordinate map and RNG across a two-stage fit.

See resources/ALGORITHM-SOURCES.md for the participating optimizers.
"""
from ..logging_api import get_logger

log = get_logger(__name__)


def handoff(tag, rng, budget, session=None):
    """Return a sampled-stage save callback or the full-stage state, never old scores."""
    from ..fit_population import current

    transfer = current()
    if transfer is None:
        return None, None
    if transfer.phase == "sampled":
        def save(population, **memory):
            if session is not None:
                memory["coords"] = session.coords
            transfer.save(tag, population, rng_state=rng.bit_generator.state, **memory)
        return save, None

    data = transfer.restore(tag)
    if data is not None:
        count = len(data["population"])
        # The caller routes insufficient budgets to local refinement before dispatch.
        if budget is not None and count > budget:
            raise ValueError("population exceeds evaluation budget")
        rng.bit_generator.state = data["rng_state"]
        if session is not None:
            # An open axis also needs the original search scale and exact physical seed.
            session.coords = data["coords"]
            session.initial = session.coords.initial
        log.info("advanced full population rescore method=%s members=%d", tag, count)
    return None, data
