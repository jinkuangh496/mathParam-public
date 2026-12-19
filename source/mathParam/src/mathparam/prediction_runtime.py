"""Persistent isolated Python runtime for declared prediction models.

The public entry point is :class:`PredictionSession`.  Construction verifies
the bundled user Python environment, maps all input columns once, loads the
frozen source snapshots and calls an optional ``prepare`` entry.  Each
``evaluate`` request sends only candidate parameters (and ``step_scale``) over
a compact binary pipe and receives fresh owned NumPy arrays.
"""
from __future__ import annotations

from collections.abc import Mapping
from hashlib import sha256
import json
import keyword
import math
import numbers
import operator
import os
from pathlib import Path
import queue
import signal
import struct
import subprocess
import tempfile
import threading
from time import perf_counter

import numpy as np

from app_paths import resource_path, user_data_path

from .documents import _local, _read
from .logging_api import get_logger
from .model import Diagnostic, RunStopped, Span
from .prediction_dependencies import is_reserved_module
from .prediction_schema import PredictionArg, PredictionCall, PredictionSource, PredictionSpec
from .python_env import PythonEnvironment, prepare_environment

log = get_logger(__name__)

OP_EVALUATE = 1
OP_BATCH = 2
OP_ERROR = 3
OP_READY = 4
OP_LOSS = 5
OP_DEBUG_COMMAND = 6
OP_ARRAYS = 7
OP_BATCH_ARRAYS = 8
OP_BATCH_RECOVER = 9
OP_BATCH_ARRAYS_RECOVER = 10
OP_RESULT = 0x81
OP_BATCH_RESULT = 0x82
OP_BATCH_RECOVER_RESULT = 0x83
OP_LOSS_RESULT = 0x85
OP_DEBUG = 0x86
OP_DEBUG_PAGE = 0x87

_HEADER = struct.Struct("<BI")
_BYTE = struct.Struct("<B")
_U16 = struct.Struct("<H")
_U32 = struct.Struct("<I")
_I32 = struct.Struct("<i")
_F64 = struct.Struct("<d")
_MAX_FRAME = 128 * 1024 * 1024
_MAX_BATCH_CHUNK = 128
_BATCH_ELEMENT_BUDGET = 2_000_000
_MAX_STDERR_TAIL = 64 * 1024
_KINDS = frozenset(("column", "parameter", "constant", "tables", "table", "slice"))
_WORKER_RESOURCE = "resources/python/prediction_worker.py"
_WORKER_DIGEST = "df89fdd8a9764c4d9dcafce04a86f1a41dfcece6c2756037ce8c123402684a95"
_MP_RESOURCE = "resources/python/mp/__init__.py"
_MP_DIGEST = "33d1d99a0bf90f39243a84b1f7cfddb073015b6ee42c240ac266dae53ecc5cd0"
_DEFAULT_STARTUP_TIMEOUT = 60.0
_DEFAULT_EVALUATE_TIMEOUT = 60.0
_MAX_TIMEOUT = 3600.0
_RECOVERABLE_STAGES = frozenset(("call", "output", "loss"))
_MAX_RECOVERABLE_LOGS = 4


def _clean_detail(detail, reason="", *, limit=800):
    text = str(detail or "prediction_error")
    if reason:
        reason = str(reason).replace("\r", " ").replace("\n", " ").strip()
        if reason:
            text = f"{text}: {reason}"
    text = text.replace("\r", " ").replace("\n", " ").strip()
    return text[:limit]


def _diagnostic(
    span,
    detail,
    reason="",
    *,
    error_type=None,
    traceback_text="",
    stage=None,
    recoverable=False,
):
    issue = Diagnostic("E055", span if isinstance(span, Span) else Span(),
                       _clean_detail(detail, reason))
    issue.reason = str(reason or "")
    issue.error_type = error_type
    issue.traceback = traceback_text or ""
    issue.stage = stage
    issue.recoverable_prediction = bool(recoverable)
    return issue


def _default_span(spec):
    calls = tuple(getattr(spec, "calls", ()) or ())
    if calls:
        span = getattr(calls[0], "span", None)
        if isinstance(span, Span):
            return span
    sources = tuple(getattr(spec, "sources", ()) or ())
    if sources:
        span = getattr(sources[0], "span", None)
        if isinstance(span, Span):
            return span
    return Span()


def _index(value, *, label, minimum=0):
    if isinstance(value, (bool, np.bool_)):
        raise ValueError(f"{label} must be an integer")
    try:
        result = operator.index(value)
    except TypeError:
        raise ValueError(f"{label} must be an integer") from None
    if result < minimum:
        raise ValueError(f"{label} must be at least {minimum}")
    return int(result)


def _timeout_option(value, label):
    if isinstance(value, (bool, np.bool_, complex, np.complexfloating)) \
            or not isinstance(value, numbers.Real):
        raise ValueError(f"{label} must be a finite number of seconds")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{label} is outside binary64 range") from None
    if not math.isfinite(number) or not 0.0 < number <= _MAX_TIMEOUT:
        raise ValueError(f"{label} must be greater than 0 and at most {_MAX_TIMEOUT:g} seconds")
    return number


def _json_meta_value(value, label):
    if isinstance(value, tuple) and value and all(isinstance(v, float) and math.isfinite(v) for v in value):
        return list(value)
    if isinstance(value, np.generic):
        value = value.item()
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"{label} must be finite")
        return number
    raise ValueError(f"{label} must be a finite number, Boolean, text or null")


def _constant_json(value, label):
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, (str, bool)):
        return value
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(f"{label} must be finite")
        return number
    if isinstance(value, (list, tuple, np.ndarray)):
        raw = np.asarray(value)
        if raw.ndim != 1:
            raise ValueError(f"{label} must be a real number or one-dimensional vector")
        if raw.dtype.kind in "bcSUV":
            raise ValueError(f"{label} must contain real numbers")
        if raw.dtype.kind == "O":
            result = []
            for item in raw:
                if isinstance(item, (bool, np.bool_, complex, np.complexfloating)):
                    raise ValueError(f"{label} must contain real numbers")
                if not isinstance(item, numbers.Real):
                    raise ValueError(f"{label} must contain real numbers")
                number = float(item)
                if not math.isfinite(number):
                    raise ValueError(f"{label} must be finite")
                result.append(number)
            return result
        if raw.dtype.kind not in "iuf":
            raise ValueError(f"{label} must contain real numbers")
        numbers_list = raw.astype(np.float64, copy=False).tolist()
        if not np.isfinite(np.asarray(numbers_list, dtype=np.float64)).all():
            raise ValueError(f"{label} must be finite")
        return numbers_list
    raise ValueError(f"{label} must be a real number or one-dimensional vector")


