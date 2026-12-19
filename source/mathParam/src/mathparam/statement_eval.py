"""Evaluate one mathParam calculation statement over read-only row data.

Public interface: evaluate(text, row, variables, *, dry=False) -> (name, value).
"""
from collections.abc import Mapping, Sequence
from numbers import Number
from types import SimpleNamespace
from unicodedata import normalize
import math
import re

import numpy as np

from .evaluation import _compile, _value
from .language._expression import Names, Reader
from .language._lex import statements
from .language._science import _Expansion
from .logging_api import get_logger
from .model import Diagnostic, Expr, Span

__all__ = ["evaluate"]

log = get_logger(__name__)
_MISSING = object()
_CURVE_QUERIES = frozenset(("observed", "predicted", "aligned", "residual"))
_QUERY_ARITY = {
    "observed": 2,
    "predicted": 2,
    "aligned": 2,
    "residual": 2,
    "state": 2,
    "history": 1,
    "best": 1,
}
_CURVE_FIELDS = {
    "observed": ("observed",),
    "predicted": ("predicted", "predictions"),
    "aligned": ("aligned",),
    "residual": ("residual", "residuals"),
}


def _name(value):
    return normalize("NFC", value)


def _is_sequence(value):
    return isinstance(value, (Sequence, np.ndarray)) and not isinstance(value, (str, bytes))


class _QueryReader(Reader):
    """Read registered result queries whose name arguments are literal labels."""

    def _function(self, token, depth, start):
        op = token.keyword
        if op not in _QUERY_ARITY:
            return super()._function(token, depth, start)
        args = []
        if self.token.kind == ")":
            raise Diagnostic("E022", token.span, op)
        while True:
            item = self.token
            if item.kind not in ("id", "quoted", "string"):
                raise Diagnostic("E022", item.span, op)
            self.take()
            self._count(start, item.span)
            args.append(Expr("label", _name(item.text), span=item.span))
            if self.eat(","):
                if self.token.kind == ")":
                    raise Diagnostic("E022", token.span, op)
                continue
            break
        if not self.eat(")"):
            raise Diagnostic("E011", self.token.span, self.token.text)
        if len(args) != _QUERY_ARITY[op]:
            raise Diagnostic("E022", token.span, op)
        return Expr(op, args=tuple(args), span=token.span), 2


def _parse_statement(tokens, protected):
    if not tokens or tokens[-1].kind != "end":
        raise ValueError("incomplete statement")
    reader = _QueryReader(tokens, Names("P7"))
    head = reader.token
    word = head.keyword
    if head.kind == "id" and word == "show":
        reader.take()
        expression = reader.expression()
        reader.finish()
        return None, expression
    if head.kind == "id" and word in ("let", "readout"):
        reader.take()
        label = reader.need("id")
        name = reader.names.record(label)
        if not (reader.eat("=") or reader.word("as")):
            raise Diagnostic("E011", reader.token.span, reader.token.text)
        if name in protected:
            raise ValueError(f"cannot overwrite parameter constant: {name}")
        expression = reader.expression()
        reader.finish()
        return name, expression
    if head.kind == "id" and head.text == "读出":
        reader.take()
        label = reader.need("id")
        name = reader.names.record(label)
        if not (reader.eat("=") or reader.word("as")):
            raise Diagnostic("E011", reader.token.span, reader.token.text)
        if name in protected:
            raise ValueError(f"cannot overwrite parameter constant: {name}")
        expression = reader.expression()
        reader.finish()
        return name, expression
    expression = reader.expression()
    reader.finish()
    return None, expression


def _real_number(value, *, label="value"):
    if isinstance(value, (bool, np.bool_)) or value is None or isinstance(value, (str, bytes)):
        raise ValueError(f"{label} must be a finite real number")
    if isinstance(value, (Mapping, list, tuple, np.ndarray)):
        raise ValueError(f"{label} must be a finite real number")
    if np.iscomplexobj(value):
        raise ValueError(f"{label} must be a finite real number")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{label} must be a finite real number") from None
    if not math.isfinite(result):
        raise ValueError(f"{label} must be a finite real number")
    return result


