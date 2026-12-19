"""Align normalized prediction curves with the original observation rows.

The sampler owns the boundary between a prediction backend and the existing fit
scorer.  It validates the normalized result protocol, reuses interpolation
plans for repeated axes, and never extrapolates outside a prediction grid.

PCHIP follows Fritsch & Butland (1984), doi:10.1137/0905021, with endpoint
rules as in scipy.interpolate.PchipInterpolator (SciPy, BSD-3-Clause).
See resources/ALGORITHM-SOURCES.md and the distributed SciPy license.
"""

from collections import OrderedDict
from collections.abc import Mapping
import numbers

import numpy as np

from .logging_api import get_logger
from .model import Diagnostic, Span

log = get_logger(__name__)

METHODS = frozenset(("linear", "pchip", "previous", "nearest", "exact"))
_TOLERANCE = 32.0 * np.finfo(np.float64).eps

_STATUS_OK = 0
_STATUS_NONFINITE = 1
_STATUS_BELOW = 2
_STATUS_ABOVE = 3
_STATUS_EXACT_MISS = 4
_STATUS_AMBIGUOUS = 5

_STATUS_DETAILS = {
    _STATUS_NONFINITE: "prediction_observed_axis_nonfinite",
    _STATUS_BELOW: "prediction_observation_below_grid",
    _STATUS_ABOVE: "prediction_observation_above_grid",
    _STATUS_EXACT_MISS: "prediction_exact_miss",
    _STATUS_AMBIGUOUS: "prediction_axis_ambiguous",
}

_MAX_PLAN_ENTRIES = 128
_MAX_PLAN_BYTES = 64 * 1024 * 1024


def _span(value):
    span = getattr(value, "span", None)
    return span if isinstance(span, Span) else Span()


def _number_text(value):
    return format(float(value), ".17g")


def _context(*, call=None, table=None, response=None, row=None, **fields):
    parts = []
    if call is not None:
        parts.append(f"call={int(call)}")
    if table is not None:
        parts.append(f"table={int(table)}")
    if response is not None:
        parts.append(f"response={response}")
    if row is not None:
        parts.append(f"row={row}")
    for name, value in fields.items():
        if value is None:
            continue
        if isinstance(value, float):
            value = _number_text(value)
        parts.append(f"{name}={value}")
    return ";".join(parts)


def _issue(code, token, span=None, **context):
    suffix = _context(**context)
    return Diagnostic(code, span if isinstance(span, Span) else Span(),
                      f"{token}:{suffix}" if suffix else token)


def _axis_span(call):
    axis = getattr(call, "axis", "")
    if axis:
        for arg in getattr(call, "args", ()):
            if getattr(arg, "name", "") == axis and getattr(arg, "kind", "") in ("column", "slice"):
                span = getattr(arg, "span", None)
                if isinstance(span, Span):
                    return span
    return _span(call)


def _table_id(value, span, *, call=None, field="id"):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)):
        raise _issue("E055", "prediction_table_id", span, call=call, field=field)
    result = int(value)
    if result <= 0:
        raise _issue("E055", "prediction_table_id", span, call=call, field=field)
    return result


def _real_vector(value, *, span, token_type, token_shape, token_complex, context,
                 shape=None, complex_type="E056"):
    """Convert one normalized numeric vector without silently dropping complex parts."""
    try:
        raw = np.asarray(value)
    except Exception:
        raise _issue("E055", token_type, span, **context) from None
    if raw.ndim != 1 or (shape is not None and raw.shape[0] != shape):
        raise _issue("E055", token_shape, span, **context,
                     **({"expected": shape, "actual": list(raw.shape)} if shape is not None else {}))
    if raw.dtype.kind in "iuf":
        return np.asarray(raw, dtype=np.float64)
    if np.iscomplexobj(raw):
        raise _issue(complex_type, token_complex, span, **context)
    if raw.dtype.kind == "O":
        for item in raw:
            if isinstance(item, (str, bytes, bool, np.bool_, complex, np.complexfloating)):
                raise _issue("E055", token_type, span, **context)
            if item is not None and not isinstance(item, numbers.Real):
                raise _issue("E055", token_type, span, **context)
        try:
            return raw.astype(np.float64)
        except (TypeError, ValueError, OverflowError):
            raise _issue("E055", token_type, span, **context) from None
    raise _issue("E055", token_type, span, **context)


