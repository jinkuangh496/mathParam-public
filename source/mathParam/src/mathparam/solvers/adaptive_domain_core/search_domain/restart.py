"""Stagnation response with scale expansion and local reinitialization."""
from __future__ import annotations

import numpy as np

from .initialize import sample_domain
from .repair import repair_population
from .scale import AdaptiveScale
from .spec import DomainSpec


class RestartController:
    """Generate restarts combining elite, local, and global log-scale samples."""

    def __init__(self, scale: AdaptiveScale, *, patience: int = 20,
                 profile: str = "balanced"):
        if patience < 1:
            raise ValueError("patience must be positive")
        self.scale = scale
        self.patience = int(patience)
        self.stagnant = 0
        self.restart_count = 0
        self.expansion = 1.0
        self.profile = profile

    def note(self, improved: bool) -> bool:
        self.stagnant = 0 if improved else self.stagnant + 1
        self.expansion = 1.0 if improved else self.expansion
        return self.stagnant > self.patience

    def expand_for_stall(self) -> float:
        self.restart_count += 1
        # One decade per failed stage matches logarithmic scale coverage.
        self.expansion = min(1.0e8, self.expansion * 10.0)
        return self.expansion

    def local_candidates(
        self,
        spec: DomainSpec,
        incumbent: np.ndarray,
        count: int,
        rng: np.random.Generator,
        *,
        expansion: float | None = None,
    ) -> np.ndarray:
        if isinstance(count, bool) or not isinstance(count, (int, np.integer)) or count < 0:
            raise ValueError("count must be a nonnegative integer")
        if count == 0:
            return np.empty((0, spec.dimension), dtype=float)
        expansion = self.expansion if expansion is None else float(expansion)
        center = np.asarray(incumbent, dtype=float)
        if center.shape != (spec.dimension,):
            raise ValueError("incumbent shape mismatch")
        # Uniform local cover preserves diversity; a small Gaussian component
        # concentrates trials where previous improvements were observed.
        local = center + (
            2.0 * rng.random((count, spec.dimension)) - 1.0
        ) * (2.0 * expansion * self.scale.values)
        gaussian = center + rng.standard_normal((count, spec.dimension)) * (
            expansion * self.scale.values
        )
        mask = (rng.random((count, spec.dimension)) < 0.35)
        local = np.where(mask, gaussian, local)
        return repair_population(spec, local, rng, mild_fraction=0.25)

    def restart(
        self,
        spec: DomainSpec,
        incumbent: np.ndarray | None,
        count: int,
        rng: np.random.Generator,
        *,
        global_fraction: float = 0.35,
        expansion: float | None = None,
    ) -> np.ndarray:
        """Return a row-shuffled mixture of elite, local, and global samples."""
        if not 0.0 <= global_fraction <= 1.0:
            raise ValueError("global_fraction must be in [0, 1]")
        fresh = sample_domain(spec, count, rng, profile=self.profile)
        if incumbent is None or global_fraction == 1.0:
            return fresh
        local_count = count - int(round(count * global_fraction))
        if local_count <= 0:
            return fresh
        expansion = self.expansion if expansion is None else float(expansion)
        local = self.local_candidates(
            spec, incumbent, local_count, rng, expansion=expansion
        )
        result = np.vstack((local, fresh[local_count:]))
        return result[rng.permutation(count)]