def _scalar_value(value, *, label="value"):
    if isinstance(value, Mapping) and set(value) == {"real", "imaginary"}:
        real = _real_number(value["real"], label=label)
        imaginary = _real_number(value["imaginary"], label=label)
        return real if imaginary == 0 else complex(real, imaginary)
    if isinstance(value, (bool, np.bool_)) or value is None or isinstance(value, (str, bytes)):
        raise ValueError(f"{label} must be numeric")
    if np.iscomplexobj(value):
        result = complex(value)
        if not all(math.isfinite(part) for part in (result.real, result.imag)):
            raise ValueError(f"{label} must be finite")
        return result if result.imag else result.real
    if isinstance(value, Number) or isinstance(value, np.number):
        try:
            result = float(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"{label} must be numeric") from None
        if not math.isfinite(result):
            raise ValueError(f"{label} must be finite")
        return result
    raise ValueError(f"{label} must be numeric")


def _sequence_items(value, *, label):
    if isinstance(value, np.ndarray):
        if value.ndim not in (1, 2):
            raise ValueError(f"{label} must be a one- or two-dimensional array")
        return value.tolist()
    if isinstance(value, (list, tuple)):
        return list(value)
    raise ValueError(f"{label} must be a numeric sequence")


def _array_value(value, *, label="value"):
    items = _sequence_items(value, label=label)
    if not items:
        raise ValueError(f"{label} cannot be empty")
    first = items[0]
    if isinstance(first, (list, tuple, np.ndarray)):
        width = None
        rows = []
        for row in items:
            cells = _sequence_items(row, label=label)
            if not cells:
                raise ValueError(f"{label} contains an empty row")
            if width is None:
                width = len(cells)
            elif len(cells) != width:
                raise ValueError(f"{label} must be rectangular")
            rows.append([_scalar_value(cell, label=label) for cell in cells])
        return rows, (len(rows), width)
    values = [_scalar_value(item, label=label) for item in items]
    return values, (len(values),)


def _array_shape(value, *, label="value"):
    if isinstance(value, np.ndarray):
        if value.ndim not in (1, 2) or value.size == 0:
            raise ValueError(f"{label} must be a nonempty one- or two-dimensional array")
        return value.shape
    if isinstance(value, (list, tuple)):
        if not value:
            raise ValueError(f"{label} cannot be empty")
        first = value[0]
        if isinstance(first, np.ndarray):
            if first.ndim != 1 or not first.size:
                raise ValueError(f"{label} must be rectangular")
            return len(value), first.size
        if isinstance(first, (list, tuple)):
            if not first:
                raise ValueError(f"{label} contains an empty row")
            return len(value), len(first)
        return (len(value),)
    raise ValueError(f"{label} must be a numeric sequence")


def _array_layout(value, *, label="value"):
    """Return rectangular container contents without validating individual cells."""
    if isinstance(value, np.ndarray):
        if value.ndim not in (1, 2) or value.size == 0:
            raise ValueError(f"{label} must be a nonempty one- or two-dimensional array")
        return value.tolist(), tuple(value.shape)
    items = _sequence_items(value, label=label)
    if not items:
        raise ValueError(f"{label} cannot be empty")
    first = items[0]
    if isinstance(first, (list, tuple, np.ndarray)):
        width = None
        rows = []
        for row in items:
            cells = _sequence_items(row, label=label)
            if not cells:
                raise ValueError(f"{label} contains an empty row")
            if width is None:
                width = len(cells)
            elif len(cells) != width:
                raise ValueError(f"{label} must be rectangular")
            rows.append(cells)
        return rows, (len(rows), width)
    return items, (len(items),)


def _bind_source(target, source, *, label):
    if source is None:
        return
    if not isinstance(source, Mapping):
        raise ValueError(f"{label} must be a mapping")
    for raw_name, value in source.items():
        if not isinstance(raw_name, str) or not raw_name:
            raise ValueError(f"{label} names must be nonempty strings")
        target[_name(raw_name)] = value


def _parameter_source(row):
    names = row.get("parameter_names")
    point = row.get("point")
    if point is not None and not isinstance(point, Mapping):
        raise ValueError("row point must be a mapping")
    if names is None:
        return {}
    if not _is_sequence(names):
        raise ValueError("parameter_names must be a sequence")
    values = point.get("parameters") if isinstance(point, Mapping) else None
    if values is None:
        return {}
    if not _is_sequence(values):
        raise ValueError("point parameters must be a sequence")
    if len(names) != len(values):
        raise ValueError("parameter_names and point parameters differ in length")
    result = {}
    for raw_name, value in zip(names, values, strict=True):
        if not isinstance(raw_name, str) or not raw_name:
            raise ValueError("parameter names must be nonempty strings")
        key = _name(raw_name)
        if key in result:
            raise ValueError(f"duplicate parameter name: {key}")
        result[key] = value
    return result