def _row_numbers(value, size, *, span, call=None, table=None):
    if value is None:
        return np.arange(1, size + 1, dtype=np.int64)
    try:
        raw = np.asarray(value)
    except Exception:
        raise _issue("E055", "prediction_row_numbers", span, call=call, table=table) from None
    if raw.ndim != 1 or raw.shape[0] != size or np.iscomplexobj(raw):
        raise _issue("E055", "prediction_row_numbers", span, call=call, table=table)
    if raw.dtype.kind in "iu":
        return raw.astype(np.int64, copy=True)
    if raw.dtype.kind == "f":
        if not np.isfinite(raw).all() or not np.equal(raw, np.floor(raw)).all():
            raise _issue("E055", "prediction_row_numbers", span, call=call, table=table)
        return raw.astype(np.int64, copy=True)
    raise _issue("E055", "prediction_row_numbers", span, call=call, table=table)


def _close_axis_mask(delta, observed, node):
    scale = np.maximum(np.abs(observed), np.abs(node))
    return delta <= _TOLERANCE * scale


class _Plan:
    """Search-free interpolation mapping for one validated prediction axis."""

    __slots__ = ("axis", "left", "right", "fraction", "status", "hits", "nbytes",
                 "valid", "full_split")

    def __init__(self, axis, left, right, fraction, status, hits):
        self.axis = axis
        self.left = left
        self.right = right
        self.fraction = fraction
        self.status = status
        self.hits = hits
        self.valid = not status.any()
        # A common grid starts with an exact origin and interpolates the rest.
        # Contiguous ranges also cover all-hit and no-hit grids without copies.
        n = int(np.count_nonzero(hits))
        self.full_split = (n, slice(n), slice(n, None)) if hits[:n].all() else None
        self.axis.flags.writeable = False
        self.left.flags.writeable = False
        self.right.flags.writeable = False
        self.fraction.flags.writeable = False
        self.status.flags.writeable = False
        self.hits.flags.writeable = False
        self.nbytes = sum(
            array.nbytes for array in (axis, left, right, fraction, status, hits)
        )

    def split(self, active, count):
        if count == active.size and self.full_split is not None:
            return self.full_split
        hits = active & self.hits
        return int(np.count_nonzero(hits)), hits, active & ~self.hits


