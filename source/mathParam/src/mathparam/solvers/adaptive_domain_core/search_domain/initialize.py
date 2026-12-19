"""Low-discrepancy multi-scale initialization with explicit-zero handling."""
from __future__ import annotations

import math

import numpy as np

from .spec import DomainSpec, ParameterSpec


_SMALL = 1.0e-12
_FAR = 1.0e6
_PROFILES = ("balanced", "compact", "log_dominant")


def _check_profile(profile: str) -> str:
    if profile not in _PROFILES:
        raise ValueError("profile must be balanced, compact, or log_dominant")
    return profile


def _primes(count: int) -> list[int]:
    primes: list[int] = []
    value = 2
    while len(primes) < count:
        is_prime = True
        for prime in primes:
            if prime * prime > value:
                break
            if value % prime == 0:
                is_prime = False
                break
        if is_prime:
            primes.append(value)
        value += 1
    return primes


def _halton_uniform(n: int, dimensions: int, rng: np.random.Generator) -> np.ndarray:
    """Randomly shifted Halton points in (0,1), with independent bases."""
    result = np.empty((n, dimensions), dtype=float)
    shifts = rng.random(dimensions)
    for j, base in enumerate(_primes(dimensions)):
        column = np.empty(n, dtype=float)
        for row in range(n):
            code = row + 1
            inverse = 1.0 / base
            value = 0.0
            while code:
                code, digit = divmod(code, base)
                value += digit * inverse
                inverse /= base
            column[row] = value
        result[:, j] = (column + shifts[j]) % 1.0
    return result


def _log_from_uniform(u: float, low: float, high: float) -> float:
    if low <= 0.0 or high < low:
        raise ValueError("log strata need positive ordered limits")
    return math.exp(math.log(low) + u * (math.log(high) - math.log(low)))


def _integer_cast(values: np.ndarray, item: ParameterSpec) -> np.ndarray:
    values = np.rint(values)
    if item.binary:
        values = np.rint(np.clip(values, 0.0, 1.0))
    return values


def _map_unbounded_no_initial(
    item: ParameterSpec,
    magnitude_u: np.ndarray,
    sign_u: np.ndarray,
    profile: str,
) -> np.ndarray:
    m = len(magnitude_u)
    scale = item.scale
    profiles = {
        "balanced": (0.15, 0.60, 0.25),
        "compact": (0.05, 0.50, 0.10, 0.35),
        "log_dominant": (0.15, 0.25, 0.60),
    }
    values = np.empty(m, dtype=float)
    for i, u in enumerate(magnitude_u):
        if profile == "compact":
            micro, moderate, tail, linear = profiles[profile]
            if u < micro:
                magnitude = _log_from_uniform(
                    u / micro, _SMALL * scale, 1.0e-3 * scale
                )
            elif u < micro + moderate:
                magnitude = _log_from_uniform(
                    (u - micro) / moderate, 1.0e-3 * scale, 10.0 * scale
                )
            elif u < micro + moderate + tail:
                magnitude = _log_from_uniform(
                    (u - micro - moderate) / tail, 10.0 * scale, _FAR * scale
                )
            else:
                linear = (u - micro - moderate - tail) / linear
                magnitude = 3.0 * scale * linear
        else:
            micro, moderate, tail = profiles[profile]
            if u < micro:
                magnitude = _log_from_uniform(
                    u / micro, _SMALL * scale, 1.0e-3 * scale
                )
            elif u < micro + moderate:
                magnitude = _log_from_uniform(
                    (u - micro) / moderate, 1.0e-3 * scale, 10.0 * scale
                )
            else:
                magnitude = _log_from_uniform(
                    (u - micro - moderate) / tail, 10.0 * scale, _FAR * scale
                )
        values[i] = -magnitude if sign_u[i] < 0.5 else magnitude
    return _integer_cast(values, item) if item.integer else values


def _map_unbounded_explicit(
    item: ParameterSpec,
    magnitude_u: np.ndarray,
    sign_u: np.ndarray,
) -> np.ndarray:
    m = len(magnitude_u)
    x0 = float(item.initial)
    scale = item.scale
    values = np.empty(m, dtype=float)
    if x0 == 0.0:
        for i, (u, branch) in enumerate(zip(magnitude_u, sign_u, strict=True)):
            if u < 0.50:
                values[i] = ((u / 0.50) * 2.0 - 1.0) * 0.5 * scale
            elif u < 0.85:
                magnitude = _log_from_uniform(
                    (u - 0.50) / 0.35, _SMALL * scale, 0.01 * scale
                )
                values[i] = -magnitude if branch < 0.5 else magnitude
            elif u < 0.95:
                magnitude = _log_from_uniform(
                    (u - 0.85) / 0.10, 0.01 * scale, 1.0e3 * scale
                )
                values[i] = -magnitude if branch < 0.5 else magnitude
            else:
                magnitude = _log_from_uniform(
                    (u - 0.95) / 0.05, 1.0e3 * scale, _FAR * scale
                )
                values[i] = -magnitude if branch < 0.5 else magnitude
    else:
        for i, (u, branch) in enumerate(zip(magnitude_u, sign_u, strict=True)):
            if u < 0.55:
                values[i] = (0.5 + u / 0.55) * x0
            elif u < 0.80:
                local = (u - 0.55) / 0.25
                factor = (
                    _log_from_uniform(local, 0.01, 0.5)
                    if branch < 0.5
                    else _log_from_uniform(local, 1.5, 100.0)
                )
                values[i] = factor * x0
            elif u < 0.95:
                magnitude = abs(x0) * _log_from_uniform(
                    (u - 0.80) / 0.15, 1.0e-6, 1.0e6
                )
                values[i] = -magnitude if branch < 0.5 else magnitude
            else:
                upper = _FAR * max(scale, abs(x0))
                lower = max(5.0 * abs(x0), scale)
                magnitude = _log_from_uniform(
                    (u - 0.95) / 0.05, lower, upper
                )
                values[i] = -magnitude if branch < 0.5 else magnitude
    if item.integer:
        values = _integer_cast(values, item)
    return values