def _measured_axes(values):
    """Reconstruct rectangular expanded parameter/given indices without filling missing cells."""
    by_name = {}
    for key in values:
        match = re.fullmatch(r"([^\[\]]+)\[(-?\d+(?:,-?\d+)*)\]", key)
        if match:
            by_name.setdefault(match[1],set()).add(tuple(map(int,match[2].split(","))))
    for base, indices in by_name.items():
        if len({len(item) for item in indices}) != 1:
            continue
        axes = tuple(range(min(row), max(row)+1) for row in zip(*indices))
        if math.prod(len(axis) for axis in axes) == len(indices):
            yield base, axes


class _Scope:
    def __init__(self, row, variables, *, dry=False):
        if row is None:
            row = {}
        if not isinstance(row, Mapping):
            raise ValueError("row must be a mapping")
        self.row = row
        temporary = {}
        point = row.get("point")
        if isinstance(point,Mapping):
            _bind_source(temporary,point.get("readouts"),label="readouts")
        _bind_source(temporary, variables, label="variables")
        constants = {}
        _bind_source(constants, row.get("memory_constants"), label="memory_constants")
        parameters = _parameter_source(row)
        constants.update(parameters)
        measured_axes = dict(_measured_axes(constants))
        for name in measured_axes:
            temporary.pop(name,None)
        self.protected = frozenset(constants) | measured_axes.keys()

        values = dict(temporary)
        values.update(constants)
        self.scalars = {}
        self.indexed = {}
        self.arrays = measured_axes
        self.invalid = {}
        self.declarations = {name:Span() for name in measured_axes}
        self.definitions = {}
        for key, raw in values.items():
            self.declarations[key] = Span()
            deferred = key not in constants
            if isinstance(raw, np.ndarray) and raw.ndim == 0:
                raw = raw.item()
            if isinstance(raw, (list, tuple, np.ndarray)):
                try:
                    cells, shape = _array_layout(raw, label=key)
                except ValueError as issue:
                    if not deferred:
                        raise
                    self.invalid[key] = str(issue)
                    continue
                axes = tuple(range(1, size+1) for size in shape)
                detail = (row.get("session_details") or {}).get(key, {})
                if detail.get("axes") and len(detail["axes"])==len(shape):
                    supplied = tuple(range(a,b+1) for a,b in detail["axes"])
                    if all(len(axis)==size for axis,size in zip(supplied,shape)):
                        axes = supplied
                self.arrays[key] = axes
                if len(shape) == 1:
                    for i, cell in zip(axes[0],cells,strict=True):
                        name = f"{key}[{i}]"
                        try:
                            self.indexed[name] = _scalar_value(cell, label=key)
                        except ValueError as issue:
                            if not deferred:
                                raise
                            self.invalid[name] = str(issue)
                else:
                    for i, row_values in zip(axes[0],cells,strict=True):
                        for j, cell in zip(axes[1],row_values,strict=True):
                            name = f"{key}[{i},{j}]"
                            try:
                                self.indexed[name] = _scalar_value(cell, label=key)
                            except ValueError as issue:
                                if not deferred:
                                    raise
                                self.invalid[name] = str(issue)
            else:
                try:
                    scalar = _scalar_value(raw, label=key)
                except ValueError as issue:
                    if not deferred:
                        raise
                    self.invalid[key] = str(issue)
                    continue
                self.scalars[key] = scalar
                if isinstance(scalar, (int, float)) and not isinstance(scalar, bool):
                    self.definitions[key] = Expr("number", float(scalar), span=Span())
        self.evaluation = {**self.indexed, **self.scalars}

    def expand(self, expression):
        # A post-fit derivative has a *frozen* scalar environment. Substitute
        # those values as literals before invoking the same symbolic compiler.
        # The differentiation variable remains local, subject to ordinary scope checks.
        def freeze(node, local=None):
            if local and node.op == "name" and node.value != local and node.value in self.definitions:
                return self.definitions[node.value]
            if not node.args:
                return node
            scope = node.value if node.op == "derivative" else local
            args = tuple(freeze(child,scope) for child in node.args)
            return node if args == node.args else Expr(node.op,node.value,args,node.span)
        expression = freeze(expression)
        block = SimpleNamespace(
            task="calculate",
            declarations=self.declarations,
            arrays=self.arrays,
            param_data={},
            definitions=self.definitions,
            sweeps=(),
        )
        return _Expansion(block).visit(expression)


