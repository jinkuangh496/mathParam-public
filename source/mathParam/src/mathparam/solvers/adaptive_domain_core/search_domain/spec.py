"""Explicit domain description without sentinel bounds or initial values."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable, Sequence

import numpy as np


def _optional_real(value, label):
    if value is None:
        return None
    number = float(value)
    if math.isnan(number):
        raise ValueError(f"{label} cannot be NaN")
    return number


@dataclass(frozen=True)
class ParameterSpec:
    """One coordinate.

    ``None`` means that a bound or an initial value was not supplied. An
    explicit zero is stored as ``0.0`` and therefore remains distinguishable
    from a missing value.
    """

    lower: float | None = None
    upper: float | None = None
    initial: float | None = None
    integer: bool = False
    binary: bool = False
    scale: float = 1.0

    def __post_init__(self):
        lower = _optional_real(self.lower, "lower")
        upper = _optional_real(self.upper, "upper")
        if lower == -math.inf:
            lower = None
        if upper == math.inf:
            upper = None
        if lower == math.inf:
            raise ValueError("lower bound cannot be +inf")
        if upper == -math.inf:
            raise ValueError("upper bound cannot be -inf")
        if self.binary and not self.integer:
            object.__setattr__(self, "integer", True)
        if self.binary:
            lower = 0.0 if lower is None or lower < 0.0 else lower
            upper = 1.0 if upper is None or upper > 1.0 else upper
            if lower > 0.0 or upper < 1.0:
                raise ValueError("binary coordinate must contain both 0 and 1")
        if self.integer:
            if lower is not None:
                lower = float(math.ceil(lower))
            if upper is not None:
                upper = float(math.floor(upper))
        if lower is not None and upper is not None and lower > upper:
            raise ValueError("empty interval")
        if lower is not None and lower == upper:
            upper = lower
        initial = _optional_real(self.initial, "initial")
        if initial is not None:
            if not math.isfinite(initial):
                raise ValueError("initial value must be finite")
            if lower is not None and initial < lower:
                raise ValueError("initial value is below the lower bound")
            if upper is not None and initial > upper:
                raise ValueError("initial value is above the upper bound")
            if self.integer and float(initial) != round(initial):
                raise ValueError("integer coordinate needs an integral initial value")
        scale = float(self.scale)
        if not math.isfinite(scale) or scale <= 0.0:
            raise ValueError("scale must be finite and positive")
        object.__setattr__(self, "lower", lower)
        object.__setattr__(self, "upper", upper)
        object.__setattr__(self, "initial", initial)
        object.__setattr__(self, "scale", scale)

    @property
    def has_lower(self) -> bool:
        return self.lower is not None

    @property
    def has_upper(self) -> bool:
        return self.upper is not None

    @property
    def has_initial(self) -> bool:
        return self.initial is not None

    @property
    def fixed(self) -> bool:
        return self.lower is not None and self.upper is not None and self.lower == self.upper

    @property
    def bounded(self) -> bool:
        return self.has_lower and self.has_upper

    @property
    def unbounded(self) -> bool:
        return not self.has_lower and not self.has_upper

    @property
    def width(self) -> float | None:
        if self.bounded:
            return self.upper - self.lower
        return None


@dataclass(frozen=True)
class DomainSpec:
    """Vector domain with independently tracked presence flags."""

    parameters: tuple[ParameterSpec, ...]
    initial: tuple[float | None, ...] | None = None

    def __post_init__(self):
        parameters = tuple(self.parameters)
        if not parameters:
            raise ValueError("at least one parameter is required")
        if not all(isinstance(item, ParameterSpec) for item in parameters):
            raise TypeError("parameters must contain ParameterSpec objects")
        object.__setattr__(self, "parameters", parameters)
        initial = None
        if self.initial is not None:
            values = tuple(float(v) for v in self.initial)
            if len(values) != len(parameters):
                raise ValueError("initial vector length mismatch")
            for j, (item, value) in enumerate(zip(parameters, values, strict=True)):
                if not math.isfinite(value):
                    raise ValueError(f"initial value {j} must be finite")
                if item.has_lower and value < item.lower:
                    raise ValueError(f"initial value {j} is below lower bound")
                if item.has_upper and value > item.upper:
                    raise ValueError(f"initial value {j} is above upper bound")
                if item.integer and value != round(value):
                    raise ValueError(f"initial value {j} must be integral")
            initial = values
        object.__setattr__(self, "initial", initial)

    @classmethod
    def from_bounds(
        cls,
        bounds: Sequence[Sequence[float | None]],
        *,
        x0: Sequence[float] | None = None,
        integrality: Sequence[bool] | None = None,
        binary: Sequence[bool] | None = None,
        scale: float | Sequence[float] | None = None,
        initial_present: bool | None = None,
    ) -> "DomainSpec":
        raw = list(bounds)
        if not raw or any(len(row) != 2 for row in raw):
            raise ValueError("bounds must be a nonempty sequence of pairs")
        d = len(raw)

        def flags(value, name):
            if value is None:
                return [False] * d
            result = list(value)
            if len(result) != d or not all(isinstance(v, (bool, np.bool_)) for v in result):
                raise ValueError(f"{name} must be a boolean vector matching bounds")
            return [bool(v) for v in result]

        integers = flags(integrality, "integrality")
        bits = flags(binary, "binary")
        if scale is None:
            scales = [1.0] * d
        elif np.ndim(scale) == 0:
            scales = [float(scale)] * d
        else:
            scales = [float(v) for v in scale]
            if len(scales) != d:
                raise ValueError("scale length mismatch")

        values = None if x0 is None else np.asarray(x0, dtype=float)
        if values is not None and (values.ndim != 1 or len(values) != d):
            raise ValueError("x0 must be a one-dimensional vector matching bounds")
        if initial_present is not None and initial_present != (x0 is not None):
            raise ValueError("initial_present disagrees with x0")
        params = []
        for j, (pair, integer, bit, unit) in enumerate(
            zip(raw, integers, bits, scales, strict=True)
        ):
            initial = None if values is None else float(values[j])
            params.append(
                ParameterSpec(
                    lower=pair[0],
                    upper=pair[1],
                    initial=initial,
                    integer=integer or bit,
                    binary=bit,
                    scale=unit,
                )
            )
        return cls(tuple(params), None if values is None else tuple(float(v) for v in values))

    @property
    def dimension(self) -> int:
        return len(self.parameters)

    @property
    def has_initial(self) -> bool:
        return self.initial is not None

    @property
    def lower(self) -> np.ndarray:
        return np.array(
            [-math.inf if p.lower is None else p.lower for p in self.parameters],
            dtype=float,
        )

    @property
    def upper(self) -> np.ndarray:
        return np.array(
            [math.inf if p.upper is None else p.upper for p in self.parameters],
            dtype=float,
        )

    @property
    def lower_present(self) -> np.ndarray:
        return np.array([p.has_lower for p in self.parameters], dtype=bool)

    @property
    def upper_present(self) -> np.ndarray:
        return np.array([p.has_upper for p in self.parameters], dtype=bool)

    @property
    def integer(self) -> np.ndarray:
        return np.array([p.integer for p in self.parameters], dtype=bool)

    @property
    def binary(self) -> np.ndarray:
        return np.array([p.binary for p in self.parameters], dtype=bool)

    @property
    def fixed(self) -> np.ndarray:
        return np.array([p.fixed for p in self.parameters], dtype=bool)

    @property
    def scales(self) -> np.ndarray:
        return np.array([p.scale for p in self.parameters], dtype=float)

    @property
    def has_missing_bound(self) -> bool:
        return any(not (p.has_lower and p.has_upper) for p in self.parameters)

    @property
    def initial_vector(self) -> np.ndarray | None:
        return None if self.initial is None else np.array(self.initial, dtype=float)

    def bounds_list(self) -> list[tuple[float | None, float | None]]:
        return [(p.lower, p.upper) for p in self.parameters]

    def finite_bounds_list(self) -> list[tuple[float, float]]:
        if any(not p.bounded for p in self.parameters):
            raise ValueError("domain still has an unbounded coordinate")
        return [(float(p.lower), float(p.upper)) for p in self.parameters]
