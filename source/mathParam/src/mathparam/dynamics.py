"""Real, explicit ODEs using the same trusted expression compiler as static models."""
from dataclasses import dataclass
import math
from time import perf_counter

import numpy as np
from scipy.integrate import solve_bvp, solve_ivp

from .logging_api import get_logger
from .model import Diagnostic, Expr, RunStopped


log = get_logger(__name__)
MAX_RHS = 1_000_000
MAX_TIMES = 100_000
MAX_CELLS = 1_000_000
MAX_BVP_NODES = 2048
MAX_REFINED_NODES = 8192  # Internal adaptive mesh only, still charged against the RHS limit.
IVP_RTOL, IVP_ATOL = 1e-10, 1e-12
BVP_TOL, ENDPOINT_TOL = 1e-8, 1e-10


@dataclass(frozen=True, slots=True)
class Dynamics:
    time: str
    start: float
    stop: float
    step: float
    names: tuple[str, ...]
    rhs: tuple[Expr, ...]
    initial: tuple[Expr, ...] = ()
    outputs: tuple[tuple[str, Expr], ...] = ()
    boundary: tuple[tuple[str, str, Expr], ...] = ()
    samples: tuple[tuple[str, str, float], ...] = ()

    @property
    def algorithm(self):
        return "scipy.integrate.solve_bvp" if self.boundary else "scipy.integrate.solve_ivp.DOP853"


@dataclass(frozen=True, slots=True)
class Trajectory:
    times: tuple[float, ...]
    names: tuple[str, ...]
    values: tuple[tuple[float | None, ...], ...]
    rhs_count: int


class RhsBudget:
    """A per-run ledger. One complete state vector at one time costs one unit."""
    def __init__(self, limit=200_000, cancelled=None):
        if type(limit) is not int or not 0 < limit < 2**53:
            raise Diagnostic("E052", detail="max_rhs")
        self.limit = min(limit, MAX_RHS)
        self.used = 0
        self.cancelled = cancelled

    @property
    def remaining(self):
        return self.limit - self.used

    def poll(self):
        if self.cancelled is not None:
            flag = self.cancelled
            requested = flag() if callable(flag) else flag.is_set()
            if requested:
                raise RunStopped("cancelled")

    def take(self, count=1):
        self.poll()
        if type(count) is not int or count <= 0:
            raise Diagnostic("E052", detail="rhs_batch")
        if count > self.remaining:
            raise RunStopped("rhs_limit")
        self.used += count


def _number(value):
    return (isinstance(value, (int, float, np.integer, np.floating))
            and not isinstance(value, bool) and math.isfinite(value))


def _intervals(spec):
    if not all(map(_number, (spec.start, spec.stop, spec.step))) or spec.start == spec.stop or spec.step <= 0:
        raise Diagnostic("E026", detail="timeline")
    ratio = abs(float(spec.stop) - float(spec.start)) / float(spec.step)
    if not math.isfinite(ratio) or ratio > MAX_RHS:
        raise Diagnostic("E053", detail="integration_steps")
    # Decimal input such as 0.9 / 0.3 must not create a nearly duplicate last row.
    whole = round(ratio)
    count = max(1, whole if abs(ratio-whole) <= 4*math.ulp(ratio) else math.ceil(ratio))
    if spec.boundary and count + 1 > MAX_BVP_NODES:
        raise Diagnostic("E053", detail="boundary_mesh")
    return count


def _check_size(spec, length):
    if length > MAX_TIMES or length * max(len(spec.names), len(spec.outputs)) > MAX_CELLS:
        raise Diagnostic("E053", detail="time_samples")


def report_times(spec: Dynamics) -> tuple[float, ...]:
    """Produce regular report points plus the exact endpoint, without cumulative drift."""
    count = _intervals(spec)
    _check_size(spec, count + 1)
    step = spec.step if spec.start < spec.stop else -spec.step
    grid = tuple(float(spec.start + i*step) for i in range(count)) + (float(spec.stop),)
    return validate_times(spec, grid)