def _lookup(mapping, label):
    if label in mapping:
        return mapping[label]
    wanted = _name(label)
    found = []
    for key, value in mapping.items():
        if isinstance(key, str) and _name(key) == wanted:
            found.append(value)
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        raise ValueError(f"ambiguous label: {label}")
    return _MISSING


def _plot_table(row, table):
    tables = row.get("plot_tables")
    if isinstance(tables, Mapping):
        found = _lookup(tables, table)
        if isinstance(found, Mapping):
            return found
        raise ValueError(f"table not found: {table}")
    if not _is_sequence(tables) or not tables:
        raise ValueError(f"table not found: {table}")
    wanted = _name(table)
    for entry in tables:
        if not isinstance(entry, Mapping):
            continue
        candidates = [entry.get("name"), entry.get("source")]
        if type(entry.get("index")) is int:
            candidates.append(str(entry["index"]))
        if any(isinstance(item, str) and _name(item) == wanted for item in candidates):
            return entry
    raise ValueError(f"table not found: {table}")


def _plot_response(entry, column, *, required=True):
    responses = entry.get("responses")
    if isinstance(responses, Mapping):
        found = _lookup(responses, column)
        if isinstance(found, Mapping):
            return found
    elif _is_sequence(responses):
        for response in responses:
            if isinstance(response, Mapping):
                response_column = response.get("column")
                if isinstance(response_column, str) and _name(response_column) == _name(column):
                    return response
    direct = {}
    for key in ("observed", "predicted", "predictions", "aligned", "residual", "residuals"):
        mapping = entry.get(key)
        if isinstance(mapping, Mapping) and _lookup(mapping, column) is not _MISSING:
            direct[key] = mapping
    if direct:
        return direct
    if required:
        raise ValueError(f"column not found: {column}")
    return None


def _response_series(response, keys, column):
    if not isinstance(response, Mapping):
        return _MISSING
    if isinstance(keys, str):
        keys = (keys,)
    for key in keys:
        raw = response.get(key)
        if raw is None:
            continue
        if isinstance(raw, Mapping):
            value = _lookup(raw, column)
            if value is not _MISSING:
                return value
        else:
            return raw
    return _MISSING


def _series_items(raw, *, label, allow_missing=False, active=None):
    items = _sequence_items(raw, label=label)
    if active is not None:
        mask = _sequence_items(active, label=label)
        if len(mask) != len(items):
            raise ValueError(f"{label} and active mask differ in length")
        items = [item for item, keep in zip(items, mask, strict=True) if keep]
    result = []
    for item in items:
        if item is None:
            if allow_missing:
                continue
            raise ValueError(f"{label} contains a missing value")
        if isinstance(item, (float, np.floating)) and not math.isfinite(float(item)):
            if allow_missing:
                continue
            raise ValueError(f"{label} contains a nonfinite value")
        result.append(_real_number(item, label=label))
    if not result:
        raise ValueError(f"{label} has no numeric values")
    return result


def _ensure_series(raw, *, label):
    if isinstance(raw, np.ndarray):
        if raw.ndim not in (1, 2) or raw.size == 0:
            raise ValueError(f"{label} must be a nonempty numeric sequence")
        return raw.shape[0]
    if isinstance(raw, (list, tuple)):
        if not raw:
            raise ValueError(f"{label} must be a nonempty numeric sequence")
        return len(raw)
    raise ValueError(f"{label} must be a nonempty numeric sequence")


def _paired_residual(observed_raw, predicted_raw, active, *, label):
    observed = _sequence_items(observed_raw, label=label)
    predicted = _sequence_items(predicted_raw, label=label)
    if len(observed) != len(predicted):
        raise ValueError(f"{label} observed and predicted lengths differ")
    if active is not None:
        mask = _sequence_items(active, label=label)
        if len(mask) != len(observed):
            raise ValueError(f"{label} and active mask differ in length")
        pairs = [(o, p) for o, p, keep in zip(observed, predicted, mask, strict=True) if keep]
    else:
        pairs = list(zip(observed, predicted, strict=True))
    result = []
    for observed_item, predicted_item in pairs:
        if observed_item is None or predicted_item is None:
            continue
        if (isinstance(observed_item, (float, np.floating)) and
                not math.isfinite(float(observed_item))):
            continue
        if (isinstance(predicted_item, (float, np.floating)) and
                not math.isfinite(float(predicted_item))):
            continue
        result.append(
            _real_number(predicted_item, label=label) - _real_number(observed_item, label=label)
        )
    if not result:
        raise ValueError(f"{label} has no numeric residuals")
    return result


