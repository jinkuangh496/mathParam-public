"""Task-local, single-use handoff of population coordinates and optimizer state.

Fitness, residuals, caches and convergence counters are intentionally excluded.
The second optimizer must charge new full-data evaluations for restored members.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy

_state = ContextVar("mathparam_fit_population", default=None)


def current():
    return _state.get()


class Population:
    def __init__(self):
        self.phase = None
        self.tag = None
        self.payload = None
        self.size = 0
        self.restored = False

    @contextmanager
    def bind(self, phase):
        self.phase = phase
        token = _state.set(self)
        try:
            yield
        finally:
            _state.reset(token)
            self.phase = None

    def save(self, tag, population, **memory):
        if self.phase == "sampled":
            self.tag = tag
            self.size = len(population)
            self.payload = deepcopy(dict(population=population, **memory))

    def pending(self, tag):
        return self.phase == "full" and self.tag == tag and not self.restored and self.size > 0

    def restore(self, tag):
        if not self.pending(tag):
            return None
        self.restored = True
        payload, self.payload = self.payload, None
        return payload