def _column_array(value, label):
    if isinstance(value, (str, bytes, bytearray, Mapping, bool, np.bool_)):
        raise ValueError(f"{label} must be a one-dimensional numeric vector")
    try:
        raw = np.asarray(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{label} must be a one-dimensional numeric vector") from None
    if raw.ndim != 1:
        raise ValueError(f"{label} must be one-dimensional")
    if raw.dtype.kind in "bcSUV":
        raise ValueError(f"{label} must use real numeric values")
    if raw.dtype.kind in "iuf":
        return np.ascontiguousarray(raw, dtype="<f8")
    if raw.dtype.kind == "O":
        converted = np.empty(raw.shape[0], dtype="<f8")
        for index, item in enumerate(raw):
            if item is None:
                converted[index] = np.nan
                continue
            if isinstance(item, (bool, np.bool_, complex, np.complexfloating)):
                raise ValueError(f"{label} must use real numeric values")
            if not isinstance(item, numbers.Real):
                raise ValueError(f"{label} must use real numeric values")
            converted[index] = float(item)
        return converted
    raise ValueError(f"{label} must use real numeric values")


def _row_numbers_array(value, *, expected, label):
    if value is None:
        if expected is None:
            return np.empty(0, dtype="<i8")
        return np.arange(1, expected + 1, dtype="<i8")
    raw = np.asarray(value)
    if raw.ndim != 1 or raw.dtype.kind in "bcSUV":
        raise ValueError(f"{label} must be a one-dimensional integer vector")
    if expected is not None and raw.shape[0] != expected:
        raise ValueError(f"{label} length {raw.shape[0]} does not match {expected} data rows")
    if raw.dtype.kind in "iu":
        return np.ascontiguousarray(raw, dtype="<i8")
    if raw.dtype.kind == "f":
        if not np.isfinite(raw).all() or not np.equal(raw, np.floor(raw)).all():
            raise ValueError(f"{label} must contain integer values")
        return np.ascontiguousarray(raw.astype(np.int64), dtype="<i8")
    if raw.dtype.kind == "O":
        converted = []
        for item in raw:
            if isinstance(item, (bool, np.bool_, complex, np.complexfloating)):
                raise ValueError(f"{label} must contain integer values")
            if not isinstance(item, numbers.Real) or not math.isfinite(float(item)):
                raise ValueError(f"{label} must contain integer values")
            if float(item) != math.floor(float(item)):
                raise ValueError(f"{label} must contain integer values")
            converted.append(int(item))
        return np.asarray(converted, dtype="<i8")
    raise ValueError(f"{label} must contain integer values")


def _positions_array(value, *, expected, label):
    array = _row_numbers_array(value, expected=expected, label=label)
    if array.size:
        if int(array[0]) < 1:
            raise ValueError(f"{label} must contain positive 1-based source positions")
        if array.size > 1 and not bool(np.all(np.diff(array) > 0)):
            raise ValueError(f"{label} must be strictly increasing")
    return array


def _meta_mapping(table, spec_table, label):
    raw = table.get("meta") if "meta" in table else getattr(spec_table, "meta", ())
    if raw is None:
        raw = {}
    if isinstance(raw, Mapping):
        entries = raw.items()
    else:
        try:
            entries = list(raw)
        except TypeError:
            raise ValueError(f"{label} metadata must be a mapping") from None
    result = {}
    for item in entries:
        try:
            key, value = item
        except (TypeError, ValueError):
            raise ValueError(f"{label} metadata must contain key/value pairs") from None
        if not isinstance(key, str) or not key:
            raise ValueError(f"{label} metadata keys must be non-empty strings")
        result[key] = _json_meta_value(value, f"{label} metadata {key!r}")
    return result


def _validate_inputs(spec, tables):
    span = _default_span(spec)
    if not isinstance(spec, PredictionSpec):
        raise _diagnostic(span, "prediction_spec", "expected PredictionSpec")
    spec_tables = tuple(spec.tables)
    if not spec_tables:
        raise _diagnostic(span, "prediction_tables", "prediction specification has no tables")

    expected_ids = []
    spec_by_id = {}
    for item in spec_tables:
        try:
            table_id = _index(getattr(item, "id", None), label="table id", minimum=1)
        except ValueError as exc:
            raise _diagnostic(span, "prediction_table_id", str(exc)) from None
        if table_id in spec_by_id:
            raise _diagnostic(span, "prediction_table_duplicate", f"table {table_id}")
        spec_by_id[table_id] = item
        expected_ids.append(table_id)

    if isinstance(tables, (str, bytes, Mapping)):
        raise _diagnostic(span, "prediction_tables", "tables must be an ordered collection")
    try:
        rows = list(tables)
    except TypeError:
        raise _diagnostic(span, "prediction_tables", "tables must be an ordered collection") from None

    by_id = {}
    for raw in rows:
        if not isinstance(raw, Mapping):
            raise _diagnostic(span, "prediction_table_shape", "each table must be a mapping")
        try:
            table_id = _index(raw.get("id"), label="table id", minimum=1)
        except ValueError as exc:
            raise _diagnostic(span, "prediction_table_id", str(exc)) from None
        if table_id in by_id:
            raise _diagnostic(span, "prediction_table_duplicate", f"table {table_id}")
        if table_id not in spec_by_id:
            raise _diagnostic(span, "prediction_table_unexpected", f"table {table_id}")
        by_id[table_id] = raw
    missing_ids = [table_id for table_id in expected_ids if table_id not in by_id]
    if missing_ids:
        raise _diagnostic(span, "prediction_table_missing", f"table {missing_ids[0]}")

    prepared = []
    input_rows = 0
    input_columns = 0
    for table_id in expected_ids:
        raw = by_id[table_id]
        spec_table = spec_by_id[table_id]
        label = f"table {table_id}"
        name = raw.get("name", "")
        if not isinstance(name, str):
            raise _diagnostic(span, "prediction_table_shape", f"{label} name must be text")
        try:
            meta = _meta_mapping(raw, spec_table, label)
        except ValueError as exc:
            raise _diagnostic(span, "prediction_table_meta", str(exc)) from None
        columns_raw = raw.get("columns", {})
        observed = raw.get("observed", {})
        if not isinstance(columns_raw, Mapping) or not isinstance(observed, Mapping):
            raise _diagnostic(span, "prediction_columns", f"{label} columns and observed must be mappings")
        if set(columns_raw).intersection(observed):
            raise _diagnostic(span, "prediction_columns", f"{label} observed columns must be separate")
        columns = []
        row_count = None
        for column_name, values in {**columns_raw, **observed}.items():
            if not isinstance(column_name, str) or not column_name:
                raise _diagnostic(span, "prediction_column_name",
                                  f"{label} column names must be non-empty strings")
            try:
                array = _column_array(values, f"{label} column {column_name!r}")
            except ValueError as exc:
                raise _diagnostic(span, "prediction_column_shape", str(exc)) from None
            if row_count is None:
                row_count = int(array.shape[0])
            elif int(array.shape[0]) != row_count:
                raise _diagnostic(
                    span,
                    "prediction_column_shape",
                    f"{label} column {column_name!r} has {array.shape[0]} rows, expected {row_count}",
                )
            columns.append((column_name, array, column_name in observed))
        row_raw = raw.get("row_numbers")
        try:
            row_numbers = _row_numbers_array(
                row_raw, expected=row_count, label=f"{label} row numbers"
            )
        except ValueError as exc:
            raise _diagnostic(span, "prediction_row_numbers", str(exc)) from None
        if row_count is None:
            row_count = int(row_numbers.shape[0])
        positions_raw = raw.get("positions")
        if positions_raw is None:
            positions = np.arange(spec_table.start, spec_table.start + row_count, dtype="<i8")
        else:
            try:
                positions = _positions_array(
                    positions_raw, expected=row_count, label=f"{label} positions"
                )
            except ValueError as exc:
                raise _diagnostic(span, "prediction_positions", str(exc)) from None
        flags = {}
        for name, mask in raw.get("fit_mask", {}).items():
            array = np.asarray(mask)
            if array.dtype.kind != "b" or array.shape != (row_count,):
                raise _diagnostic(span, "prediction_active", str(name))
            flags[name] = array
        prepared.append({
            "fit_mask": flags,
            "id": table_id,
            "name": name,
            "meta": meta,
            "columns": columns,
            "row_numbers": row_numbers,
            "positions": positions,
            "row_count": row_count,
        })
        input_rows += row_count
        input_columns += len(columns_raw)
    return prepared, input_rows, input_columns, expected_ids


def _validate_sources(spec):
    result = []
    modules = {}
    for index, source in enumerate(tuple(spec.sources)):
        if not isinstance(source, PredictionSource):
            raise _diagnostic(_default_span(spec), "prediction_source",
                              f"source {index} has an invalid type")
        name = getattr(source, "name", None)
        code = getattr(source, "code", None)
        filename = getattr(source, "filename", None)
        digest = getattr(source, "digest", None)
        role = getattr(source, "role", "entry")
        module = getattr(source, "module", "")
        if not isinstance(name, str) or not name:
            raise _diagnostic(_default_span(spec), "prediction_source",
                              f"source {index} name must be non-empty text")
        if not isinstance(code, str):
            raise _diagnostic(_default_span(spec), "prediction_source",
                              f"source {index} code must be text")
        if not isinstance(filename, str) or not filename:
            raise _diagnostic(_default_span(spec), "prediction_source",
                              f"source {index} filename must be text")
        if not isinstance(digest, str):
            raise _diagnostic(_default_span(spec), "prediction_source",
                              f"source {index} digest must be text")
        if role not in ("entry", "dependency"):
            raise _diagnostic(_default_span(spec), "prediction_source",
                              f"source {index} role is invalid")
        if not isinstance(module, str):
            raise _diagnostic(_default_span(spec), "prediction_source",
                              f"source {index} module must be text")
        if role == "dependency" and not module:
            raise _diagnostic(_default_span(spec), "prediction_source",
                              f"source {index} dependency requires a module name")
        if module:
            if filename == "<inline>":
                raise _diagnostic(_default_span(spec), "prediction_source",
                                  f"source {index} inline code cannot bind a module")
            if (not module.isidentifier() or keyword.iskeyword(module)
                    or is_reserved_module(module)):
                raise _diagnostic(_default_span(spec), "prediction_source",
                                  f"source {index} module name is reserved or invalid")
            identity = (code, filename, digest)
            previous = modules.get(module)
            if previous is not None and previous != identity:
                raise _diagnostic(_default_span(spec), "prediction_source",
                                  f"conflicting module {module!r}")
            modules[module] = identity
        result.append({
            "name": name,
            "code": code,
            "filename": filename,
            "digest": digest,
            "role": role,
            "module": module,
        })
    return result


def _validate_calls(spec, known_table_ids):
    default_span = _default_span(spec)
    known = set(known_table_ids)
    sources = tuple(spec.sources)
    if tuple(spec.calls) and not sources:
        raise _diagnostic(default_span, "prediction_source",
                          "prediction calls require at least one frozen source")
    parameter_order = []
    parameter_set = set()
    call_table_ids = []
    calls_config = []
    for call_index, call in enumerate(tuple(spec.calls)):
        if not isinstance(call, PredictionCall):
            raise _diagnostic(default_span, "prediction_call",
                              f"call {call_index} has an invalid type")
        span = call.span if isinstance(call.span, Span) else default_span
        name = getattr(call, "name", None)
        if not isinstance(name, str) or not name:
            raise _diagnostic(span, "prediction_call", "call entry name must be non-empty text")
        outputs = tuple(call.outputs)
        if not outputs or any(not isinstance(name, str) or not name for name in outputs):
            raise _diagnostic(span, "prediction_call_outputs",
                              "fit outputs must be non-empty names")
        if len(set(outputs)) != len(outputs):
            raise _diagnostic(span, "prediction_call_outputs", "fit outputs must be unique")
        table_ids = []
        for value in tuple(call.table_ids):
            try:
                table_id = _index(value, label="call table id", minimum=1)
            except ValueError as exc:
                raise _diagnostic(span, "prediction_call_tables", str(exc)) from None
            if table_id not in known:
                raise _diagnostic(span, "prediction_table_missing", f"table {table_id}")
            if table_id in table_ids:
                raise _diagnostic(span, "prediction_call_tables", f"duplicate table {table_id}")
            table_ids.append(table_id)
        if not table_ids:
            raise _diagnostic(span, "prediction_call_tables",
                              "each prediction call must bind at least one table")
        axis = getattr(call, "axis", "") or ""
        if not isinstance(axis, str):
            raise _diagnostic(span, "prediction_call", "alignment axis must be text")
        raw_args = tuple(call.args)
        directory_mode = any(getattr(arg, "kind", "") == "tables" for arg in raw_args)
        if directory_mode and len(table_ids) == 0:
            raise _diagnostic(span, "prediction_call_tables",
                              "whole-table call has no table ids")
        args_config = []
        for argument in raw_args:
            if not isinstance(argument, PredictionArg):
                raise _diagnostic(span, "prediction_arg", "argument has an invalid type")
            kind = argument.kind
            if kind not in _KINDS:
                raise _diagnostic(span, "prediction_arg", f"unsupported argument kind {kind!r}")
            arg_span = argument.span if isinstance(argument.span, Span) else span
            arg_name = getattr(argument, "name", "") or ""
            if kind in ("column", "parameter"):
                if not isinstance(arg_name, str) or not arg_name:
                    raise _diagnostic(arg_span, "prediction_arg",
                                      f"{kind} argument requires a non-empty name")
            elif kind == "slice":
                if not isinstance(arg_name, str):
                    raise _diagnostic(arg_span, "prediction_arg",
                                      "slice column name must be text")
            try:
                table_id = _index(getattr(argument, "table_id", 0) or 0,
                                  label="argument table id", minimum=0)
            except ValueError as exc:
                raise _diagnostic(arg_span, "prediction_arg", str(exc)) from None
            if table_id and table_id not in known:
                raise _diagnostic(arg_span, "prediction_table_missing", f"table {table_id}")
            if directory_mode and kind in ("column", "table", "slice") and table_id == 0:
                raise _diagnostic(
                    arg_span,
                    "prediction_arg",
                    f"{kind} argument must name a table explicitly in a whole-table call",
                )
            entry = {
                "kind": kind,
                "name": arg_name,
                "table_id": table_id,
            }
            if kind == "parameter":
                if arg_name not in parameter_set:
                    parameter_set.add(arg_name)
                    parameter_order.append(arg_name)
            elif kind == "constant":
                try:
                    entry["value"] = _constant_json(
                        argument.value, f"constant argument for table {table_id or table_ids[0]}"
                    )
                except ValueError as exc:
                    raise _diagnostic(arg_span, "prediction_constant", str(exc)) from None
            elif kind == "slice":
                try:
                    start = _index(argument.start, label="slice start", minimum=1)
                except ValueError as exc:
                    raise _diagnostic(arg_span, "prediction_slice", str(exc)) from None
                stop_value = getattr(argument, "stop", None)
                if stop_value is None:
                    stop = None
                else:
                    try:
                        stop = _index(stop_value, label="slice stop", minimum=1)
                    except ValueError as exc:
                        raise _diagnostic(arg_span, "prediction_slice", str(exc)) from None
                    if stop < start:
                        raise _diagnostic(arg_span, "prediction_slice",
                                          "slice stop must not precede start")
                entry["start"] = start
                entry["stop"] = stop
            args_config.append(entry)
        calls_config.append({
            "name": name,
            "outputs": list(outputs),
            "table_ids": table_ids,
            "axis": axis,
            "method": getattr(call, "method", "") or "",
            "args": args_config,
        })
        call_table_ids.append(tuple(table_ids))
    return tuple(parameter_order), calls_config, tuple(call_table_ids)


def _context_value(value, label):
    """Keep rectangular array shapes, including matrices computed by DSL expressions."""
    if not isinstance(value, (list, tuple, np.ndarray)):
        return _constant_json(value, label)
    array = np.asarray(value)
    if array.ndim == 0:
        return _constant_json(array.item(), label)
    if array.dtype.kind not in "iuf" or any(n > 0xffffffff for n in array.shape):
        raise ValueError(f"{label} must be a real numeric array")
    array = np.ascontiguousarray(array, dtype="<f8")
    if not np.isfinite(array).all():
        raise ValueError(f"{label} must be finite")
    return array


def _context_config(spec, arguments):
    """Freeze static names once and order candidate fields independently of call arity."""
    try:
        params = dict.fromkeys(spec.context_params)
        derived = dict.fromkeys(spec.context_derived)
        for name in arguments:
            if name not in derived:
                params[name] = None
        if params.keys() & derived.keys():
            raise ValueError("parameter and derived names must be distinct")
        constants = {}
        for name, raw in (*spec.context_constants, *spec.strings):
            value = _context_value(raw, f"constant {name!r}")
            constants[name] = value.tolist() if isinstance(value, np.ndarray) else value
        if any(not isinstance(k, str) or not k for k in (*params, *derived, *constants)):
            raise ValueError("context names must be non-empty text")
        table_keys = {f"@{t.id}" for t in spec.tables}
        for field in derived:
            if field.startswith("@"):
                table, _, name = field.partition(":")
                if table not in table_keys or not name:
                    raise ValueError(f"invalid table-scoped derived field {field!r}")
        if not isinstance(spec.context_title, str) or not isinstance(spec.loss_entry, str):
            raise ValueError("question title and loss entry must be text")
    except (TypeError, ValueError, OverflowError) as exc:
        raise _diagnostic(_default_span(spec), "prediction_context", str(exc)) from exc
    return (*params, *derived), {
        "derived": list(derived), "constants": constants, "title": spec.context_title,
        "enabled": bool(spec.use_mp), "loss": spec.loss_entry,
    }


def _write_padded(stream, array, offset):
    padding = (-offset) % 8
    if padding:
        stream.write(b"\x00" * padding)
        offset += padding
    start = offset
    data = memoryview(np.ascontiguousarray(array)).cast("B")
    if data:
        written = stream.write(data)
        if written != len(data):
            raise OSError("short write while preparing prediction input")
        offset += len(data)
    return start, offset


def _write_input(path, prepared_tables):
    offset = 0
    config_tables = []
    with open(path, "wb") as stream:
        for table in prepared_tables:
            row_offset, offset = _write_padded(stream, table["row_numbers"], offset)
            row_info = {"offset": row_offset, "length": int(table["row_numbers"].shape[0])}
            position_offset, offset = _write_padded(stream, table["positions"], offset)
            position_info = {
                "offset": position_offset,
                "length": int(table["positions"].shape[0]),
            }
            columns = []
            for name, array, protected in table["columns"]:
                column_offset, offset = _write_padded(stream, array, offset)
                columns.append({
                    "name": name,
                    "observed": protected,
                    "offset": column_offset,
                    "length": int(array.shape[0]),
                })
            flags = {}
            for name, mask in table["fit_mask"].items():
                flags[name], offset = _write_padded(stream, mask, offset)
            config_tables.append({
                "fit_mask": flags,
                "id": table["id"],
                "name": table["name"],
                "meta": table["meta"],
                "row_numbers": row_info,
                "positions": position_info,
                "columns": columns,
            })
        stream.flush()
    return config_tables, offset


def _write_all(stream, data):
    view = memoryview(data)
    while view:
        written = stream.write(view)
        if written is None:
            return
        if written <= 0:
            raise BrokenPipeError("prediction worker pipe closed")
        view = view[written:]


def _frame_bytes(opcode, payload):
    return _HEADER.pack(opcode, len(payload)) + payload


def _array_request(opcode, rows, header, span):
    # Only candidates with arrays use shape prefixes. Ordinary scalar
    # evaluations keep their contiguous binary64 layout.
    payload = bytearray(header)
    for row in rows:
        for value in row:
            if isinstance(value, np.ndarray):
                if len(payload) + (1 + value.ndim) * _U32.size + value.nbytes > _MAX_FRAME:
                    raise _diagnostic(span, "python_parameter", "derived array request too large")
                payload += struct.pack(f"<{value.ndim + 1}I", value.ndim, *value.shape)
                if value.nbytes:
                    payload += memoryview(value).cast("B")
            else:
                payload += struct.pack("<Id", 0, value)
    if len(payload) > _MAX_FRAME:
        raise _diagnostic(span, "python_parameter", "candidate request too large")
    return _frame_bytes(opcode, payload)


def _request_single(parameters, step_scale, span):
    if any(isinstance(v, np.ndarray) for v in parameters):
        return _array_request(OP_ARRAYS, [parameters], _F64.pack(step_scale), span)
    values = np.empty(len(parameters) + 1, dtype="<f8")
    values[0] = step_scale
    if parameters:
        values[1:] = parameters
    payload = values.tobytes()
    return _frame_bytes(OP_EVALUATE, payload)


def _request_batch(rows, step_scale, span, *, first, recover=False):
    count = len(rows)
    header = struct.pack("<dI?", step_scale, count, first)
    scalar_opcode = OP_BATCH_RECOVER if recover else OP_BATCH
    array_opcode = OP_BATCH_ARRAYS_RECOVER if recover else OP_BATCH_ARRAYS
    if any(isinstance(v, np.ndarray) for row in rows for v in row):
        return _array_request(array_opcode, rows, header, span)
    if rows and rows[0]:
        flat = np.asarray(rows, dtype="<f8")
        return _frame_bytes(scalar_opcode, header + flat.tobytes())
    return _frame_bytes(scalar_opcode, header)


class _ProtocolError(Exception):
    pass


class _ResultDecoder:
    __slots__ = ("view", "pos", "length")

    def __init__(self, payload, offset=0):
        self.view = memoryview(payload)
        self.pos = offset
        self.length = len(payload)

    def need(self, size):
        end = self.pos + size
        if size < 0 or end > self.length:
            raise _ProtocolError("truncated prediction response")
        return self.pos, end

    def u16(self):
        start, _ = self.need(_U16.size)
        value = _U16.unpack_from(self.view, start)[0]
        self.pos += _U16.size
        return value

    def u8(self):
        start, _ = self.need(_BYTE.size)
        value = _BYTE.unpack_from(self.view, start)[0]
        self.pos += _BYTE.size
        return value

    def u32(self):
        start, _ = self.need(_U32.size)
        value = _U32.unpack_from(self.view, start)[0]
        self.pos += _U32.size
        return value

    def i32(self):
        start, _ = self.need(_I32.size)
        value = _I32.unpack_from(self.view, start)[0]
        self.pos += _I32.size
        return value

    def raw(self, size):
        start, end = self.need(size)
        self.pos = end
        return self.view[start:end]

    def doubles(self, count):
        if count < 0 or count > _MAX_FRAME // 8:
            raise _ProtocolError("invalid prediction array length")
        start, end = self.need(count * 8)
        self.pos = end
        return np.frombuffer(self.view[start:end], dtype="<f8").astype(np.float64, copy=True)


class PredictionSession:
    """Evaluate one immutable prediction specification in a persistent worker.

    ``tables`` is an ordered sequence of mappings compatible with the model's
    ``PredictionTable`` list.  Each mapping contains ``id``, ``name``, ``meta``,
    ``columns``, optional protected ``observed``, ``row_numbers`` and ``positions``.  ``positions`` holds the
    one-based source positions after range selection and row filtering and is
    used by DSL table slices.  Optional ``fit_mask`` maps each fitted response to a read-only boolean array.

    ``context_derived`` and the candidate mapping use ``@<id>:<name>`` for a
    table-local value. Unqualified derived fields are shared by all tables.
    ``evaluate(parameters, *, step_scale=1.0)`` returns a list aligned with
    ``spec.calls``.  Each element maps original table ids to
    ``{"axis": ndarray | None, "values": {name: ndarray}}``.  Every returned
    array owns its memory, so later requests cannot overwrite it.

    If supplied, ``debug(frame)`` returns step, next, continue, stop or
    page:<variable id>:<zero-based offset>:<limit>. A page is returned in
    frame["page"] at the same stop. Callback time does not consume the timeout.
    Resume actions can instead supply {"action": ..., "breakpoints": [[i, n], ...]}.
    Each update replaces all stops using zero-based source indices and one-based
    module lines. An empty list clears them. Plain actions keep existing stops.
    Stops include a breakpoint flag and, for small sets, the module's sorted
    list of breakable function lines. Variable pages retain these fields.
    """

    def __init__(
        self,
        spec,
        tables,
        cancel=None,
        *,
        debug=None,
        environment: PythonEnvironment | None = None,
        startup_timeout=_DEFAULT_STARTUP_TIMEOUT,
        evaluate_timeout=_DEFAULT_EVALUATE_TIMEOUT,
    ):
        started = perf_counter()
        self._started = started
        self._cancel = cancel
        if debug is not None and not callable(debug):
            raise _diagnostic(_default_span(spec), "prediction_debug", "debug must be callable")
        self._debug = debug
        self._debug_frame = None
        if cancel is not None and not callable(getattr(cancel, "is_set", None)):
            raise _diagnostic(_default_span(spec), "prediction_cancel",
                              "cancel must provide is_set()")
        if self._cancelled():
            raise RunStopped("cancelled")
        try:
            self._startup_timeout = _timeout_option(startup_timeout, "startup_timeout")
            self._evaluate_timeout = _timeout_option(evaluate_timeout, "evaluate_timeout")
        except ValueError as exc:
            raise _diagnostic(_default_span(spec), "prediction_timeout", str(exc)) from exc

        self._spec = spec
        self._span = _default_span(spec)
        self._io_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._closed = False
        self._broken = False
        self._proc = None
        self._job = None
        self._temp = None
        self._stdout_thread = None
        self._stderr_thread = None
        self._frames = queue.Queue()
        self._stderr_tail = bytearray()
        self._call_table_ids = ()
        self._parameters = ()
        self._param_spans = {}
        self._table_rows = {}
        self._batch_chunk = 1
        self._recoverable_errors = 0
        self._recoverable_logs = 0
        self._stats = {
            "startup_seconds": 0.0,
            "environment_seconds": 0.0,
            "input_seconds": 0.0,
            "worker_load_seconds": 0.0,
            "worker_prepare_seconds": 0.0,
            "evaluate_seconds": 0.0,
            "batch_seconds": 0.0,
            "loss_seconds": 0.0,
            "loss_requests": 0,
            "debug_paused_seconds": 0.0,
            "debug_stops": 0,
            "debug_pages": 0,
            "wait_seconds": 0.0,
            "send_seconds": 0.0,
            "decode_seconds": 0.0,
            "worker_seconds": 0.0,
            "last_seconds": 0.0,
            "timeouts": 0,
            "startup_timeout_seconds": self._startup_timeout,
            "evaluate_timeout_seconds": self._evaluate_timeout,
            "requests": 0,
            "batch_requests": 0,
            "worker_requests": 0,
            "candidates": 0,
            "tables": 0,
            "calls": 0,
            "parameters": 0,
            "input_rows": 0,
            "input_columns": 0,
            "input_bytes": 0,
            "output_axes": 0,
            "output_vectors": 0,
            "output_points": 0,
            "closed": False,
        }

        try:
            prepared_tables, input_rows, input_columns, table_ids = _validate_inputs(spec, tables)
            sources_config = _validate_sources(spec)
            arguments, calls_config, call_table_ids = _validate_calls(spec, table_ids)
            parameter_order, context = _context_config(spec, arguments)
            self._parameters = parameter_order
            self._derived = frozenset(context["derived"])
            # The host supplies both individual coordinates and a rectangular
            # view for declared indexed parameters. Scalar fields stay scalar.
            self._array_fields = self._derived.union(
                name.partition("[")[0] for name in spec.context_params
                if "[" in name and name.endswith("]")
            )
            self._call_table_ids = call_table_ids
            self._table_rows = {table["id"]: table["row_count"] for table in prepared_tables}
            self._param_spans = self._parameter_spans(spec, parameter_order)
            self._stats.update(
                tables=len(table_ids),
                calls=len(calls_config),
                parameters=len(parameter_order),
                input_rows=input_rows,
                input_columns=input_columns,
            )
            self._batch_chunk = self._choose_batch_chunk(calls_config)

            path = self._verified_resource(_WORKER_RESOURCE, _WORKER_DIGEST)
            package = self._verified_resource(_MP_RESOURCE, _MP_DIGEST)
            environment_started = perf_counter()
            try:
                if environment is None:
                    env = prepare_environment(user_data_path() / "Python")
                else:
                    if not isinstance(environment, PythonEnvironment):
                        raise Diagnostic("E055", detail="python_environment")
                    env = prepare_environment(environment.home, runtime_dir=environment.runtime)
            except Diagnostic as exc:
                log.exception("prediction Python environment rejected")
                raise _diagnostic(
                    self._span,
                    "python_runtime",
                    f"{exc.code}:{exc.detail}" if exc.detail else exc.code,
                ) from exc
            self._stats["environment_seconds"] = perf_counter() - environment_started
            self._check_cancel()

            temp = tempfile.TemporaryDirectory(prefix="prediction-", dir=env.cwd.parent / "temp")
            self._temp = temp
            session_dir = Path(temp.name)
            input_file = session_dir / "inputs.bin"
            config_file = session_dir / "config.json"
            input_started = perf_counter()
            config_tables, input_size = _write_input(input_file, prepared_tables)
            config = {
                "version": 2,
                "inputs": {"path": str(input_file), "size": input_size},
                "mp": {"path": str(package), "digest": _MP_DIGEST},
                "context": context,
                "debug": debug is not None,
                "parameters": list(parameter_order),
                "tables": config_tables,
                "sources": sources_config,
                "calls": calls_config,
            }
            try:
                config_file.write_text(
                    json.dumps(config, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
                    encoding="utf-8",
                )
            except OSError:
                log.exception("prediction configuration write failed")
                raise _diagnostic(self._span, "python_config", "could not write worker configuration") from None
            self._stats["input_seconds"] = perf_counter() - input_started
            self._stats["input_bytes"] = input_size
            self._check_cancel()

            startup_deadline = perf_counter() + self._startup_timeout
            self._launch(env, path, config_file)
            opcode, payload = self._wait_for_frame(
                deadline=startup_deadline, timeout_phase="startup"
            )
            if opcode == OP_ERROR:
                self._raise_worker_error(payload)
            if opcode != OP_READY:
                raise _diagnostic(self._span, "python_protocol",
                                  f"expected ready frame, received {opcode}")
            ready = self._decode_json_object(payload, "ready")
            try:
                load_seconds = float(ready["load_seconds"])
                prepare_seconds = float(ready["prepare_seconds"])
            except (KeyError, TypeError, ValueError):
                raise _diagnostic(self._span, "python_protocol",
                                  "worker ready frame is missing timing fields") from None
            self._stats["worker_load_seconds"] = load_seconds
            self._stats["worker_prepare_seconds"] = prepare_seconds
            curve_backend = ready.get("curve_backend", "python")
            self._stats["curve_backend"] = curve_backend
            if curve_backend == "python-fallback":
                log.warning("optional soil kernel unavailable, using the original Python curve")
            elif curve_backend != "python":
                log.info("prediction curve backend=%s", curve_backend)
            self._stats["startup_seconds"] = perf_counter() - started
            log.info(
                "prediction session ready tables=%d calls=%d parameters=%d input_bytes=%d "
                "startup=%.4fs load=%.4fs prepare=%.4fs mp=%s loss=%s debug=%s",
                len(table_ids), len(calls_config), len(parameter_order), input_size,
                self._stats["startup_seconds"], load_seconds, prepare_seconds,
                spec.use_mp, bool(spec.loss_entry), debug is not None,
            )
        except RunStopped:
            self._cleanup_failed_start()
            raise
        except Diagnostic:
            self._cleanup_failed_start()
            raise
        except BaseException as exc:
            self._cleanup_failed_start()
            log.exception("prediction session startup failed")
            raise _diagnostic(
                self._span,
                "python_startup",
                f"{type(exc).__name__}: {exc}",
                error_type=type(exc).__name__,
            ) from exc

    def _parameter_spans(self, spec, parameter_order):
        spans = {}
        for call in tuple(spec.calls):
            for argument in tuple(call.args):
                if getattr(argument, "kind", "") != "parameter":
                    continue
                name = argument.name
                if name in parameter_order and name not in spans:
                    spans[name] = argument.span if isinstance(argument.span, Span) else call.span
        return spans

    def _choose_batch_chunk(self, calls_config):
        estimate = 0
        for call in calls_config:
            outputs = max(1, len(call["outputs"]))
            for table_id in call["table_ids"]:
                estimate += max(1, self._table_rows.get(table_id, 0)) * outputs
        if estimate <= 0:
            return _MAX_BATCH_CHUNK
        return min(_MAX_BATCH_CHUNK, max(1, _BATCH_ELEMENT_BUDGET // estimate))

    def _verified_resource(self, resource, digest):
        try:
            path = _local(resource_path(resource), {".py"})
            data = _read(path)
            data.decode("utf-8")
        except Diagnostic as exc:
            log.exception("prediction worker resource rejected")
            raise _diagnostic(
                self._span,
                "python_host",
                f"{exc.code}:{exc.detail}" if exc.detail else exc.code,
            ) from exc
        except (OSError, UnicodeDecodeError) as exc:
            log.exception("prediction resource unreadable or not UTF-8 path=%s", resource)
            raise _diagnostic(self._span, "python_host", f"invalid UTF-8 resource {resource}") from exc
        if sha256(data).hexdigest() != digest:
            log.error("prediction worker integrity check failed path=%s", path)
            raise _diagnostic(self._span, "python_host", f"{resource} digest mismatch")
        return path

    def _launch(self, env, worker_path, config_path):
        try:
            command = env.argv(worker_path, str(config_path))
        except Diagnostic as exc:
            log.exception("prediction worker argv rejected")
            raise _diagnostic(self._span, "python_host",
                              f"{exc.code}:{exc.detail}" if exc.detail else exc.code) from exc
        options = {
            "cwd": env.cwd,
            "env": env.environment(),
            "shell": False,
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
        }
        if os.name == "nt":
            options["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            options["start_new_session"] = True
        try:
            proc = subprocess.Popen(command, **options)
        except OSError as exc:
            log.exception("prediction worker launch failed")
            raise _diagnostic(self._span, "python_launch", str(exc)) from exc
        self._proc = proc
        if os.name == "nt":
            try:
                from .python_process import _Job
                self._job = _Job(proc)
            except Exception as exc:
                log.exception("prediction worker job assignment failed")
                self._terminate_process()
                raise _diagnostic(self._span, "python_job", str(exc)) from exc
        self._stdout_thread = threading.Thread(
            target=self._read_stdout, name="mathparam-prediction-stdout", daemon=True
        )
        self._stderr_thread = threading.Thread(
            target=self._read_stderr, name="mathparam-prediction-stderr", daemon=True
        )
        self._stdout_thread.start()
        self._stderr_thread.start()

    def _read_exact(self, stream, size):
        chunks = []
        remaining = size
        while remaining:
            chunk = stream.read(remaining)
            if not chunk:
                if remaining == size:
                    return None
                raise EOFError("truncated prediction response")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _read_stdout(self):
        stream = self._proc.stdout if self._proc is not None else None
        try:
            while stream is not None:
                header = self._read_exact(stream, _HEADER.size)
                if header is None:
                    break
                opcode, size = _HEADER.unpack(header)
                if size > _MAX_FRAME:
                    self._frames.put(("__bad__", "prediction worker frame exceeded limit"))
                    break
                payload = self._read_exact(stream, size)
                if payload is None:
                    raise EOFError("truncated prediction response payload")
                self._frames.put((opcode, payload))
        except BaseException as exc:
            self._frames.put(("__bad__", f"{type(exc).__name__}: {exc}"))
        finally:
            self._frames.put(None)

    def _read_stderr(self):
        stream = self._proc.stderr if self._proc is not None else None
        try:
            while stream is not None:
                read = getattr(stream, "read1", stream.read)
                chunk = read(8192)
                if not chunk:
                    break
                self._stderr_tail.extend(chunk)
                if len(self._stderr_tail) > _MAX_STDERR_TAIL:
                    del self._stderr_tail[:-_MAX_STDERR_TAIL]
        except (OSError, ValueError):
            pass

    def _cancelled(self):
        return self._cancel is not None and self._cancel.is_set()

    def _check_cancel(self):
        if self._cancelled():
            self._broken = True
            self._terminate_process()
            raise RunStopped("cancelled")

    def _stderr_text(self, limit=500):
        text = bytes(self._stderr_tail).decode("utf-8", errors="replace")
        return text[-limit:] if len(text) > limit else text

    def _timed_out(self, phase):
        limit = self._startup_timeout if phase == "startup" else self._evaluate_timeout
        self._broken = True
        self._stats["timeouts"] += 1
        self._terminate_process()
        log.warning("prediction worker timed out phase=%s limit=%.3fs", phase, limit)
        raise RunStopped("timed_out")

    def _wait_for_frame(self, *, deadline=None, timeout_phase="evaluate"):
        while True:
            self._check_cancel()
            wait = 0.02
            if deadline is not None:
                remaining = deadline - perf_counter()
                if remaining <= 0.0:
                    self._timed_out(timeout_phase)
                wait = min(wait, remaining)
            try:
                item = self._frames.get(timeout=wait)
            except queue.Empty:
                proc = self._proc
                if proc is None:
                    raise _diagnostic(self._span, "python_exit", "worker is not running")
                if proc.poll() is not None and self._stdout_thread is not None \
                        and not self._stdout_thread.is_alive():
                    try:
                        item = self._frames.get_nowait()
                    except queue.Empty:
                        raise _diagnostic(self._span, "python_exit",
                                          f"worker exited with code {proc.returncode}") from None
                elif deadline is not None and perf_counter() >= deadline:
                    self._timed_out(timeout_phase)
                else:
                    continue
            if item is None:
                proc = self._proc
                code = proc.poll() if proc is not None else None
                tail = self._stderr_text()
                reason = f"worker exited with code {code}"
                if tail:
                    reason += f": {tail}"
                self._broken = True
                raise _diagnostic(self._span, "python_exit", reason, stage="protocol")
            if isinstance(item, tuple) and len(item) == 2 and item[0] == "__bad__":
                self._broken = True
                raise _diagnostic(self._span, "python_protocol", item[1], stage="protocol")
            if item[0] in (OP_DEBUG, OP_DEBUG_PAGE):
                paused = self._debug_event(*item)
                if deadline is not None:
                    deadline += paused
                continue
            return item

    def _debug_resume(self, command):
        """Validate the entire replacement before sending it to the paused worker."""
        if isinstance(command, str) and command in ("step", "next", "continue"):
            return command
        if (not isinstance(command, dict) or set(command) - {"reset_hits"} != {"action", "breakpoints"}
                or command["action"] not in ("step", "next", "continue")
                or not isinstance(command["breakpoints"], (list, tuple))):
            raise ValueError("invalid debug command")
        reset = command.get("reset_hits", [])
        if not isinstance(reset, list) or any(type(i) is not int or not 0 <= i < len(command["breakpoints"])
                                              for i in reset):
            raise ValueError("invalid breakpoint reset")
        reset = set(reset)
        points = []
        for index, pair in enumerate(command["breakpoints"]):
            if not isinstance(pair, (list, tuple)) or len(pair) not in (2, 3):
                raise ValueError("invalid breakpoint")
            source, line = pair[:2]
            if (type(source) is not int or not 0 <= source < len(self._spec.sources)
                    or type(line) is not int or line < 1):
                raise ValueError("invalid breakpoint position")
            entry = [source, line]
            if len(pair) == 3:
                from .debug_condition import parse_condition
                if not isinstance(pair[2], str):
                    raise ValueError("invalid breakpoint condition")
                entry.append(parse_condition(pair[2]))
                if index in reset:
                    entry.append(True)
            points.append(entry)
        log.debug("prediction debug resume action=%s breakpoints=%d",
                  command["action"], len(command["breakpoints"]))
        return json.dumps(dict(action=command["action"], breakpoints=points),
                          separators=(",", ":"), ensure_ascii=True)

    def _debug_event(self, opcode, payload):
        """Exchange commands only at worker stops. The application receives plain data."""
        try:
            if self._debug is None or len(payload) > 4 * 1024 * 1024:
                raise ValueError("unexpected debug frame")
            data = self._decode_json_object(payload, "debug")
            if opcode == OP_DEBUG:
                if (not isinstance(data.get("variables"), list) or type(data.get("line")) is not int
                        or data["line"] < 1 or type(data.get("source_index")) is not int
                        or not 0 <= data["source_index"] < len(self._spec.sources)
                        or type(data.get("breakpoint", False)) is not bool
                        or type(data.get("breakpoint_hits", 1)) is not int or data.get("breakpoint_hits", 1) < 1
                        or data.get("condition_error") not in (None, "unknown", "value", "arithmetic")):
                    raise ValueError("invalid debug stop")
                lines = data.get("breakable")
                if lines is not None and (not isinstance(lines, list) or len(lines) > 4096
                                          or any(type(n) is not int or n < 1 for n in lines)):
                    raise ValueError("invalid debug lines")
                self._debug_frame = data
                self._stats["debug_stops"] += 1
                frame = data
            else:
                if self._debug_frame is None or not isinstance(data.get("items"), list):
                    raise ValueError("unexpected debug page")
                self._stats["debug_pages"] += 1
                frame = {**self._debug_frame, "page": data}
            started = perf_counter()
            try:
                command = self._debug(frame)
            finally:
                paused = perf_counter() - started
                self._stats["debug_paused_seconds"] += paused
            self._check_cancel()
            if command == "stop":
                raise RunStopped("cancelled")
            if isinstance(command, str) and command.startswith("page:") and len(command) <= 80:
                _, key, offset, limit = command.split(":")
                key, offset, limit = int(key), int(offset), int(limit)
                if key <= 0 or offset < 0 or limit < 1:
                    raise ValueError("invalid debug page request")
                command = f"page:{key}:{offset}:{min(100, limit)}"
            else:
                command = self._debug_resume(command)
                self._debug_frame = None
            self._send(_frame_bytes(OP_DEBUG_COMMAND, command.encode("ascii")))
            return paused
        except BaseException as exc:
            self._debug_frame = None
            self._broken = True
            self._terminate_process()
            if isinstance(exc, RunStopped):
                log.info("prediction debug stopped")
                raise
            if not isinstance(exc, Exception) or isinstance(exc, Diagnostic):
                raise
            log.exception("prediction debug callback failed")
            raise _diagnostic(self._span, "python_debug", str(exc), stage="debug") from exc

    def _decode_json_object(self, payload, label):
        try:
            value = json.loads(bytes(payload).decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            self._broken = True
            raise _diagnostic(self._span, "python_protocol",
                              f"invalid {label} JSON from worker") from None
        if not isinstance(value, dict):
            self._broken = True
            raise _diagnostic(self._span, "python_protocol",
                              f"{label} frame must be a JSON object")
        return value

    def _worker_diagnostic(self, info):
        call_index = info.get("call")
        source_index = info.get("source")
        span = self._span
        calls = tuple(self._spec.calls)
        sources = tuple(self._spec.sources)
        if isinstance(call_index, int) and not isinstance(call_index, bool) \
                and 0 <= call_index < len(calls):
            candidate = getattr(calls[call_index], "span", None)
            if isinstance(candidate, Span):
                span = candidate
        elif isinstance(source_index, int) and not isinstance(source_index, bool) \
                and 0 <= source_index < len(sources):
            candidate = getattr(sources[source_index], "span", None)
            if isinstance(candidate, Span):
                span = candidate
        detail = info.get("detail") or "python_error"
        error_type = info.get("type")
        message = info.get("message") or ""
        trace = info.get("traceback") or ""
        reason = message
        if error_type and error_type != "PredictionError":
            reason = f"{error_type}: {message}" if message else error_type
        frames = info.get("frames")
        if isinstance(frames, list):
            entry = (calls[call_index].name if type(call_index) is int and 0 <= call_index < len(calls)
                     else None)
            reported = (sources[source_index] if type(source_index) is int
                        and 0 <= source_index < len(sources) else None)
            origin = reported or next((s for s in sources if s.name == entry
                                       and getattr(s, "role", "entry") == "entry"), None)
            for frame in reversed(frames):
                if type(frame) is not list or len(frame) != 3:
                    continue
                filename, line, byte_col = frame
                source = origin if origin is not None and origin.filename == filename else None
                if source is None and filename != "<inline>":
                    source = next((item for item in sources if item.filename == filename), None)
                if source is None:
                    continue
                lines = source.code.splitlines()
                if type(line) is not int or not 1 <= line <= len(lines):
                    continue
                prefix = lines[line-1].encode("utf8")[:byte_col] if type(byte_col) is int else b""
                col = len(prefix.decode("utf8", errors="ignore")) + 1
                if source.filename == "<inline>" and source.first_line > 1:
                    line += source.first_line-1
                    span = Span(line, col, line, col+1)
                reason = f"{source.filename}:{line}:{col}  {reason}"
                break
        if info.get("stage") == "protocol":
            self._broken = True
        recoverable = info.get("recoverable") is True \
            and info.get("stage") in _RECOVERABLE_STAGES
        return _diagnostic(
            span,
            detail,
            reason,
            error_type=error_type,
            traceback_text=trace,
            stage=info.get("stage"),
            recoverable=recoverable,
        )

    def _raise_worker_error(self, payload):
        info = self._decode_json_object(payload, "error")
        issue = self._worker_diagnostic(info)
        if issue.recoverable_prediction:
            self._record_recoverable(
                1,
                "prediction worker recoverable error stage=%s call=%s source=%s "
                "detail=%s reason=%s",
                info.get("stage"), info.get("call"), info.get("source"),
                info.get("detail") or "python_error", issue.reason[:240],
            )
        else:
            log.error(
                "prediction worker error stage=%s call=%s source=%s detail=%s reason=%s\n%s",
                info.get("stage"), info.get("call"), info.get("source"),
                info.get("detail") or "python_error", issue.reason,
                info.get("traceback") or "",
            )
        raise issue

    def _record_recoverable(self, count, message, *args):
        self._recoverable_errors += int(count)
        if self._recoverable_logs < _MAX_RECOVERABLE_LOGS:
            self._recoverable_logs += 1
            log.warning(message, *args)
        elif self._recoverable_logs == _MAX_RECOVERABLE_LOGS:
            self._recoverable_logs += 1
            log.warning(
                "prediction recoverable error logging suppressed total_errors=%d",
                self._recoverable_errors,
            )

    def _validate_parameters(self, parameters):
        if not isinstance(parameters, Mapping):
            raise _diagnostic(self._span, "python_parameter",
                              "evaluation parameters must be a mapping")
        values = []
        for name in self._parameters:
            if name not in parameters:
                raise _diagnostic(
                    self._param_spans.get(name, self._span),
                    "python_parameter",
                    f"missing parameter {name!r}",
                )
            value = parameters[name]
            if name in self._array_fields and isinstance(value, (np.ndarray, tuple, list)):
                try:
                    value = _context_value(value, f"context field {name!r}")
                except (TypeError, ValueError, OverflowError) as exc:
                    raise _diagnostic(self._param_spans.get(name, self._span),
                                      "python_parameter", str(exc)) from exc
                if isinstance(value, np.ndarray):
                    values.append(value)
                    continue
            if isinstance(value, (bool, np.bool_, complex, np.complexfloating)) \
                    or not isinstance(value, numbers.Real):
                raise _diagnostic(
                    self._param_spans.get(name, self._span),
                    "python_parameter",
                    f"parameter {name!r} must be a finite real number",
                )
            try:
                number = float(value)
            except (TypeError, ValueError, OverflowError):
                raise _diagnostic(
                    self._param_spans.get(name, self._span),
                    "python_parameter",
                    f"parameter {name!r} is outside binary64 range",
                ) from None
            if not math.isfinite(number):
                raise _diagnostic(
                    self._param_spans.get(name, self._span),
                    "python_parameter",
                    f"parameter {name!r} must be finite",
                )
            values.append(number)
        return values

    def _validate_step_scale(self, value):
        if isinstance(value, (bool, np.bool_, complex, np.complexfloating)) \
                or not isinstance(value, numbers.Real):
            raise _diagnostic(self._span, "prediction_step_scale",
                              "step_scale must be a finite positive real number")
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            raise _diagnostic(self._span, "prediction_step_scale",
                              "step_scale is outside binary64 range") from None
        if not math.isfinite(number) or number <= 0.0:
            raise _diagnostic(self._span, "prediction_step_scale",
                              "step_scale must be finite and positive")
        return number

    def _ensure_usable(self):
        self._check_cancel()
        with self._state_lock:
            closed = self._closed
            broken = self._broken
        if closed:
            raise _diagnostic(self._span, "python_closed", "prediction session is closed")
        if broken or self._proc is None:
            raise _diagnostic(self._span, "python_closed", "prediction worker is no longer available")

    def _send(self, request):
        started = perf_counter()
        try:
            _write_all(self._proc.stdin, request)
            self._proc.stdin.flush()
        except (OSError, ValueError, BrokenPipeError) as exc:
            self._broken = True
            self._terminate_process()
            log.exception("prediction request write failed")
            raise _diagnostic(self._span, "python_exit",
                              f"could not send request: {type(exc).__name__}: {exc}") from exc
        elapsed = perf_counter() - started
        self._stats["send_seconds"] += elapsed
        return elapsed

    def _receive(self, *, deadline=None, timeout_phase="evaluate"):
        started = perf_counter()
        try:
            return self._wait_for_frame(deadline=deadline, timeout_phase=timeout_phase)
        finally:
            self._stats["wait_seconds"] += perf_counter() - started

    def _decode_result_set(self, decoder):
        call_count = decoder.u32()
        if call_count != len(self._call_table_ids):
            raise _ProtocolError(
                f"worker returned {call_count} call results, expected {len(self._call_table_ids)}"
            )
        results = []
        axes = vectors = points = 0
        for call_index, expected_ids in enumerate(self._call_table_ids):
            table_count = decoder.u32()
            if table_count != len(expected_ids):
                raise _ProtocolError("prediction table result count mismatch")
            call_result = {}
            for expected_table in expected_ids:
                table_id = decoder.i32()
                if table_id != expected_table:
                    raise _ProtocolError(
                        f"prediction result table {table_id} does not match expected {expected_table}"
                    )
                axis_len = decoder.i32()
                if axis_len == -1:
                    axis = None
                elif axis_len > 0:
                    axis = decoder.doubles(axis_len)
                    axes += 1
                else:
                    raise _ProtocolError("invalid prediction axis length")
                value_count = decoder.u32()
                if value_count == 0 or value_count > 1_000_000:
                    raise _ProtocolError("invalid prediction output count")
                values = {}
                length = None
                for _ in range(value_count):
                    name_size = decoder.u16()
                    if name_size == 0:
                        raise _ProtocolError("empty prediction output name")
                    name_bytes = decoder.raw(name_size)
                    try:
                        name = bytes(name_bytes).decode("utf-8")
                    except UnicodeDecodeError:
                        raise _ProtocolError("invalid UTF-8 prediction output name") from None
                    if name in values:
                        raise _ProtocolError(f"duplicate prediction output {name!r}")
                    array_len = decoder.u32()
                    if length is None:
                        length = array_len
                    elif array_len != length:
                        raise _ProtocolError("prediction output lengths differ")
                    array = decoder.doubles(array_len)
                    values[name] = array
                    vectors += 1
                    points += array_len
                if axis is not None and axis.shape[0] != length:
                    raise _ProtocolError("prediction axis and output lengths differ")
                for required in tuple(self._spec.calls[call_index].outputs):
                    if required not in values:
                        raise _ProtocolError(
                            f"worker omitted required prediction output {required!r}"
                        )
                call_result[table_id] = {"axis": axis, "values": values}
            results.append(call_result)
        return results, axes, vectors, points

    def _decode_single_response(self, payload):
        if len(payload) < _F64.size:
            raise _ProtocolError("truncated prediction response")
        worker_seconds = _F64.unpack_from(payload, 0)[0]
        if not math.isfinite(worker_seconds) or worker_seconds < 0.0:
            raise _ProtocolError("invalid worker timing value")
        decoder = _ResultDecoder(payload, _F64.size)
        results, axes, vectors, points = self._decode_result_set(decoder)
        if decoder.pos != decoder.length:
            raise _ProtocolError("trailing bytes in prediction response")
        return results, worker_seconds, axes, vectors, points

    def _decode_batch_response(self, payload, expected_count):
        if len(payload) < _F64.size + _U32.size:
            raise _ProtocolError("truncated batch prediction response")
        worker_seconds = _F64.unpack_from(payload, 0)[0]
        count = _U32.unpack_from(payload, _F64.size)[0]
        if not math.isfinite(worker_seconds) or worker_seconds < 0.0 or count != expected_count:
            raise _ProtocolError("invalid batch prediction response header")
        decoder = _ResultDecoder(payload, _F64.size + _U32.size)
        batches = []
        axes = vectors = points = 0
        for _ in range(count):
            results, a, v, p = self._decode_result_set(decoder)
            batches.append(results)
            axes += a
            vectors += v
            points += p
        if decoder.pos != decoder.length:
            raise _ProtocolError("trailing bytes in batch prediction response")
        return batches, worker_seconds, axes, vectors, points

    def _decode_recoverable_batch_response(self, payload, expected_count):
        if len(payload) < _F64.size + _U32.size:
            raise _ProtocolError("truncated recoverable batch prediction response")
        worker_seconds = _F64.unpack_from(payload, 0)[0]
        count = _U32.unpack_from(payload, _F64.size)[0]
        if not math.isfinite(worker_seconds) or worker_seconds < 0.0 or count != expected_count:
            raise _ProtocolError("invalid recoverable batch prediction response header")
        decoder = _ResultDecoder(payload, _F64.size + _U32.size)
        items = []
        first_invalid = None
        invalid_count = 0
        axes = vectors = points = 0
        for _ in range(count):
            status = decoder.u8()
            if status == 0:
                results, a, v, p = self._decode_result_set(decoder)
                items.append(results)
                axes += a
                vectors += v
                points += p
                continue
            if status != 1:
                raise _ProtocolError(f"invalid batch prediction item status {status}")
            size = decoder.u32()
            if size == 0 or size > _MAX_FRAME:
                raise _ProtocolError("invalid batch prediction error payload size")
            raw = decoder.raw(size)
            try:
                info = json.loads(bytes(raw).decode("utf-8"))
            except (UnicodeDecodeError, ValueError, RecursionError):
                raise _ProtocolError("invalid batch prediction error JSON") from None
            if not isinstance(info, dict):
                raise _ProtocolError("batch prediction error frame must be a JSON object")
            issue = self._worker_diagnostic(info)
            if not getattr(issue, "recoverable_prediction", False):
                raise _ProtocolError("batch prediction item error is not recoverable")
            items.append(issue)
            invalid_count += 1
            if first_invalid is None:
                first_invalid = issue
        if decoder.pos != decoder.length:
            raise _ProtocolError("trailing bytes in recoverable batch prediction response")
        return items, invalid_count, first_invalid, worker_seconds, axes, vectors, points

    def evaluate(self, parameters, *, step_scale=1.0):
        """Evaluate one parameter mapping and return owned NumPy prediction arrays."""
        started = perf_counter()
        self._ensure_usable()
        values = self._validate_parameters(parameters)
        scale = self._validate_step_scale(step_scale)
        with self._io_lock:
            self._ensure_usable()
            try:
                request = _request_single(values, scale, self._span)
                self._stats["requests"] += 1
                self._stats["worker_requests"] += 1
                self._stats["candidates"] += 1
                deadline = perf_counter() + self._evaluate_timeout
                self._send(request)
                opcode, payload = self._receive(
                    deadline=deadline, timeout_phase="evaluate"
                )
                if opcode == OP_ERROR:
                    self._raise_worker_error(payload)
                if opcode != OP_RESULT:
                    self._broken = True
                    raise _diagnostic(self._span, "python_protocol",
                                      f"unexpected prediction response opcode {opcode}")
                decode_started = perf_counter()
                try:
                    results, worker_seconds, axes, vectors, points = \
                        self._decode_single_response(payload)
                except _ProtocolError as exc:
                    self._broken = True
                    raise _diagnostic(self._span, "python_protocol", str(exc)) from exc
                self._stats["decode_seconds"] += perf_counter() - decode_started
                self._stats["worker_seconds"] += worker_seconds
                self._stats["output_axes"] += axes
                self._stats["output_vectors"] += vectors
                self._stats["output_points"] += points
                elapsed = perf_counter() - started
                self._stats["last_seconds"] = elapsed
                # Keep full counters and the final aggregate. Avoid filling the
                # workbench log with several messages per population member.
                if self._stats["requests"] <= 3 or self._stats["requests"] % 1024 == 0:
                    log.debug(
                        "prediction evaluate request=%d elapsed=%.6fs worker=%.6fs vectors=%d points=%d",
                        self._stats["requests"], elapsed, worker_seconds, vectors, points,
                    )
                return results
            finally:
                elapsed = perf_counter() - started
                self._stats["evaluate_seconds"] += elapsed
                self._stats["last_seconds"] = elapsed

    def evaluate_batch(self, parameters_batch, *, step_scale=1.0, allow_invalid=False):
        """Preserve input order.

        With ``allow_invalid=True``, recoverable numeric failures are returned
        at their original positions as E055 Diagnostic instances. Valid items
        are evaluated once, and non-recoverable failures still raise.
        """
        started = perf_counter()
        self._ensure_usable()
        recover = bool(allow_invalid)
        if isinstance(parameters_batch, (str, bytes, Mapping)):
            raise _diagnostic(self._span, "python_parameter",
                              "evaluate_batch expects a list of parameter mappings")
        try:
            batch = list(parameters_batch)
        except TypeError:
            raise _diagnostic(self._span, "python_parameter",
                              "evaluate_batch expects a list of parameter mappings") from None
        if not batch:
            return []
        rows = [self._validate_parameters(item) for item in batch]
        width = self._batch_chunk
        if self._array_fields:
            largest = max(sum(4 + (v.nbytes + v.ndim * 4 if isinstance(v, np.ndarray) else 8)
                              for v in row) for row in rows)
            width = min(width, max(1, (_MAX_FRAME - 13) // largest))
        scale = self._validate_step_scale(step_scale)
        all_results = []
        total_worker_seconds = 0.0
        invalid_count = 0
        first_invalid = None
        with self._io_lock:
            self._ensure_usable()
            try:
                self._stats["batch_requests"] += 1
                self._stats["candidates"] += len(rows)
                for offset in range(0, len(rows), width):
                    chunk = rows[offset:offset + width]
                    request = _request_batch(
                        chunk, scale, self._span, first=offset == 0, recover=recover
                    )
                    self._stats["worker_requests"] += 1
                    deadline = perf_counter() + self._evaluate_timeout
                    self._send(request)
                    opcode, payload = self._receive(
                        deadline=deadline, timeout_phase="batch"
                    )
                    if opcode == OP_ERROR:
                        self._raise_worker_error(payload)
                    expected = OP_BATCH_RECOVER_RESULT if recover else OP_BATCH_RESULT
                    if opcode != expected:
                        self._broken = True
                        raise _diagnostic(self._span, "python_protocol",
                                          f"unexpected batch response opcode {opcode}")
                    decode_started = perf_counter()
                    try:
                        if recover:
                            chunk_results, chunk_invalid, chunk_first, \
                                worker_seconds, axes, vectors, points = \
                                self._decode_recoverable_batch_response(payload, len(chunk))
                            invalid_count += chunk_invalid
                            if first_invalid is None:
                                first_invalid = chunk_first
                        else:
                            chunk_results, worker_seconds, axes, vectors, points = \
                                self._decode_batch_response(payload, len(chunk))
                    except _ProtocolError as exc:
                        self._broken = True
                        raise _diagnostic(self._span, "python_protocol", str(exc)) from exc
                    self._stats["decode_seconds"] += perf_counter() - decode_started
                    self._stats["worker_seconds"] += worker_seconds
                    self._stats["output_axes"] += axes
                    self._stats["output_vectors"] += vectors
                    self._stats["output_points"] += points
                    total_worker_seconds += worker_seconds
                    all_results.extend(chunk_results)
                elapsed = perf_counter() - started
                self._stats["last_seconds"] = elapsed
                if invalid_count:
                    self._record_recoverable(
                        invalid_count,
                        "prediction evaluate_batch recoverable invalid=%d candidates=%d "
                        "first_detail=%s",
                        invalid_count, len(rows), first_invalid.detail[:240],
                    )
                log.debug(
                    "prediction evaluate_batch candidates=%d requests=%d elapsed=%.6fs "
                    "worker=%.6fs invalid=%d",
                    len(rows), (len(rows) + width - 1) // width,
                    elapsed, total_worker_seconds, invalid_count,
                )
                return all_results
            finally:
                elapsed = perf_counter() - started
                self._stats["batch_seconds"] += elapsed
                self._stats["last_seconds"] = elapsed

    def loss(self, observed, predicted, weights) -> float:
        """Score the aligned and masked vectors in caller order in this session's worker."""
        self._ensure_usable()
        if not self._spec.loss_entry:
            raise _diagnostic(self._span, "python_loss", "no Python loss is declared")
        started = perf_counter()
        try:
            arrays = [_column_array(value, label) for value, label in (
                (observed, "observed"), (predicted, "predicted"), (weights, "weights"))]
        except OverflowError as exc:
            raise _diagnostic(
                self._span, "python_loss", str(exc), stage="loss", recoverable=True
            ) from exc
        except (TypeError, ValueError) as exc:
            raise _diagnostic(self._span, "python_loss", str(exc), stage="loss") from exc
        if not arrays[0].size or len({a.size for a in arrays}) != 1:
            raise _diagnostic(
                self._span, "python_loss",
                "loss vectors must be non-empty and have the same length", stage="loss",
            )
        if sum(a.nbytes for a in arrays) > _MAX_FRAME:
            raise _diagnostic(self._span, "python_loss", "loss request too large", stage="loss")
        if not all(np.isfinite(a).all() for a in arrays):
            raise _diagnostic(
                self._span, "python_loss", "loss vectors must be finite after masking",
                stage="loss", recoverable=True,
            )
        request = _frame_bytes(OP_LOSS, b"".join(memoryview(a).cast("B") for a in arrays))
        with self._io_lock:
            self._ensure_usable()
            self._stats["loss_requests"] += 1
            self._stats["worker_requests"] += 1
            try:
                deadline = perf_counter() + self._evaluate_timeout
                self._send(request)
                opcode, payload = self._receive(deadline=deadline, timeout_phase="loss")
                if opcode == OP_ERROR:
                    self._raise_worker_error(payload)
                if opcode != OP_LOSS_RESULT or len(payload) != 2 * _F64.size:
                    self._broken = True
                    raise _diagnostic(self._span, "python_protocol", "invalid loss response")
                seconds, score = struct.unpack("<dd", payload)
                if not all(math.isfinite(v) and v >= 0 for v in (seconds, score)):
                    self._broken = True
                    raise _diagnostic(self._span, "python_protocol", "invalid loss result")
                self._stats["worker_seconds"] += seconds
                if self._stats["loss_requests"] <= 3 or self._stats["loss_requests"] % 1024 == 0:
                    log.debug("prediction loss points=%d worker=%.6fs", arrays[0].size, seconds)
                return score
            finally:
                self._stats["last_seconds"] = perf_counter() - started
                self._stats["loss_seconds"] += self._stats["last_seconds"]

    def _terminate_process(self):
        proc = self._proc
        job = self._job
        if proc is None:
            return
        if proc.poll() is None:
            try:
                if job is not None:
                    job.stop()
                elif os.name == "nt":
                    proc.kill()
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError, OSError):
                        proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=2.0)
                except (OSError, subprocess.TimeoutExpired):
                    pass

    def _join_threads(self):
        for thread in (self._stdout_thread, self._stderr_thread):
            if thread is not None and thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=2.0)

    def _close_job(self):
        job, self._job = self._job, None
        if job is not None:
            try:
                job.close()
            except Exception:
                pass

    def _cleanup_resources(self):
        self._terminate_process()
        self._close_job()
        proc, self._proc = self._proc, None
        for stream_name in ("stdin", "stdout", "stderr"):
            if proc is None:
                break
            stream = getattr(proc, stream_name, None)
            if stream is not None:
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass
        self._join_threads()
        temp, self._temp = self._temp, None
        if temp is not None:
            try:
                temp.cleanup()
            except OSError:
                pass

    def _cleanup_failed_start(self):
        self._cleanup_resources()
        with self._state_lock:
            self._closed = True
        self._stats["closed"] = True

    def close(self):
        """Stop the worker, release the job object and remove session files."""
        with self._state_lock:
            if self._closed:
                return
            self._closed = True
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
        self._cleanup_resources()
        self._stats["closed"] = True
        log.info(
            "prediction session closed requests=%d batch=%d candidates=%d "
            "worker_requests=%d vectors=%d points=%d worker=%.4fs total=%.4fs "
            "loss=%d debug_stops=%d pages=%d paused=%.4fs",
            self._stats["requests"], self._stats["batch_requests"],
            self._stats["candidates"], self._stats["worker_requests"],
            self._stats["output_vectors"], self._stats["output_points"],
            self._stats["worker_seconds"], perf_counter() - self._started,
            self._stats["loss_requests"], self._stats["debug_stops"], self._stats["debug_pages"],
            self._stats["debug_paused_seconds"],
        )

    @property
    def stats(self):
        """Return a snapshot of runtime timing and data-transfer counters."""
        snapshot = dict(self._stats)
        snapshot["total_seconds"] = perf_counter() - self._started
        snapshot["closed"] = bool(self._closed)
        snapshot["broken"] = bool(self._broken)
        return snapshot

    def __enter__(self):
        self._ensure_usable()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def __del__(self):
        try:
            if not getattr(self, "_closed", True):
                self.close()
        except Exception:
            pass


__all__ = ["PredictionSession"]