def _plot_series(row, table, column, field, *, dry=False):
    entry = _plot_table(row, table)
    response = _plot_response(entry, column)
    raw_observed = _response_series(response, "observed", column)
    if raw_observed is _MISSING:
        columns = entry.get("columns")
        rows = entry.get("rows")
        if _is_sequence(columns):
            index = next((i for i, item in enumerate(columns)
                          if isinstance(item, str) and _name(item) == _name(column)), None)
            if index is not None and _is_sequence(rows):
                raw_observed = [row_values[index] for row_values in rows
                                if _is_sequence(row_values)
                                and len(row_values) > index]

    if field == "observed":
        raw = raw_observed
    else:
        if field == "predicted":
            raw = _response_series(response, ("predictions", "predicted"), column)
        elif field == "aligned":
            raw = _response_series(response, "aligned", column)
            if raw is _MISSING:
                raw = _response_series(response, ("predictions", "predicted"), column)
        else:
            raw = _response_series(response, ("residuals", "residual"), column)
            if raw is _MISSING:
                predicted_raw = _response_series(response, ("predictions", "predicted"), column)
                if raw_observed is _MISSING or predicted_raw is _MISSING:
                    raise ValueError(f"residual unavailable: {table}.{column}")
                active = response.get("active") if isinstance(response, Mapping) else None
                if dry:
                    observed_length = _ensure_series(raw_observed, label=column)
                    predicted_length = _ensure_series(predicted_raw, label=column)
                    if observed_length != predicted_length:
                        raise ValueError(f"residual unavailable: {table}.{column}")
                    return None
                return _paired_residual(raw_observed, predicted_raw, active, label=column)
    if raw is _MISSING:
        raise ValueError(f"{field} unavailable: {table}.{column}")
    if dry:
        _ensure_series(raw, label=column)
        return None
    active = (response.get("active")
              if field != "observed" and isinstance(response, Mapping) else None)
    return _series_items(raw, label=column, allow_missing=True, active=active)


def _curve_series(row, table, column, field, *, dry=False):
    curve_data = row.get("curve_data")
    if curve_data is not None:
        if not isinstance(curve_data, Mapping):
            raise ValueError("curve_data must be a mapping")
        if curve_data:
            table_data = _lookup(curve_data, table)
            if table_data is _MISSING or not isinstance(table_data, Mapping):
                raise ValueError(f"table not found: {table}")
            series_map = _MISSING
            for key in _CURVE_FIELDS[field]:
                series_map = _lookup(table_data, key)
                if series_map is not _MISSING:
                    break
            if series_map is _MISSING or not isinstance(series_map, Mapping):
                raise ValueError(f"{field} unavailable: {table}")
            raw = _lookup(series_map, column)
            if raw is _MISSING:
                raise ValueError(f"column not found: {column}")
            if dry:
                _ensure_series(raw, label=column)
                return None
            return _series_items(raw, label=column)
    return _plot_series(row, table, column, field, dry=dry)


