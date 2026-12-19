"""Count consecutive rounds without an absolute improvement of the best feasible cost.
Population stopping policy. See resources/ALGORITHM-SOURCES.md.
"""
from math import inf


class Stagnation:
    def __init__(self, patience, delta):
        self.patience = patience
        self.delta = delta
        self.reference = inf
        self.stale = 0

    def advance(self, value):
        if self.reference - value > self.delta:
            self.reference = value
            self.stale = 0
        else:
            self.stale += 1
        return self.stale > self.patience