def validate_times(spec: Dynamics, times) -> tuple[float, ...]:
    """Keep provided observation times in source order. Never resample a measured table."""
    _intervals(spec)
    if not len(times):
        return report_times(spec)
    _check_size(spec, len(times))
    lo, hi = sorted((spec.start, spec.stop))
    forward = spec.stop > spec.start
    previous = None
    for t in times:
        if not _number(t) or not lo <= t <= hi:
            raise Diagnostic("E030", detail="time_range")
        if previous is not None and ((forward and t <= previous) or (not forward and t >= previous)):
            raise Diagnostic("E030", detail="time_order")
        previous = t
    return tuple(map(float, times))


def _real(value, shape):
    array = np.asarray(value)
    if array.dtype.kind not in "iuf" or not np.isfinite(array).all():
        raise Diagnostic("E056", detail="ode_value")
    if array.ndim == 0:
        return np.full(shape, float(array)) if shape else float(array)
    if array.shape != shape:
        raise Diagnostic("E050", detail="ode_shape")
    return array.astype(np.float64, copy=False)


def validate_scalar(expr: Expr):
    """State columns must stay independent under the vectorized BVP callback."""
    from .language._lex import EXTENDED_ARITY
    pending = [expr]
    while pending:
        node = pending.pop()
        if (node.op not in {"number", "name", "+", "-", "*", "/", "^", "abs", "sin", "cos", "exp", "sqrt", "log"}
                and (node.op not in EXTENDED_ARITY or node.op in {"sample_at", "pair", "pick", "conj"})):
            raise Diagnostic("E050", node.span, "ode_scalar")
        pending.extend(node.args)


def _check_spec(spec):
    _intervals(spec)
    n = len(spec.names)
    if not n or len(spec.rhs) != n:
        raise Diagnostic("E050", detail="state_equations")
    if n > (12 if spec.boundary else 64) or len(spec.outputs) > 64:
        raise Diagnostic("E053", detail="ode_dimensions")
    names = (spec.time, *spec.names)
    outputs = [name for name, _ in spec.outputs]
    for group in (names, (spec.time, *outputs)):
        if any(not isinstance(v, str) or not v for v in group) or len(set(group)) != len(group):
            raise Diagnostic("E020", detail="ode_names")
    if spec.boundary:
        pairs = [(name, side) for name, side, _ in spec.boundary]
        if (spec.initial or len(pairs) != n or len(set(pairs)) != n or
                any(name not in spec.names or side not in ("start", "stop") for name, side in pairs)):
            raise Diagnostic("E050", detail="boundary_conditions")
    elif len(spec.initial) != n:
        raise Diagnostic("E050", detail="initial_conditions")
    for expr in (*spec.rhs, *spec.initial, *(item[-1] for item in (*spec.boundary, *spec.outputs))):
        validate_scalar(expr)