def _curve_state(row, table, state, *, dry=False):
    curve_data = row.get("curve_data")
    if curve_data is not None:
        if not isinstance(curve_data, Mapping):
            raise ValueError("curve_data must be a mapping")
        if curve_data:
            table_data = _lookup(curve_data, table)
            if table_data is _MISSING or not isinstance(table_data, Mapping):
                raise ValueError(f"table not found: {table}")
            states = _lookup(table_data, "state")
            if states is _MISSING or not isinstance(states, Mapping):
                raise ValueError(f"state unavailable: {table}")
            raw = _lookup(states, state)
            if raw is _MISSING:
                raise ValueError(f"state not found: {state}")
            return None if dry else _real_number(raw, label="state")

    try:
        entry = _plot_table(row, table)
    except ValueError:
        entry = None
    if entry is not None:
        for key in ("state", "states"):
            states = entry.get(key)
            if isinstance(states, Mapping):
                raw = _lookup(states, state)
                if raw is not _MISSING:
                    return None if dry else _real_number(raw, label="state")
    point = row.get("point")
    trajectory = point.get("trajectory") if isinstance(point, Mapping) else None
    if isinstance(trajectory, Mapping):
        names = trajectory.get("names")
        values = trajectory.get("values")
        if _is_sequence(names):
            index = next((i for i, item in enumerate(names)
                          if isinstance(item, str) and _name(item) == _name(state)), None)
            if index is not None and _is_sequence(values) and len(values):
                last = values[-1]
                if _is_sequence(last) and len(last) > index:
                    return None if dry else _real_number(last[index], label="state")
        raw = _lookup(trajectory, state)
        if raw is not _MISSING:
            if _is_sequence(raw):
                if not raw:
                    raise ValueError(f"state unavailable: {state}")
                raw = raw[-1]
            return None if dry else _real_number(raw, label="state")
    raise ValueError(f"state unavailable: {table}.{state}")


def _history_values(row, field, *, dry=False):
    raw = row.get("optimization_history")
    if not _is_sequence(raw) or not raw:
        raise ValueError("optimization history unavailable")
    wanted = field
    result = []
    entries = raw if not dry else raw[:1]
    for entry in entries:
        if not isinstance(entry, Mapping):
            raise ValueError("optimization history entries must be mappings")
        value = _lookup(entry, wanted)
        if value is _MISSING:
            raise ValueError(f"history field not found: {field}")
        if not dry:
            result.append(_real_number(value, label=field))
    return None if dry else result


def _numeric_field(mapping, field):
    if not isinstance(mapping, Mapping):
        return _MISSING
    raw = _lookup(mapping, field)
    if raw is _MISSING or raw is None:
        return _MISSING
    if isinstance(raw, (bool, np.bool_, str, bytes, Mapping, list, tuple, np.ndarray)):
        return _MISSING
    try:
        return _real_number(raw, label=field)
    except ValueError:
        return _MISSING


def _best_value(row, criterion, *, dry=False):
    field = _name(criterion)
    if field in row.get("parameter_names", ()):
        point = row.get("point") or row.get("best_feasible")
        if point:
            value = point["parameters"][list(row["parameter_names"]).index(field)]
            return None if dry else value
    for key in ("fit_summary", "best", "metrics", "point", "best_feasible", "best_candidate"):
        value = _numeric_field(row.get(key), field)
        if value is not _MISSING:
            return None if dry else value

    history = row.get("optimization_history")
    if _is_sequence(history) and history:
        first = history[0]
        if not isinstance(first, Mapping):
            raise ValueError("optimization history entries must be mappings")
        if _lookup(first, field) is not _MISSING:
            if dry:
                return None
            if field.casefold() in {"fe", "generation"}:
                objective = None
                chosen = None
                maximize = str(row.get("task", "")).casefold() == "maximize"
                for entry in history:
                    if not isinstance(entry, Mapping):
                        raise ValueError("optimization history entries must be mappings")
                    raw = _lookup(entry, "objective")
                    if raw is _MISSING:
                        raise ValueError("history field not found: objective")
                    score = _real_number(raw, label="objective")
                    if objective is None or (score > objective if maximize else score < objective):
                        objective = score
                        chosen = entry
                value = _lookup(chosen, field)
                if value is _MISSING:
                    raise ValueError(f"history field not found: {field}")
                return _real_number(value, label=field)
            values = _history_values(row, field)
            maximize = field.casefold() in {"objective", "score", "loss"} and (
                str(row.get("task", "")).casefold() == "maximize")
            return max(values) if maximize else min(values)
        if field.casefold() == "objective":
            values = _history_values(row, "objective")
            maximize = str(row.get("task", "")).casefold() == "maximize"
            return max(values) if maximize else min(values)

    value = _numeric_field(row, field)
    if value is not _MISSING:
        return None if dry else value
    raise ValueError(f"best criterion unavailable: {criterion}")