def _build_plan(axis, query, method):
    """Create exact node hits, interpolation brackets, or a concrete domain error."""
    size = query.shape[0]
    nodes = axis.shape[0]
    left = np.zeros(size, dtype=np.int64)
    right = np.zeros(size, dtype=np.int64)
    fraction = np.zeros(size, dtype=np.float64)
    status = np.zeros(size, dtype=np.uint8)
    hits = np.zeros(size, dtype=bool)

    finite = np.isfinite(query)
    if not finite.all():
        status[~finite] = _STATUS_NONFINITE
    active = np.flatnonzero(finite)
    if active.size == 0:
        return _Plan(axis.copy(), left, right, fraction, status, hits)

    observed = query[active]
    position = np.searchsorted(axis, observed, side="left")
    right_valid = position < nodes
    left_valid = position > 0
    right_safe = np.minimum(position, nodes - 1)
    left_safe = np.maximum(position - 1, 0)

    right_node = axis[right_safe]
    left_node = axis[left_safe]
    right_delta = np.abs(observed - right_node)
    left_delta = np.abs(observed - left_node)
    right_close = right_valid & _close_axis_mask(right_delta, observed, right_node)
    left_close = left_valid & _close_axis_mask(left_delta, observed, left_node)
    right_exact = right_valid & (right_delta == 0.0)
    left_exact = left_valid & (left_delta == 0.0)

    hit_right = right_exact | (right_close & ~left_close & ~left_exact)
    hit_left = left_exact & ~right_exact
    ambiguous = ~right_exact & ~left_exact & right_close & left_close
    exact = hit_right | hit_left

    exact_index = np.where(hit_right, position, position - 1)
    exact_positions = np.flatnonzero(exact)
    if exact_positions.size:
        target = active[exact_positions]
        node = exact_index[exact_positions]
        left[target] = node
        right[target] = node
        hits[target] = True

    ambiguous_positions = np.flatnonzero(ambiguous)
    if ambiguous_positions.size:
        status[active[ambiguous_positions]] = _STATUS_AMBIGUOUS

    unresolved = ~(exact | ambiguous)
    below = unresolved & (position == 0)
    above = unresolved & (position == nodes)
    inside = unresolved & ~below & ~above

    if below.any():
        status[active[below]] = _STATUS_BELOW
    if above.any():
        status[active[above]] = _STATUS_ABOVE
    if not inside.any():
        return _Plan(axis.copy(), left, right, fraction, status, hits)

    inner_positions = np.flatnonzero(inside)
    targets = active[inner_positions]
    lo = position[inner_positions] - 1
    hi = position[inner_positions]

    if method == "exact":
        status[targets] = _STATUS_EXACT_MISS
    elif method == "previous":
        left[targets] = lo
        right[targets] = lo
    elif method == "nearest":
        q = observed[inner_positions]
        dl = q - axis[lo]
        dr = axis[hi] - q
        chosen = np.where(dl <= dr, lo, hi)
        left[targets] = chosen
        right[targets] = chosen
    else:
        q = observed[inner_positions]
        lo_value = axis[lo]
        hi_value = axis[hi]
        left[targets] = lo
        right[targets] = hi
        fraction[targets] = (q - lo_value) / (hi_value - lo_value)

    return _Plan(axis.copy(), left, right, fraction, status, hits)


def _edge_derivative(h0, h1, m0, m1):
    d = ((2.0 * h0 + h1) * m0 - h0 * m1) / (h0 + h1)
    if np.sign(d) != np.sign(m0):
        return 0.0
    if np.sign(m0) != np.sign(m1) and abs(d) > 3.0 * abs(m0):
        return 3.0 * m0
    return d


def _pchip_derivatives(axis, values):
    """Shape-preserving derivatives matching SciPy's PchipInterpolator."""
    h = np.diff(axis)
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        slopes = np.diff(values) / h
    if slopes.shape[0] == 1:
        return np.array([slopes[0], slopes[0]], dtype=np.float64)

    result = np.zeros_like(values, dtype=np.float64)
    first, second = slopes[:-1], slopes[1:]
    mask = (np.sign(first) == np.sign(second)) & (first != 0.0) & (second != 0.0)
    w1 = 2.0 * h[1:] + h[:-1]
    w2 = h[1:] + 2.0 * h[:-1]
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        weighted = (w1 / first + w2 / second) / (w1 + w2)
        interior = np.zeros_like(first)
        interior[mask] = 1.0 / weighted[mask]
    result[1:-1] = interior
    result[0] = _edge_derivative(h[0], h[1], slopes[0], slopes[1])
    result[-1] = _edge_derivative(h[-1], h[-2], slopes[-1], slopes[-2])
    return result


def _pchip_sample(axis, values, left, right, fraction):
    """Evaluate cubic Hermite segments at mapped positions."""
    if fraction.size == 0:
        return np.empty(0, dtype=np.float64)
    derivatives = _pchip_derivatives(axis, values)
    x0 = axis[left]
    width = axis[right] - x0
    y0 = values[left]
    y1 = values[right]
    d0 = derivatives[left]
    d1 = derivatives[right]
    t = fraction
    t2 = t * t
    t3 = t2 * t
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        return ((2.0 * t3 - 3.0 * t2 + 1.0) * y0
                + width * (t3 - 2.0 * t2 + t) * d0
                + (-2.0 * t3 + 3.0 * t2) * y1
                + width * (t3 - t2) * d1)