def _map_one_sided(
    item: ParameterSpec,
    uniform: np.ndarray,
    profile: str,
) -> np.ndarray:
    lower_side = item.has_lower
    anchor = float(item.lower if lower_side else item.upper)
    sign = 1.0 if lower_side else -1.0
    scale = item.scale
    values = np.empty(len(uniform), dtype=float)
    if item.has_initial:
        x0 = float(item.initial)
        spread = max(0.5 * abs(x0 - anchor), 0.5 * scale)
        lower = max(scale, 1.0e-6 * abs(x0))
        upper = _FAR * max(scale, abs(x0))
        for i, u in enumerate(uniform):
            if u < 0.70:
                local = (u / 0.70) * 2.0 - 1.0
                values[i] = x0 + local * spread
            else:
                local = (u - 0.70) / 0.30
                values[i] = anchor + sign * _log_from_uniform(local, lower, upper)
    else:
        profiles = {
            "balanced": (0.10, 0.70, 0.20, 100.0),
            "compact": (0.05, 0.85, 0.10, 20.0),
            "log_dominant": (0.10, 0.30, 0.60, 10.0),
        }
        micro, linear, tail, linear_high = profiles[profile]
        for i, u in enumerate(uniform):
            if u < micro:
                offset = _log_from_uniform(
                    u / micro, _SMALL * scale, 1.0e-3 * scale
                )
            elif u < micro + linear:
                offset = linear_high * scale * ((u - micro) / linear)
            else:
                offset = _log_from_uniform(
                    (u - micro - linear) / tail,
                    linear_high * scale,
                    _FAR * scale,
                )
            values[i] = anchor + sign * offset
    if item.integer:
        values = _integer_cast(values, item)
    if lower_side:
        values = np.maximum(values, anchor)
    else:
        values = np.minimum(values, anchor)
    return values


def _map_bounded(item: ParameterSpec, uniform: np.ndarray) -> np.ndarray:
    lo, hi = float(item.lower), float(item.upper)
    if lo == hi:
        return np.full(len(uniform), lo)
    if item.integer:
        cells = int(hi - lo + 1)
        values = np.floor(lo + uniform * cells)
        return np.clip(values, lo, hi)
    return lo + (hi - lo) * uniform


def sample_domain(
    spec: DomainSpec,
    n: int,
    rng: np.random.Generator | None = None,
    *,
    profile: str = "balanced",
) -> np.ndarray:
    """Return ``n`` physical candidates in a randomized Halton design.

    Scale and sign use independent low-discrepancy coordinates. Explicit
    initial values, including zero, occupy row zero exactly and are never
    conflated with an absent initial value.
    """
    if isinstance(n, bool) or not isinstance(n, (int, np.integer)) or n < 1:
        raise ValueError("n must be a positive integer")
    if rng is None:
        rng = np.random.default_rng()
    profile = _check_profile(profile)
    n = int(n)
    d = spec.dimension
    out = np.empty((n, d), dtype=float)
    rows = n - 1 if spec.has_initial else n
    design = _halton_uniform(rows, 2 * d, rng) if rows else np.empty((0, 2 * d))
    for j, item in enumerate(spec.parameters):
        magnitude_u = design[:, j]
        sign_u = design[:, d + j]
        if item.fixed:
            column = np.full(rows, float(item.lower))
        elif item.bounded:
            column = _map_bounded(item, magnitude_u)
        elif item.unbounded:
            column = (
                _map_unbounded_explicit(item, magnitude_u, sign_u)
                if item.has_initial
                else _map_unbounded_no_initial(
                    item, magnitude_u, sign_u, profile
                )
            )
        else:
            column = _map_one_sided(item, magnitude_u, profile)
        if spec.has_initial:
            out[0, j] = item.initial
            if rows:
                out[1:, j] = column
        else:
            out[:, j] = column
    if spec.has_initial:
        if rows > 1:
            order = rng.permutation(rows) + 1
            out[1:] = out[order]
    else:
        out = out[rng.permutation(n)]
    return out