class _Queries:
    def __init__(self, row):
        self.row = row
        self.arrays = {}
        self.values = {}

    def _array(self, key, values):
        if key not in self.arrays:
            name = f"@query{len(self.arrays)}"
            self.arrays[key] = name
            self.values[name] = np.asarray(values, dtype=np.float64)
        return self.arrays[key]

    def validate(self, op, args):
        labels = [arg.value for arg in args]
        if op in _CURVE_QUERIES:
            _curve_series(self.row, labels[0], labels[1], op, dry=True)
        elif op == "state":
            _curve_state(self.row, labels[0], labels[1], dry=True)
        elif op == "history":
            _history_values(self.row, labels[0], dry=True)
        elif op == "best":
            _best_value(self.row, labels[0], dry=True)
        else:
            raise ValueError(f"unsupported query: {op}")

    def resolve(self, op, args, span):
        labels = [arg.value for arg in args]
        if op in _CURVE_QUERIES:
            values = _curve_series(self.row, labels[0], labels[1], op)
            internal = self._array((op, labels[0], labels[1]), values)
            return Expr("name", internal, span=span)
        if op == "state":
            value = _curve_state(self.row, labels[0], labels[1])
            return Expr("number", value, span=span)
        if op == "history":
            values = _history_values(self.row, labels[0])
            internal = self._array((op, labels[0]), values)
            return Expr("name", internal, span=span)
        if op == "best":
            value = _best_value(self.row, labels[0])
            return Expr("number", value, span=span)
        raise ValueError(f"unsupported query: {op}")


def _walk(node):
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.args))


def _validate_names(expression, scope, internal=()):
    allowed = set(scope.scalars) | set(scope.indexed) | set(internal)
    for node in _walk(expression):
        if node.op == "name" and node.value in scope.invalid:
            raise ValueError(scope.invalid[node.value])
        value = node.value if node.op == "name" else None
        indexed = isinstance(value, str) and "[" in value and value.endswith("]") and (
            value.partition("[")[0] in scope.arrays)
        if node.op == "name" and value not in allowed and not indexed:
            raise ValueError(f"unknown name: {node.value}")
        if node.op in ("_index", "_each", "_slice"):
            raise ValueError(f"unexpanded expression node: {node.op}")


def _resolve_queries(expression, queries):
    def visit(node):
        if node.op in _QUERY_ARITY:
            return queries.resolve(node.op, node.args, node.span)
        if not node.args:
            return node
        args = tuple(visit(arg) for arg in node.args)
        if args == node.args:
            return node
        return Expr(node.op, node.value, args, node.span)

    return visit(expression)


def _validate_dry(expression, scope, queries):
    for node in _walk(expression):
        if node.op in _QUERY_ARITY:
            queries.validate(node.op, node.args)
        elif node.op == "name":
            value = node.value
            if value in scope.invalid:
                raise ValueError(scope.invalid[value])
            indexed = "[" in value and value.endswith("]") and value.partition("[")[0] in scope.arrays
            if value not in scope.evaluation and not indexed:
                raise ValueError(f"unknown name: {node.value}")
        elif node.op in ("_index", "_each", "_slice"):
            raise ValueError(f"unexpanded expression node: {node.op}")


def _lists(value):
    if isinstance(value, tuple):
        return [_lists(item) for item in value]
    return value


def evaluate(text, row, variables, *, dry=False):
    """Evaluate one complete expression, let, readout or show statement."""
    try:
        if not isinstance(dry, bool):
            raise ValueError("dry must be a boolean")
        if not isinstance(text, str):
            raise ValueError("text must be a string")
        if not text.strip():
            raise ValueError("empty statement")
        log.debug("statement start chars=%d dry=%s", len(text), dry)
        scope = _Scope(row, variables, dry=dry)
        parsed = list(statements(text, phase="P7"))
        if len(parsed) != 1:
            raise ValueError("expected exactly one statement")
        name, expression = _parse_statement(parsed[0], scope.protected)
        expanded = scope.expand(expression)
        queries = _Queries(scope.row)
        if dry:
            _validate_dry(expanded, scope, queries)
            log.debug("statement validated name=%s", name or "")
            return name, None

        resolved = _resolve_queries(expanded, queries)
        _validate_names(resolved, scope, queries.values)
        formula, _ = _compile(resolved)
        frame = dict(scope.evaluation)
        frame.update(queries.values)
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            result = formula(frame)
        value = _lists(_value(result))
        log.debug("statement completed name=%s", name or "")
        return name, value
    except ValueError:
        raise
    except Diagnostic as issue:
        message = f"{issue.code}: {issue.detail}" if issue.detail else issue.code
        raise ValueError(message) from None
    except Exception as issue:
        log.exception("statement evaluation failed")
        raise ValueError(str(issue) or type(issue).__name__) from None