def _json_float(value):
    number = float(value)
    return number if np.isfinite(number) else None


class Sampler:
    """Sample normalized ``PredictionSession.evaluate`` results at active rows."""

    def __init__(self, spec, tables):
        self.spec = spec
        calls = getattr(spec, "calls", None)
        if calls is None:
            raise Diagnostic("E055", Span(), "prediction_spec")
        self.calls = tuple(calls)
        self._tables = {}
        self._sample_calls = 0
        self._prepare_tables(tables)
        spec_tables = tuple(getattr(spec, "tables", ()))
        for item in spec_tables:
            table_id = _table_id(getattr(item, "id", None), _span(item))
            if table_id not in self._tables:
                raise _issue("E055", "prediction_table_missing", _span(item),
                             table=table_id)
        referenced = set()
        for call in self.calls:
            for raw_id in getattr(call, "table_ids", ()):
                table_id = _table_id(raw_id, _span(call))
                if table_id not in self._tables:
                    raise _issue("E055", "prediction_table_missing", _span(call),
                                 table=table_id)
                referenced.add(table_id)
        self._fixed = dict(
            calls=len(self.calls),
            tables=len(referenced),
            rows=sum(self._tables[table_id]["size"] for table_id in referenced),
        )
        self._plans = OrderedDict()
        self._plan_bytes = 0

    def _prepare_tables(self, tables):
        if isinstance(tables, (str, bytes, Mapping)):
            raise Diagnostic("E055", Span(), "prediction_tables")
        try:
            items = list(tables)
        except TypeError:
            raise Diagnostic("E055", Span(), "prediction_tables") from None
        for item in items:
            if not isinstance(item, Mapping):
                raise Diagnostic("E055", Span(), "prediction_table_shape")
            span = _span(item) if hasattr(item, "span") else Span()
            table_id = _table_id(item.get("id"), span)
            if table_id in self._tables:
                raise _issue("E055", "prediction_table_duplicate", span, table=table_id)
            columns = item.get("columns", {})
            if not isinstance(columns, Mapping):
                raise _issue("E055", "prediction_columns", span, table=table_id)
            column_arrays = {}
            for name, raw in columns.items():
                if not isinstance(name, str):
                    raise _issue("E055", "prediction_column_name", span, table=table_id)
                try:
                    array = np.asarray(raw)
                except Exception:
                    raise _issue("E055", "prediction_column_shape", span, table=table_id) from None
                if array.ndim != 1:
                    raise _issue("E055", "prediction_column_shape", span, table=table_id)
                column_arrays[name] = array

            row_raw = item.get("row_numbers")
            if row_raw is not None:
                try:
                    row_probe = np.asarray(row_raw)
                except Exception:
                    raise _issue("E055", "prediction_row_numbers", span,
                                 table=table_id) from None
                size = row_probe.shape[0] if row_probe.ndim == 1 else -1
            elif column_arrays:
                size = next(iter(column_arrays.values())).shape[0]
            else:
                active_raw = item.get("active") or {}
                if isinstance(active_raw, Mapping) and active_raw:
                    first_mask = np.asarray(next(iter(active_raw.values())))
                    size = first_mask.shape[0] if first_mask.ndim == 1 else -1
                else:
                    size = 0
            if size < 0:
                raise _issue("E055", "prediction_row_numbers", span, table=table_id)
            for name, array in column_arrays.items():
                if array.shape[0] != size:
                    raise _issue("E055", "prediction_column_shape", span,
                                 table=table_id, column=name, expected=size, actual=array.shape[0])
            row_numbers = _row_numbers(row_raw, size, span=span, table=table_id)

            active_raw = item.get("active")
            if active_raw is None:
                active_raw = {}
            if not isinstance(active_raw, Mapping):
                raise _issue("E055", "prediction_active", span, table=table_id)
            active = {}
            for response, raw in active_raw.items():
                if not isinstance(response, str):
                    raise _issue("E055", "prediction_active", span, table=table_id)
                try:
                    mask = np.asarray(raw)
                except Exception:
                    raise _issue("E055", "prediction_active", span,
                                 table=table_id, response=response) from None
                if mask.ndim != 1 or mask.shape[0] != size or mask.dtype.kind != "b":
                    raise _issue("E055", "prediction_active", span,
                                 table=table_id, response=response, expected=size)
                active[response] = mask.astype(bool, copy=False)

            self._tables[table_id] = {
                "id": table_id,
                "name": str(item.get("name", "")),
                "columns": dict(column_arrays),
                "row_numbers": row_numbers,
                "active": active,
                "size": size,
            }

    def _get_plan(self, call_index, table_id, method, axis, query, span):
        key = (call_index, table_id, method, axis.tobytes())
        cached = self._plans.get(key)
        if cached is not None:
            self._plans.move_to_end(key)
            return cached, True

        if not np.isfinite(axis).all():
            bad = int(np.flatnonzero(~np.isfinite(axis))[0])
            raise _issue("E056", "prediction_axis_nonfinite", span,
                         call=call_index, table=table_id, node=bad)
        if axis.shape[0] > 1:
            delta = np.diff(axis)
            if np.any(delta == 0.0):
                bad = int(np.flatnonzero(delta == 0.0)[0]) + 1
                raise _issue("E055", "prediction_axis_duplicate", span,
                             call=call_index, table=table_id, node=bad,
                             value=_json_float(axis[bad]))
            if np.any(delta < 0.0):
                bad = int(np.flatnonzero(delta < 0.0)[0]) + 1
                raise _issue("E055", "prediction_axis_order", span,
                             call=call_index, table=table_id, node=bad,
                             value=_json_float(axis[bad]))

        plan = _build_plan(axis, query, method)
        self._plans[key] = plan
        self._plan_bytes += plan.nbytes
        while (len(self._plans) > _MAX_PLAN_ENTRIES
               or (self._plan_bytes > _MAX_PLAN_BYTES and len(self._plans) > 1)):
            _, removed = self._plans.popitem(last=False)
            self._plan_bytes -= removed.nbytes
        return plan, False

    def _active_mask(self, table, response):
        mask = table["active"].get(response)
        if mask is None:
            mask = table["active"][response] = np.ones(table["size"], dtype=bool)
        return mask

    @staticmethod
    def _check_plan(plan, active, table, call_index, call, response):
        bad_mask = active & (plan.status != _STATUS_OK)
        if not bad_mask.any():
            return
        row_index = int(np.flatnonzero(bad_mask)[0])
        code = int(plan.status[row_index])
        token = _STATUS_DETAILS[code]
        span = _axis_span(call)
        row_number = int(table["row_numbers"][row_index])
        query = float(table["columns"][call.axis][row_index])
        axis = plan.axis
        fields = dict(
            call=call_index,
            table=table["id"],
            response=response,
            row=row_number,
            axis=call.axis,
            observed=query,
            low=float(axis[0]),
            high=float(axis[-1]),
            nodes=int(axis.shape[0]),
        )
        if code == _STATUS_EXACT_MISS:
            position = int(np.searchsorted(axis, query, side="left"))
            fields["left"] = float(axis[position - 1])
            fields["right"] = float(axis[position])
        raise _issue("E056", token, span, **fields)

    @staticmethod
    def _detail_response(active, methods, predicted, left, right, fraction,
                         left_axis, right_axis):
        size = active.shape[0]
        method_list = [None] * size
        predicted_list = [None] * size
        left_list = [None] * size
        right_list = [None] * size
        fraction_list = [None] * size
        left_axis_list = [None] * size
        right_axis_list = [None] * size
        for index in np.flatnonzero(active):
            i = int(index)
            method_list[i] = methods[i]
            predicted_list[i] = _json_float(predicted[i])
            if left is not None:
                left_list[i] = int(left[i])
                right_list[i] = int(right[i])
                fraction_list[i] = float(fraction[i])
                left_axis_list[i] = _json_float(left_axis[i])
                right_axis_list[i] = _json_float(right_axis[i])
        return dict(
            active=[bool(value) for value in active.tolist()],
            samples=int(np.count_nonzero(active)),
            empty=not bool(np.any(active)),
            methods=method_list,
            predicted=predicted_list,
            left_index=left_list,
            right_index=right_list,
            left_axis=left_axis_list,
            right_axis=right_axis_list,
            fraction=fraction_list,
        )

    def sample(self, results, *, detail=False):
        """Return aligned prediction arrays and JSON-safe sampling diagnostics."""
        counts = dict(self._fixed)
        counts.update(
            trajectories=0,
            nodes=0,
            responses=0,
            samples=0,
            empty_responses=0,
            direct=0,
            exact=0,
            linear=0,
            pchip=0,
            previous=0,
            nearest=0,
            grid_hits=0,
            grid_misses=0,
        )
        table_details = [] if detail else None
        values = {}

        try:
            if isinstance(results, (str, bytes, Mapping)):
                raise Diagnostic("E055", Span(), "prediction_results_shape")
            try:
                normalized_results = list(results)
            except TypeError:
                raise Diagnostic("E055", Span(), "prediction_results_shape") from None
            if len(normalized_results) != len(self.calls):
                raise _issue("E055", "prediction_results_length", Span(),
                             expected=len(self.calls), actual=len(normalized_results))

            for call_index, call in enumerate(self.calls):
                call_span = _span(call)
                table_ids_raw = tuple(getattr(call, "table_ids", ()))
                if not table_ids_raw:
                    raise _issue("E055", "prediction_call_tables", call_span, call=call_index)
                table_ids = tuple(
                    _table_id(item, call_span, call=call_index) for item in table_ids_raw
                )
                expected_ids = set(table_ids)
                if len(expected_ids) != len(table_ids):
                    raise _issue("E055", "prediction_call_tables", call_span, call=call_index)
                outputs_raw = tuple(getattr(call, "outputs", ()))
                if not outputs_raw:
                    raise _issue("E055", "prediction_call_outputs", call_span, call=call_index)
                if any(not isinstance(name, str) or not name for name in outputs_raw):
                    raise _issue("E055", "prediction_call_outputs", call_span, call=call_index)
                if len(set(outputs_raw)) != len(outputs_raw):
                    raise _issue("E055", "prediction_call_outputs", call_span, call=call_index)
                for table_id in table_ids:
                    if table_id not in self._tables:
                        raise _issue("E055", "prediction_table_missing", call_span,
                                     call=call_index, table=table_id)
                    for response in outputs_raw:
                        if (table_id, response) in values:
                            raise _issue("E055", "prediction_duplicate_target", call_span,
                                         call=call_index, table=table_id, response=response)

                result_entry = normalized_results[call_index]
                if not isinstance(result_entry, Mapping):
                    raise _issue("E055", "prediction_result_call", call_span, call=call_index)
                result_tables = {}
                for raw_id, result in result_entry.items():
                    table_id = _table_id(raw_id, call_span, call=call_index, field="key")
                    if table_id in result_tables:
                        raise _issue("E055", "prediction_result_table", call_span,
                                     call=call_index, table=table_id)
                    result_tables[table_id] = result
                if expected_ids != result_tables.keys():
                    missing = expected_ids - result_tables.keys()
                    if missing:
                        raise _issue("E055", "prediction_result_table_missing", call_span,
                                     call=call_index, table=min(missing))
                    raise _issue("E055", "prediction_result_table_unexpected", call_span,
                                 call=call_index, table=min(result_tables.keys() - expected_ids))

                axis_name = getattr(call, "axis", "") or ""
                method = getattr(call, "method", "") or ""
                if axis_name:
                    method = method or "linear"
                    if method not in METHODS:
                        raise _issue("E055", "prediction_align_method", call_span,
                                     call=call_index, method=method)

                for table_id in table_ids:
                    table = self._tables[table_id]
                    size = table["size"]
                    responses = []
                    empty_count = 0
                    for response in outputs_raw:
                        active = self._active_mask(table, response)
                        count = int(np.count_nonzero(active))
                        target = np.empty(size, dtype=np.float64)
                        if count < size:
                            target.fill(np.nan)
                        values[table_id, response] = target
                        responses.append((response, active, count, target))
                        if not count:
                            empty_count += 1
                    counts["responses"] += len(responses)
                    counts["empty_responses"] += empty_count
                    if empty_count == len(responses):
                        continue

                    result = result_tables[table_id]
                    if not isinstance(result, Mapping):
                        raise _issue("E055", "prediction_result_table", call_span,
                                     call=call_index, table=table_id)
                    raw_values = result.get("values")
                    if not isinstance(raw_values, Mapping):
                        raise _issue("E055", "prediction_values", call_span,
                                     call=call_index, table=table_id)
                    output_arrays = {}
                    for name, raw in raw_values.items():
                        if not isinstance(name, str) or not name:
                            raise _issue("E055", "prediction_output_name", call_span,
                                         call=call_index, table=table_id)
                        output_arrays[name] = _real_vector(
                            raw,
                            span=call_span,
                            token_type="prediction_output_type",
                            token_shape="prediction_output_shape",
                            token_complex="prediction_output_complex",
                            context=dict(call=call_index, table=table_id, response=name),
                        )

                    sampled_axis = None
                    plan = None
                    observed_axis = None
                    if axis_name:
                        axis_raw = result.get("axis")
                        if axis_raw is None:
                            raise _issue("E055", "prediction_axis_missing", call_span,
                                         call=call_index, table=table_id)
                        axis = _real_vector(
                            axis_raw,
                            span=call_span,
                            token_type="prediction_axis_type",
                            token_shape="prediction_axis_shape",
                            token_complex="prediction_axis_complex",
                            context=dict(call=call_index, table=table_id),
                        )
                        if axis.shape[0] == 0:
                            raise _issue("E055", "prediction_axis_empty", call_span,
                                         call=call_index, table=table_id)
                        nodes = int(axis.shape[0])
                        for name, array in output_arrays.items():
                            if array.shape[0] != nodes:
                                raise _issue(
                                    "E055", "prediction_output_length", call_span,
                                    call=call_index, table=table_id, response=name,
                                    expected=nodes, actual=int(array.shape[0]),
                                )
                        if axis_name not in table["columns"]:
                            raise _issue(
                                "E055", "prediction_axis_column", _axis_span(call),
                                call=call_index, table=table_id, axis=axis_name,
                            )
                        observed_axis = _real_vector(
                            table["columns"][axis_name],
                            span=_axis_span(call),
                            token_type="prediction_axis_column_type",
                            token_shape="prediction_axis_column_shape",
                            token_complex="prediction_axis_column_complex",
                            context=dict(call=call_index, table=table_id, axis=axis_name),
                            shape=size,
                            complex_type="E055",
                        )
                        plan, cached = self._get_plan(
                            call_index, table_id, method, axis, observed_axis, call_span
                        )
                        if cached:
                            counts["grid_hits"] += 1
                        else:
                            counts["grid_misses"] += 1
                        sampled_axis = plan.axis
                        nodes = int(sampled_axis.shape[0])
                    else:
                        nodes = int(size)
                        for name, array in output_arrays.items():
                            if array.shape[0] != size:
                                raise _issue(
                                    "E055", "prediction_output_length", call_span,
                                    call=call_index, table=table_id, response=name,
                                    expected=size, actual=int(array.shape[0]),
                                )

                    for name, array in output_arrays.items():
                        if not np.isfinite(array).all():
                            bad = int(np.flatnonzero(~np.isfinite(array))[0])
                            raise _issue(
                                "E056", "prediction_output_nonfinite", call_span,
                                call=call_index, table=table_id, response=name,
                                index=bad,
                            )

                    for response, _, count, _ in responses:
                        if count and response not in output_arrays:
                            raise _issue(
                                "E055", "prediction_output_missing", call_span,
                                call=call_index, table=table_id, response=response,
                            )

                    counts["trajectories"] += 1
                    counts["nodes"] += nodes
                    response_details = {}
                    for response, active, count, target in responses:
                        counts["samples"] += count
                        if not axis_name:
                            if count:
                                target[:] = output_arrays[response]
                                if count < size:
                                    target[~active] = np.nan
                                counts["direct"] += count
                            if detail:
                                methods = ["direct" if flag else None for flag in active.tolist()]
                                response_details[response] = self._detail_response(
                                    active, methods, target, None, None, None, None, None
                                )
                            continue

                        if not count:
                            if detail:
                                response_details[response] = self._detail_response(
                                    active, [None] * size, target,
                                    plan.left, plan.right, plan.fraction,
                                    None, None,
                                )
                            continue

                        if not plan.valid:
                            self._check_plan(plan, active, table, call_index, call, response)
                        array = output_arrays[response]
                        # All non-exact rows share the call's alignment method.
                        exact, hits, rows = plan.split(active, count)
                        counts["exact"] += exact
                        if exact:
                            target[hits] = array[plan.left[hits]]
                        if count > exact:
                            counts[method] += count - exact
                            lo, hi, t = plan.left[rows], plan.right[rows], plan.fraction[rows]
                            if method == "pchip":
                                sampled = _pchip_sample(sampled_axis, array, lo, hi, t)
                            else:
                                sampled = array[lo] * (1.0 - t) + array[hi] * t
                            if not np.isfinite(sampled).all():
                                bad_local = int(np.flatnonzero(~np.isfinite(sampled))[0])
                                bad_row = int(np.flatnonzero(active & ~plan.hits)[bad_local])
                                raise _issue(
                                    "E056", "prediction_interpolation_nonfinite", call_span,
                                    call=call_index, table=table_id, response=response,
                                    row=int(table["row_numbers"][bad_row]),
                                )
                            target[rows] = sampled
                        if detail:
                            methods = [None] * size
                            for index in np.flatnonzero(active):
                                methods[index] = "exact" if plan.hits[index] else method
                            left_axis_values = (
                                sampled_axis[plan.left] if sampled_axis is not None else None
                            )
                            right_axis_values = (
                                sampled_axis[plan.right] if sampled_axis is not None else None
                            )
                            response_details[response] = self._detail_response(
                                active, methods, target,
                                plan.left, plan.right, plan.fraction,
                                left_axis_values, right_axis_values,
                            )

                    if detail:
                        table_details.append(dict(
                            call=call_index,
                            table_id=table_id,
                            name=table["name"],
                            rows=size,
                            row_numbers=[int(value) for value in table["row_numbers"].tolist()],
                            axis=axis_name or None,
                            method=("direct" if not axis_name else method),
                            nodes=nodes,
                            observed_axis=(
                                None if observed_axis is None
                                else [_json_float(value) for value in observed_axis.tolist()]
                            ),
                            trajectory=dict(
                                axis=(
                                    None if sampled_axis is None
                                    else [float(value) for value in sampled_axis.tolist()]
                                ),
                                values={
                                    name: [float(value) for value in array.tolist()]
                                    for name, array in output_arrays.items()
                                },
                            ),
                            responses=response_details,
                        ))

            diagnostics = counts if not detail else dict(counts, table_details=table_details)
            self._sample_calls += 1
            if detail or self._sample_calls <= 3 or self._sample_calls % 1024 == 0:
                log.debug(
                    "prediction sampling complete calls=%d trajectories=%d samples=%d "
                    "grid_hits=%d grid_misses=%d",
                    counts["calls"], counts["trajectories"], counts["samples"],
                    counts["grid_hits"], counts["grid_misses"],
                )
            return values, diagnostics
        except Diagnostic as exc:
            if exc.code == "E056":
                log.debug("prediction numerical failure detail=%s", exc.detail)
            else:
                log.warning("prediction structural failure detail=%s", exc.detail)
            raise
