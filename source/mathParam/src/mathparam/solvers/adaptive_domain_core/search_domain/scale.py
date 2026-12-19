"""Data-driven coordinate scales and relative search steps."""
from __future__ import annotations

from collections import deque
import math

import numpy as np


class AdaptiveScale:
    """Track per-coordinate physical scales from measured search events.

    The update combines robust population dispersion, recent improvement
    distances, and a success factor. No fixed global radius table is used.
    """

    def __init__(
        self,
        initial: np.ndarray,
        *,
        floor: float = 1.0e-14,
        ceiling: float = 1.0e12,
        history: int = 16,
        blending: float = 0.35,
    ):
        values = np.asarray(initial, dtype=float)
        if values.ndim != 1 or not len(values) or not np.isfinite(values).all() or (
            values <= 0.0
        ).any():
            raise ValueError("initial scales must be positive finite values")
        if not (0.0 < floor <= ceiling and math.isfinite(floor) and math.isfinite(ceiling)):
            raise ValueError("invalid scale limits")
        if not (0.0 < blending <= 1.0):
            raise ValueError("blending must be in (0, 1]")
        self.initial = values.copy()
        self.values = values.copy()
        self.floor = float(floor)
        self.ceiling = float(ceiling)
        self.history = int(history)
        self.blending = float(blending)
        self.improvements: list[deque] = [deque(maxlen=self.history) for _ in values]
        self.successes = np.zeros(len(values), dtype=float)
        self.attempts = np.zeros(len(values), dtype=float)

    @property
    def dimension(self) -> int:
        return len(self.values)

    def observe_success(self, success: bool | np.ndarray) -> float:
        mask = np.asarray(success, dtype=bool)
        if mask.ndim == 0:
            self.attempts += 1.0
            self.successes += float(mask)
            return float(self.successes.sum() / max(1.0, self.attempts.sum()))
        if mask.shape != self.values.shape:
            raise ValueError("per-coordinate success mask has wrong shape")
        self.attempts += 1.0
        self.successes += mask.astype(float)
        return float(mask.mean())

    def observe_improvement(self, displacement: np.ndarray) -> None:
        distance = np.abs(np.asarray(displacement, dtype=float))
        if distance.shape != self.values.shape or not np.isfinite(distance).all():
            raise ValueError("displacement must be finite and match scales")
        for j, value in enumerate(distance):
            if value > 0.0:
                self.improvements[j].append(float(value))

    def update(
        self,
        population: np.ndarray | None = None,
        *,
        incumbent: np.ndarray | None = None,
        displacement: np.ndarray | None = None,
        success: bool | np.ndarray | None = None,
        expand: float = 1.0,
        recalibrate: bool = False,
    ) -> np.ndarray:
        if expand <= 0.0 or not math.isfinite(expand):
            raise ValueError("expand must be positive and finite")
        if displacement is not None:
            self.observe_improvement(displacement)
        rate = 0.5 if success is None else self.observe_success(success)
        proposal = self.values.copy()
        dispersion = None
        if population is not None:
            pop = np.asarray(population, dtype=float)
            if pop.ndim != 2 or pop.shape[1] != self.dimension or len(pop) < 2:
                raise ValueError("population must be a 2-D matrix with at least two rows")
            q25, q75 = np.nanpercentile(pop, (25.0, 75.0), axis=0)
            dispersion = np.maximum(0.0, (q75 - q25) / 1.349)
            finite = np.isfinite(dispersion)
            proposal[finite] = dispersion[finite]
        if incumbent is not None:
            center = np.asarray(incumbent, dtype=float)
            if center.shape != self.values.shape:
                raise ValueError("incumbent shape mismatch")
            # Success shrinks a window; failure/expansion preserves or grows it.
            factor = (0.72 + 0.55 * rate) * expand
            proposal = proposal * factor
            if dispersion is not None:
                proposal = np.maximum(proposal, dispersion)
        for j, distances in enumerate(self.improvements):
            if distances:
                recent = np.median(np.fromiter(distances, dtype=float))
                proposal[j] = max(proposal[j], 1.75 * recent)
        alpha = 1.0 if recalibrate else self.blending
        updated = (1.0 - alpha) * self.values + alpha * proposal
        if incumbent is not None:
            magnitude = np.maximum(1.0, np.abs(np.asarray(incumbent, dtype=float)))
            lower = self.floor * magnitude
            # Ceiling tracks the coordinate's own magnitude instead of a single
            # global box, so variables at 1e-8 and 1e8 remain usable together.
            upper = self.ceiling * magnitude
        else:
            lower = np.full(self.dimension, self.floor)
            upper = np.full(self.dimension, self.ceiling)
        self.values = np.clip(updated, lower, upper)
        return self.values.copy()

    def relative_step(
        self,
        incumbent: np.ndarray | None = None,
        *,
        base: float = 1.0e-3,
        floor: float = 1.0e-12,
    ) -> np.ndarray:
        if base <= 0.0 or not math.isfinite(base) or floor <= 0.0:
            raise ValueError("positive finite step factors are required")
        steps = base * self.values
        if incumbent is not None:
            center = np.asarray(incumbent, dtype=float)
            if center.shape != self.values.shape:
                raise ValueError("incumbent shape mismatch")
            magnitude = np.maximum(1.0, np.abs(center))
            steps = np.maximum(steps, base * magnitude)
            steps = np.maximum(steps, floor * magnitude)
        return steps

    def window(
        self,
        center: np.ndarray,
        *,
        lower: np.ndarray | None = None,
        upper: np.ndarray | None = None,
        radius: float = 6.0,
        expand: float = 1.0,
    ) -> tuple[np.ndarray, np.ndarray]:
        if radius <= 0.0 or not math.isfinite(radius) or expand <= 0.0:
            raise ValueError("positive finite radius and expansion are required")
        center = np.asarray(center, dtype=float)
        if center.shape != self.values.shape:
            raise ValueError("center shape mismatch")
        half = radius * expand * self.values
        lo = center - half
        hi = center + half
        if lower is not None:
            bound = np.asarray(lower, dtype=float)
            lo = np.where(np.isfinite(bound), np.maximum(lo, bound), lo)
            finite = np.isfinite(bound)
            hi = np.where(finite, np.maximum(hi, np.where(finite, bound, -np.inf)), hi)
        if upper is not None:
            bound = np.asarray(upper, dtype=float)
            hi = np.where(np.isfinite(bound), np.minimum(hi, bound), hi)
            finite = np.isfinite(bound)
            lo = np.where(finite, np.minimum(lo, np.where(finite, bound, np.inf)), lo)
        # A very narrow improvement can put both sides on one value; widen to
        # adjacent floating-point values where possible.
        same = lo >= hi
        if same.any():
            lo = np.where(same, center - np.maximum(self.values, np.spacing(np.abs(center))), lo)
            hi = np.where(same, center + np.maximum(self.values, np.spacing(np.abs(center))), hi)
        return np.asarray(lo, dtype=float), np.asarray(hi, dtype=float)

    def report(self) -> dict:
        return {
            "values": self.values.tolist(),
            "success_rate": float(self.successes.sum() / max(1.0, self.attempts.sum())),
            "attempts": float(self.attempts.sum()),
        }