class _System:
    """One immutable model's compiled expressions, with fresh state for each parameter point."""

    def __init__(self, spec: Dynamics, compile_formula, scalar_rates=None):
        self.spec = spec
        self.names = tuple(name for name, _ in spec.outputs) or spec.names
        self.rates = {}

        def rate_refs(expr):
            if expr.op == "rateof":
                state = expr.args[0]
                if spec.boundary or state.op != "name" or state.value not in spec.names:
                    raise Diagnostic("E050", expr.span, "implicit_rate")
                idx = spec.names.index(state.value)
                name = self.rates.setdefault(idx, f"@rate{idx}")
                return Expr("name", name, span=expr.span)
            if not expr.args:
                return expr
            return Expr(expr.op, expr.value, tuple(rate_refs(c) for c in expr.args), expr.span)

        self._rhs = tuple(compile_formula(rate_refs(expr)) for expr in spec.rhs)
        self._scalar = None
        if scalar_rates is not None and not spec.boundary and not self.rates:
            self._scalar = scalar_rates(self._rhs)
            log.debug("prepared IVP scalar rates=%s variables=%d", self._scalar is not None, len(spec.names))
        if len(self.rates) > 12:
            raise Diagnostic("E053", detail="rate_dimensions")
        self._outputs = tuple(compile_formula(expr) for _, expr in spec.outputs)
        self._initial = tuple(compile_formula(expr) for expr in spec.initial)
        self._boundary = tuple((spec.names.index(name), side, compile_formula(expr))
                               for name, side, expr in spec.boundary)

    def _integrate(self, parameters, times, counter, mask, samples):
        s = self.spec
        original = times
        if s.samples:
            times = validate_times(s, sorted(set(times).union(t for _,_,t in s.samples),
                                             reverse=s.start > s.stop))

        def scope(t, state):
            if not np.isfinite(state).all() or not np.isfinite(t).all():
                raise Diagnostic("E056", detail="ode_state")
            return {**parameters, s.time: t, **dict(zip(s.names, state, strict=True))}

        outer_calls = 0
        # A private frame for this integration only. All states are replaced
        # before the call and all derived values recomputed in dependency order.
        frame = {key: float(value) for key, value in parameters.items()}

        def rhs(t, state):
            nonlocal outer_calls
            outer_calls += 1
            if self._scalar is not None:
                counter.take(1)
                values = state.tolist()
                if not math.isfinite(t) or not all(map(math.isfinite, values)):
                    raise Diagnostic("E056", detail="ode_state")
                frame[s.time] = float(t)
                frame.update(zip(s.names, values, strict=True))
                return self._scalar(frame)
            # A BVP callback has one column per state sample, including midpoint
            # and finite-difference batches. Charge the entire batch before use.
            values = scope(t, state)
            if self.rates:
                from scipy.optimize import root
                def error(v):
                    counter.take(1)
                    values.update(zip(self.rates.values(), v, strict=True))
                    return [v[i]-_real(self._rhs[j](values), ()) for i,j in enumerate(self.rates)]
                solution = root(error, np.zeros(len(self.rates)), method="hybr",
                                options={"xtol":1e-11, "maxfev":128})
                if not np.isfinite(solution.x).all() or max(map(abs,error(solution.x)))>1e-9:
                    raise Diagnostic("E051", detail="implicit_rate")
            counter.take(int(np.size(t)))
            return np.asarray([_real(formula(values), np.shape(t)) for formula in self._rhs])

        if s.boundary:
            states = self._solve_boundary(parameters, times, rhs, counter)
        else:
            start_scope = {**parameters, s.time: s.start}
            y0 = [_real(f(start_scope), ()) for f in self._initial]
            previous = counter.used
            result = solve_ivp(rhs, (s.start, s.stop), y0, method="DOP853", max_step=s.step,
                               t_eval=times, rtol=IVP_RTOL, atol=IVP_ATOL, vectorized=False)
            if not result.success or result.status != 0 or not np.array_equal(result.t, times):
                raise Diagnostic("E051", detail="initial_solution")
            if outer_calls != result.nfev or (not self.rates and counter.used - previous != result.nfev):
                raise Diagnostic("E051", detail="rhs_accounting")
            states = result.y

        counter.poll()
        if s.samples:
            offsets = {t:i for i,t in enumerate(times)}
            for key, name, when in s.samples:
                samples[key] = _real(states[s.names.index(name), offsets[when]], ())
            states = states[:, [offsets[t] for t in original]]
            times = original
        columns = scope(np.asarray(times), states)
        if mask is not None:
            # Only the report expressions are masked. The state solution, its
            # interpolation times and all numerical RHS calls remain unchanged.
            output = np.full(mask.shape, None, dtype=object)
            for column, active in enumerate(mask.T):
                counter.poll()
                count = int(np.count_nonzero(active))
                if not count:
                    continue
                if self._outputs:
                    selected = scope(columns[s.time][active], states[:, active])
                    output[active, column] = _real(self._outputs[column](selected), (count,))
                else:
                    output[active, column] = states[column, active]
            return tuple(map(tuple, output.tolist()))
        if self._outputs:
            states = np.asarray([_real(f(columns), (len(times),)) for f in self._outputs])
        return tuple(map(tuple, states.T.tolist()))

    def _solve_boundary(self, parameters, times, rhs, counter):
        s = self.spec
        mesh = np.array(report_times(s))
        forward = s.start < s.stop
        if not forward:
            mesh = mesh[::-1].copy()
        targets, coupled = {}, {}
        for index, side, fn in self._boundary:
            t = s.start if side == "start" else s.stop
            right = (side == "stop") == forward
            if getattr(fn, "variables", set()).intersection(s.names):
                coupled[index,right] = t,fn
            else:
                targets[index, right] = _real(fn({**parameters, s.time: t}), ())

        def boundary(a, b):
            counter.poll()
            residuals = [(b if right else a)[i] - target for (i, right), target in targets.items()]
            for (i,right), (t,fn) in coupled.items():
                point = b if right else a
                scope = {**parameters, s.time: t, **dict(zip(s.names,point,strict=True))}
                residuals.append(point[i]-_real(fn(scope), ()))
            return np.asarray(residuals)

        guess = np.zeros((len(s.names), len(mesh)))
        for i in range(len(s.names)):
            left, right = targets.get((i, False)), targets.get((i, True))
            if left is not None and right is not None:
                guess[i] = np.interp(mesh, [mesh[0], mesh[-1]], [left, right])
            elif left is not None or right is not None:
                guess[i] = left if left is not None else right
        result = solve_bvp(rhs, boundary, mesh, guess, tol=BVP_TOL, bc_tol=ENDPOINT_TOL,
                           max_nodes=min(MAX_REFINED_NODES, MAX_CELLS//len(s.names)))
        log.debug("boundary status=%s initial=%d refined=%d rhs=%d", result.status, len(mesh),
                  len(result.x), counter.used)
        if not result.success or result.status != 0:
            raise Diagnostic("E051", detail="boundary_solution")
        residual = boundary(result.y[:, 0], result.y[:, -1])
        if not np.all(np.abs(residual) <= ENDPOINT_TOL) or not np.all(result.rms_residuals <= BVP_TOL):
            raise Diagnostic("E051", detail="boundary_residual")
        return result.sol(np.asarray(times))

    def run(self, parameters, times, counter: RhsBudget, *, mask=None, samples=None) -> Trajectory:
        """Optional row-major mask selects output cells without deleting time points."""
        start = perf_counter()
        before = counter.used
        method = self.spec.algorithm
        try:
            counter.poll()
            times = validate_times(self.spec, times)
            if mask is not None:
                if (type(mask) not in (tuple, list) or len(mask) != len(times) * len(self.names)
                        or any(type(value) is not bool for value in mask)):
                    raise Diagnostic("E030", detail="ode_mask")
                mask = None if all(mask) else np.asarray(mask, dtype=bool).reshape(len(times), len(self.names))
            if set(parameters).intersection((self.spec.time, *self.spec.names)):
                raise Diagnostic("E020", detail="state_parameter")
            if not all(map(_number, parameters.values())):
                raise Diagnostic("E026", detail="ode_parameter")
            if before == 0:
                log.debug("ode start method=%s times=%d limit=%d", method, len(times), counter.limit)
            with np.errstate(divide="raise", over="raise", invalid="raise", under="ignore"):
                values = self._integrate(dict(parameters), times, counter, mask, samples if samples is not None else {})
            counter.poll()
        except (Diagnostic, RunStopped) as exc:
            log.info("ode stopped method=%s code=%s rhs=%d elapsed=%.6f",
                     method, exc.code, counter.used-before, perf_counter()-start)
            raise
        except (ArithmeticError, ValueError, np.linalg.LinAlgError) as exc:
            log.exception("ode numerical error method=%s rhs=%d elapsed=%.6f",
                          method, counter.used-before, perf_counter()-start)
            raise Diagnostic("E051", detail="ode_numerical") from exc
        except Exception:
            log.exception("ode failed method=%s rhs=%d elapsed=%.6f",
                          method, counter.used-before, perf_counter()-start)
            raise
        if before == 0:
            log.debug("ode complete method=%s rhs=%d elapsed=%.6f", method, counter.used, perf_counter()-start)
        return Trajectory(times, self.names, values, counter.used-before)


def prepare_system(spec: Dynamics, compile_formula, *, scalar_rates=None):
    """Check shape and compile once. No boundary values, dynamics or parameters are evaluated."""
    _check_spec(spec)
    return _System(spec, compile_formula, scalar_rates)


def run_system(spec: Dynamics, parameters, times, compile_formula, counter: RhsBudget, *, mask=None) -> Trajectory:
    return prepare_system(spec, compile_formula).run(parameters, times, counter, mask=mask)
