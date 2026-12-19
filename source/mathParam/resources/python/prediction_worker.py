"""Standalone prediction worker executed by the verified user Python runtime.

This file is run as a script in an isolated interpreter.  It must not import
the application package: all input columns arrive through one read-only
memory-mapped file, and only compact binary values cross the control pipes.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from hashlib import sha256
import importlib.util
import inspect
import json
import math
import mmap
import numbers
import operator
from pathlib import Path
import struct
import sys
import time
import traceback
import types

import numpy as np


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

MAX_FRAME = 128 * 1024 * 1024
_HEADER = struct.Struct("<BI")
_U16 = struct.Struct("<H")
_U32 = struct.Struct("<I")
_I32 = struct.Struct("<i")
_F64 = struct.Struct("<d")
_BYTE = struct.Struct("<B")
_RESERVED_MODULES = frozenset(
    getattr(sys, "stdlib_module_names", ()) | set(sys.builtin_module_names)
    | {"mp", "numpy", "scipy", "pip", "packaging", "sitecustomize", "usercustomize"}
)

_PROTOCOL_IN = None
_PROTOCOL_OUT = None


class _PredictionFailure(Exception):
    def __init__(
        self,
        detail,
        message,
        *,
        stage,
        source=None,
        call=None,
        table=None,
        error_type=None,
        traceback_text="",
        recoverable=False,
    ):
        super().__init__(detail, message)
        self.detail = str(detail)
        self.message = _one_line(message)
        self.stage = str(stage)
        self.source = source
        self.call = call
        self.table = table
        self.error_type = error_type
        self.traceback_text = traceback_text[-16000:]
        self.frames = []
        self.recoverable = bool(recoverable)

    def payload(self):
        return json.dumps(
            {
                "detail": self.detail,
                "message": self.message[:4000],
                "stage": self.stage,
                "source": self.source,
                "call": self.call,
                "table": self.table,
                "type": self.error_type or "PredictionError",
                "traceback": self.traceback_text,
                "frames": self.frames,
                "recoverable": self.recoverable,
            },
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")


def _one_line(value):
    text = str(value).replace("\r", " ").replace("\n", " ").strip()
    return text[:4000]


def _is_standard_math_domain_error(exc):
    """Recognize CPython math domain errors without accepting arbitrary ValueErrors."""
    if type(exc) is not ValueError or exc.args != ("math domain error",):
        return False
    traceback = exc.__traceback__
    if traceback is None:
        return False
    while traceback.tb_next is not None:
        traceback = traceback.tb_next
    import dis
    instruction = next(
        (item for item in dis.get_instructions(traceback.tb_frame.f_code)
         if item.offset == traceback.tb_lasti),
        None,
    )
    return instruction is not None and instruction.opname not in ("RAISE_VARARGS", "RERAISE")


def _is_recoverable_numeric_exception(exc):
    return isinstance(exc, (OverflowError, ZeroDivisionError, FloatingPointError)) \
        or _is_standard_math_domain_error(exc)


def _failure_from_exception(
    exc,
    *,
    stage,
    detail,
    source=None,
    call=None,
    table=None,
    allow_numeric=False,
    recoverable=False,
):
    error = _PredictionFailure(
        detail,
        str(exc),
        stage=stage,
        source=source,
        call=call,
        table=table,
        error_type=type(exc).__name__,
        traceback_text=traceback.format_exc(limit=24),
        recoverable=recoverable or (allow_numeric and _is_recoverable_numeric_exception(exc)),
    )
    error.frames = [(f.filename, f.lineno, f.colno) for f in traceback.extract_tb(exc.__traceback__, limit=-24)]
    return error


def _write_all(stream, data):
    view = memoryview(data)
    while view:
        written = stream.write(view)
        if written is None:
            return
        if written <= 0:
            raise BrokenPipeError("prediction protocol pipe closed")
        view = view[written:]


def _write_frame(opcode, payload):
    if len(payload) > MAX_FRAME:
        raise _PredictionFailure(
            "python_output_limit",
            f"prediction response exceeds {MAX_FRAME} bytes",
            stage="output",
        )
    stream = _PROTOCOL_OUT
    _write_all(stream, _HEADER.pack(opcode, len(payload)))
    if payload:
        _write_all(stream, payload)
    stream.flush()


def _read_exact(stream, size):
    chunks = []
    remaining = size
    while remaining:
        chunk = stream.read(remaining)
        if not chunk:
            if remaining == size:
                return None
            raise EOFError("truncated prediction protocol frame")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _read_frame(stream):
    header = _read_exact(stream, _HEADER.size)
    if header is None:
        return None
    opcode, size = _HEADER.unpack(header)
    if size > MAX_FRAME:
        raise ValueError("prediction request frame is too large")
    payload = _read_exact(stream, size)
    if payload is None:
        raise EOFError("truncated prediction protocol frame")
    return opcode, payload


def _as_real(value, *, detail, label):
    if isinstance(value, (bool, np.bool_, complex, np.complexfloating)):
        raise _PredictionFailure(
            detail, f"{label} must contain real numbers without booleans", stage="output"
        )
    if not isinstance(value, numbers.Real):
        raise _PredictionFailure(detail, f"{label} must be a real number", stage="output")
    try:
        number = float(value)
    except OverflowError:
        raise _PredictionFailure(
            detail, f"{label} is outside binary64 range", stage="output", recoverable=True
        ) from None
    except (TypeError, ValueError):
        raise _PredictionFailure(detail, f"{label} is outside binary64 range", stage="output") from None
    if not math.isfinite(number):
        raise _PredictionFailure(
            detail, f"{label} must be finite", stage="output", recoverable=True
        )
    return number


def _real_vector(value, *, label, detail="python_output", allow_empty=True, finite=False):
    if isinstance(value, (str, bytes, bytearray, Mapping, bool, np.bool_)):
        raise _PredictionFailure(detail, f"{label} must be a one-dimensional numeric vector", stage="output")
    try:
        raw = np.asarray(value)
    except OverflowError:
        raise _PredictionFailure(
            detail, f"{label} must be a one-dimensional numeric vector", stage="output",
            recoverable=True,
        ) from None
    except (TypeError, ValueError):
        raise _PredictionFailure(
            detail, f"{label} must be a one-dimensional numeric vector", stage="output"
        ) from None
    if raw.ndim != 1:
        raise _PredictionFailure(
            detail,
            f"{label} must be one-dimensional, got shape {list(raw.shape)}",
            stage="output",
        )
    if raw.dtype.kind in "bcSUV":
        raise _PredictionFailure(
            detail, f"{label} must use real numeric values", stage="output"
        )
    if raw.dtype.kind in "iuf":
        array = np.ascontiguousarray(raw, dtype="<f8")
    elif raw.dtype.kind == "O":
        for item in raw:
            if isinstance(item, (bool, np.bool_, complex, np.complexfloating)):
                raise _PredictionFailure(
                    detail, f"{label} must use real numeric values", stage="output"
                )
            if item is not None and not isinstance(item, numbers.Real):
                raise _PredictionFailure(
                    detail, f"{label} must use real numeric values", stage="output"
                )
        try:
            array = np.ascontiguousarray(raw.astype(np.float64), dtype="<f8")
        except OverflowError:
            raise _PredictionFailure(
                detail, f"{label} could not be converted to binary64", stage="output",
                recoverable=True,
            ) from None
        except (TypeError, ValueError):
            raise _PredictionFailure(
                detail, f"{label} could not be converted to binary64", stage="output"
            ) from None
    else:
        raise _PredictionFailure(
            detail, f"{label} must use real numeric values", stage="output"
        )
    if not allow_empty and array.size == 0:
        raise _PredictionFailure(detail, f"{label} must not be empty", stage="output")
    if finite and not np.isfinite(array).all():
        raise _PredictionFailure(
            detail, f"{label} must contain only finite values", stage="output", recoverable=True
        )
    return array


def _axis_vector(value, *, label="axis"):
    array = _real_vector(
        value,
        label=label,
        detail="python_axis",
        allow_empty=False,
        finite=True,
    )
    if array.size > 1:
        with np.errstate(over="ignore", invalid="ignore"):
            delta = np.diff(array)
        finite_delta = np.isfinite(delta).all()
        if not finite_delta or not (delta > 0.0).all():
            raise _PredictionFailure(
                "python_axis",
                f"{label} must be strictly increasing",
                stage="output",
                recoverable=not finite_delta,
            )
    return array


class _ReadOnlyTable(Mapping):
    """Read-only column mapping and row-sliceable table handle."""

    __slots__ = ("_id", "_name", "_meta", "_columns", "_row_numbers", "_positions", "_fit_mask")

    def __init__(self, table_id, name, meta, columns, row_numbers, positions, fit_mask=None):
        object.__setattr__(self, "_id", int(table_id))
        object.__setattr__(self, "_name", str(name))
        object.__setattr__(self, "_meta", types.MappingProxyType({
            k: tuple(v) if isinstance(v, list) else v for k, v in dict(meta).items()
        }))
        object.__setattr__(self, "_columns", types.MappingProxyType(dict(columns)))
        object.__setattr__(self, "_row_numbers", row_numbers)
        object.__setattr__(self, "_positions", positions)
        object.__setattr__(self, "_fit_mask", types.MappingProxyType(dict(fit_mask or {})))

    @property
    def fit_mask(self):
        """Response to row membership in the observation vector passed to loss."""
        return self._fit_mask

    def __setattr__(self, name, value):
        raise AttributeError("prediction table objects are read-only")

    @property
    def id(self):
        return self._id

    @property
    def name(self):
        return self._name

    @property
    def meta(self):
        return self._meta

    @property
    def columns(self):
        return self._columns

    @property
    def row_numbers(self):
        return self._row_numbers

    def __len__(self):
        return len(self._columns)

    def __iter__(self):
        return iter(self._columns)

    def __getitem__(self, key):
        if isinstance(key, str):
            return self._columns[key]
        if isinstance(key, slice):
            return _ReadOnlyTable(
                self._id, self._name, self._meta,
                {name: column[key] for name, column in self._columns.items()},
                self._row_numbers[key], self._positions[key],
                {name: mask[key] for name, mask in self._fit_mask.items()},
            )
        raise TypeError("table indices must be a column name or a row slice")

    def __repr__(self):
        return f"<PythonTable id={self._id} name={self._name!r} rows={len(self._row_numbers)}>"


class _TableDirectory(Mapping):
    """Ordered directory with 1-based table ids, names and table iteration."""

    __slots__ = ("_tables", "_by_id", "_by_name", "_ids")

    def __init__(self, tables, ids):
        ordered = tuple(tables[table_id] for table_id in ids)
        by_id = {table.id: table for table in ordered}
        names = {}
        for table in ordered:
            if table.name:
                names.setdefault(table.name, []).append(table)
        object.__setattr__(self, "_tables", ordered)
        object.__setattr__(self, "_by_id", by_id)
        object.__setattr__(self, "_by_name", {key: tuple(value) for key, value in names.items()})
        object.__setattr__(self, "_ids", tuple(table.id for table in ordered))

    def __setattr__(self, name, value):
        raise AttributeError("prediction table directories are read-only")

    def __len__(self):
        return len(self._tables)

    def __iter__(self):
        return iter(self._tables)

    def __getitem__(self, key):
        if isinstance(key, str):
            matches = self._by_name.get(key, ())
            if len(matches) == 1:
                return matches[0]
            raise KeyError(key)
        if isinstance(key, slice):
            return self._tables[key]
        if isinstance(key, (bool, np.bool_)):
            raise KeyError(key)
        try:
            table_id = operator.index(key)
        except TypeError:
            raise KeyError(key) from None
        try:
            return self._by_id[table_id]
        except KeyError:
            raise KeyError(key) from None

    def keys(self):
        return self._ids

    def values(self):
        return self._tables

    def items(self):
        return tuple((table.id, table) for table in self._tables)

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    def __contains__(self, key):
        if isinstance(key, _ReadOnlyTable):
            return key.id in self._by_id and self._by_id[key.id] is key
        if isinstance(key, str):
            return len(self._by_name.get(key, ())) == 1
        if isinstance(key, (bool, np.bool_)):
            return False
        try:
            return operator.index(key) in self._by_id
        except TypeError:
            return False

    def __repr__(self):
        return f"<PythonTableDirectory ids={self._ids}>"


class _MappedInput:
    def __init__(self, path, size):
        self._file = None
        self._map = None
        if size:
            self._file = open(path, "rb")
            self._map = mmap.mmap(self._file.fileno(), size, access=mmap.ACCESS_READ)

    def array(self, offset, count, dtype):
        if count == 0 or self._map is None:
            return np.frombuffer(b"", dtype=dtype)
        result = np.frombuffer(self._map, dtype=dtype, count=int(count), offset=int(offset))
        result.flags.writeable = False
        return result


def _call_signature(fn):
    try:
        return inspect.signature(fn)
    except (TypeError, ValueError):
        return None


def _accepts_keyword(fn, name, *, keyword_only=False):
    signature = _call_signature(fn)
    if signature is None:
        return False
    parameter = signature.parameters.get(name)
    if parameter is None:
        return False
    if keyword_only:
        return parameter.kind is inspect.Parameter.KEYWORD_ONLY
    return parameter.kind in (
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        inspect.Parameter.KEYWORD_ONLY,
    )


def _constant_value(value):
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    if isinstance(value, list):
        array = np.asarray(value, dtype="<f8")
        return np.frombuffer(array.tobytes(), dtype="<f8").reshape(array.shape)
    raise _PredictionFailure(
        "python_constant",
        "constant argument must be a real number or a one-dimensional vector",
        stage="call",
    )


def _filtered_by_model_range(table, start, stop):
    if start < 1:
        raise _PredictionFailure(
            "python_slice",
            f"table {table.id} slice start must be at least 1",
            stage="call",
            table=table.id,
        )
    if stop is not None and stop < start:
        raise _PredictionFailure(
            "python_slice",
            f"table {table.id} slice stop precedes start",
            stage="call",
            table=table.id,
        )
    positions = table._positions
    first = positions.searchsorted(start)
    last = len(positions) if stop is None else positions.searchsorted(stop, side="right")
    if first >= last:
        end = "" if stop is None else str(stop)
        raise _PredictionFailure(
            "python_slice",
            f"table {table.id} slice {start}:{end} selects no rows",
            stage="call",
            table=table.id,
        )
    return table[first:last]


class _LoadedModule:
    __slots__ = (
        "index",
        "source_index",
        "names",
        "is_entry",
        "module_names",
        "filename",
        "module",
        "compiled",
        "executed",
        "executing",
        "context",
        "fixed_axes",
        "prepare_callable",
        "breakable",
    )

    def __init__(self, index, source_index, filename, module, compiled, *,
                 is_entry=False, module_names=()):
        self.index = index
        self.source_index = source_index
        self.names = set()
        self.is_entry = bool(is_entry)
        self.module_names = set(module_names)
        self.filename = filename
        self.module = module
        self.compiled = compiled
        self.executed = False
        self.executing = False
        self.context = None
        self.fixed_axes = {}
        self.prepare_callable = None
        self.breakable = None

    def execute(self):
        """Execute the frozen module at most once, when an entry or import needs it."""
        if self.executed or self.executing:
            return
        self.executing = True
        try:
            exec(self.compiled, self.module.__dict__)
        except BaseException:
            self.executing = False
            raise
        self.executing = False
        self.executed = True


class _FrozenLoader:
    """Resolve one statically frozen sibling module without filesystem lookup."""

    def __init__(self, loaded):
        self.loaded = loaded

    def create_module(self, spec):
        return self.loaded.module

    def exec_module(self, module):
        self.loaded.execute()


class _FrozenFinder:
    """Expose only modules that were explicitly scanned and frozen by the host."""

    def __init__(self, loaded_modules):
        self.modules = {}
        for loaded in loaded_modules:
            for name in loaded.module_names:
                self.modules[name] = loaded

    def find_spec(self, fullname, path=None, target=None):
        if path is not None:
            return None
        loaded = self.modules.get(fullname)
        if loaded is None:
            return None
        loader = _FrozenLoader(loaded)
        return importlib.util.spec_from_loader(
            fullname, loader, origin=loaded.filename, is_package=False,
        )


class _CompiledArg:
    __slots__ = (
        "kind",
        "name",
        "value",
        "table_id",
        "start",
        "stop",
        "parameter_index",
        "static_value",
    )

    def __init__(self, raw, parameter_index, tables, call_table_ids):
        self.kind = raw["kind"]
        self.name = raw.get("name", "")
        self.value = raw.get("value")
        self.table_id = int(raw.get("table_id", 0) or 0)
        self.start = int(raw.get("start", 1) or 1)
        self.stop = raw.get("stop")
        self.parameter_index = parameter_index
        self.static_value = None
        if self.kind == "constant":
            self.static_value = _constant_value(self.value)
        elif self.kind == "tables":
            self.static_value = _TableDirectory(tables, call_table_ids)
        elif self.kind == "table" and self.table_id:
            self.static_value = tables[self.table_id]
        elif self.kind == "slice" and self.table_id:
            sliced = _filtered_by_model_range(tables[self.table_id], self.start, self.stop)
            self.static_value = sliced[self.name] if self.name else sliced
        elif self.kind == "column" and self.table_id:
            self.static_value = tables[self.table_id][self.name]

    def bind(self, params, current_table):
        if self.kind in ("constant", "tables") or (
            self.kind in ("tables", "table", "slice", "column") and self.table_id
        ):
            return self.static_value
        if self.kind == "parameter":
            value = params[self.parameter_index]
            return value if isinstance(value, np.ndarray) else float(value)
        if self.kind == "table":
            if current_table is None:
                raise _PredictionFailure(
                    "python_arg", "table argument has no bound current table", stage="call"
                )
            return current_table
        if self.kind == "column":
            if current_table is None:
                raise _PredictionFailure(
                    "python_arg", "column argument has no bound current table", stage="call"
                )
            return current_table[self.name]
        if self.kind == "slice":
            if current_table is None:
                raise _PredictionFailure(
                    "python_arg", "table slice argument has no bound current table", stage="call"
                )
            sliced = _filtered_by_model_range(current_table, self.start, self.stop)
            return sliced[self.name] if self.name else sliced
        raise _PredictionFailure(
            "python_arg", f"unsupported prediction argument kind {self.kind!r}", stage="call"
        )


class _CompiledCall:
    __slots__ = (
        "index",
        "name",
        "outputs",
        "table_ids",
        "axis",
        "args",
        "entry",
        "module",
        "directory_mode",
        "supports_context",
        "supports_step_scale",
    )

    def __init__(self, index, raw, parameter_indices, tables):
        self.index = index
        self.name = raw["name"]
        self.outputs = tuple(raw["outputs"])
        self.table_ids = tuple(raw["table_ids"])
        self.axis = raw.get("axis", "") or ""
        self.directory_mode = any(arg.get("kind") == "tables" for arg in raw["args"])
        self.args = [
            _CompiledArg(arg, parameter_indices.get(arg.get("name")), tables, self.table_ids)
            for arg in raw["args"]
        ]
        self.entry = None
        self.module = None
        self.supports_context = False
        self.supports_step_scale = False

    def bind_entry(self, module, entry):
        self.module = module
        self.entry = entry
        self.supports_context = _accepts_keyword(entry, "context")
        self.supports_step_scale = _accepts_keyword(entry, "step_scale", keyword_only=True)


def _normalize_named_values(raw):
    if not isinstance(raw, Mapping) or not raw:
        raise _PredictionFailure(
            "python_output",
            "named prediction values must be a non-empty mapping",
            stage="output",
        )
    values = {}
    length = None
    for name, value in raw.items():
        if not isinstance(name, str) or not name:
            raise _PredictionFailure(
                "python_output", "prediction output names must be non-empty strings", stage="output"
            )
        array = _real_vector(value, label=f"prediction output {name!r}")
        if length is None:
            length = int(array.shape[0])
        elif int(array.shape[0]) != length:
            raise _PredictionFailure(
                "python_output",
                f"prediction output {name!r} has length {array.shape[0]}, expected {length}",
                stage="output",
            )
        values[name] = array
    return values, length


def _normalize_spaced(obj, values, length):
    has_start = "start" in obj
    has_step = "step" in obj
    if has_start != has_step:
        raise _PredictionFailure(
            "python_axis", "both start and step are required for an equally spaced axis", stage="output"
        )
    if length == 0:
        raise _PredictionFailure(
            "python_axis", "an equally spaced prediction axis must not be empty", stage="output"
        )
    start = _as_real(obj["start"], detail="python_axis", label="start")
    step = _as_real(obj["step"], detail="python_axis", label="step")
    if step <= 0.0:
        raise _PredictionFailure("python_axis", "step must be positive", stage="output")
    with np.errstate(over="ignore", invalid="ignore"):
        axis = start + np.arange(length, dtype=np.float64) * step
    if not np.isfinite(axis).all():
        raise _PredictionFailure(
            "python_axis", "generated axis contains non-finite values", stage="output",
            recoverable=True,
        )
    if length > 1:
        delta = np.diff(axis)
        finite_delta = np.isfinite(delta).all()
        if not finite_delta or not (delta > 0.0).all():
            raise _PredictionFailure(
                "python_axis", "generated axis must be strictly increasing", stage="output",
                recoverable=not finite_delta,
            )
    return np.ascontiguousarray(axis, dtype="<f8")


def _result_object_to_mapping(value):
    if isinstance(value, Mapping):
        return value, True
    if isinstance(value, (np.ndarray, list, tuple, str, bytes, bytearray)):
        return None, False
    raw_values = getattr(value, "values", None)
    if isinstance(raw_values, Mapping):
        obj = {"values": raw_values}
        for name in ("axis", "start", "step"):
            if hasattr(value, name):
                obj[name] = getattr(value, name)
        return obj, True
    return None, False


def _normalize_result(value, call, table, module):
    row_count = int(len(table.row_numbers))
    fixed_axis = (
        module.fixed_axes.get(table.id)
        if module is not None and call.axis
        else None
    )
    obj, is_mapping = _result_object_to_mapping(value)
    if not is_mapping:
        if len(call.outputs) != 1:
            raise _PredictionFailure(
                "python_output",
                "multiple outputs require a named mapping",
                stage="output",
                call=call.index,
                table=table.id,
            )
        array = _real_vector(
            value,
            label=f"prediction output {call.outputs[0]!r}",
            allow_empty=row_count == 0,
        )
        values = {call.outputs[0]: array}
        length = int(array.shape[0])
        if fixed_axis is not None:
            axis = fixed_axis
            if len(axis) != length:
                raise _PredictionFailure(
                    "python_output",
                    f"prediction output has length {length}, fixed axis has {len(axis)} nodes",
                    stage="output",
                    call=call.index,
                    table=table.id,
                )
        elif call.axis:
            raise _PredictionFailure(
                "python_axis",
                f"call aligns {call.axis!r} but returned no axis and no prepared fixed axis",
                stage="output",
                call=call.index,
                table=table.id,
            )
        else:
            axis = None
            if length != row_count:
                raise _PredictionFailure(
                    "python_output",
                    f"direct prediction has length {length}, expected {row_count}",
                    stage="output",
                    call=call.index,
                    table=table.id,
                )
        return {"axis": axis, "values": values}

    if "values" in obj:
        if "axis" in obj and ("start" in obj or "step" in obj):
            raise _PredictionFailure(
                "python_axis",
                "axis and start/step are mutually exclusive",
                stage="output",
                call=call.index,
                table=table.id,
            )
        values, length = _normalize_named_values(obj["values"])
        if "axis" in obj and obj["axis"] is not None:
            axis = _axis_vector(obj["axis"])
            if len(axis) != length:
                raise _PredictionFailure(
                    "python_output",
                    f"axis has {len(axis)} nodes, prediction has length {length}",
                    stage="output",
                    call=call.index,
                    table=table.id,
                )
        elif "start" in obj or "step" in obj:
            axis = _normalize_spaced(obj, values, length)
        elif fixed_axis is not None:
            axis = fixed_axis
            if len(axis) != length:
                raise _PredictionFailure(
                    "python_output",
                    f"prediction has length {length}, fixed axis has {len(axis)} nodes",
                    stage="output",
                    call=call.index,
                    table=table.id,
                )
        elif call.axis:
            raise _PredictionFailure(
                "python_axis",
                f"call aligns {call.axis!r} but returned no axis and no prepared fixed axis",
                stage="output",
                call=call.index,
                table=table.id,
            )
        else:
            axis = None
            if length != row_count:
                raise _PredictionFailure(
                    "python_output",
                    f"direct prediction has length {length}, expected {row_count}",
                    stage="output",
                    call=call.index,
                    table=table.id,
                )
    else:
        if any(key in obj for key in ("axis", "start", "step")) and not set(obj).issubset(call.outputs):
            raise _PredictionFailure(
                "python_output",
                "axis metadata requires a values mapping",
                stage="output",
                call=call.index,
                table=table.id,
            )
        values, length = _normalize_named_values(obj)
        if fixed_axis is not None:
            axis = fixed_axis
            if len(axis) != length:
                raise _PredictionFailure(
                    "python_output",
                    f"prediction has length {length}, fixed axis has {len(axis)} nodes",
                    stage="output",
                    call=call.index,
                    table=table.id,
                )
        elif call.axis:
            raise _PredictionFailure(
                "python_axis",
                f"call aligns {call.axis!r} but returned no axis and no prepared fixed axis",
                stage="output",
                call=call.index,
                table=table.id,
            )
        else:
            axis = None
            if length != row_count:
                raise _PredictionFailure(
                    "python_output",
                    f"direct prediction has length {length}, expected {row_count}",
                    stage="output",
                    call=call.index,
                    table=table.id,
                )

    missing = [name for name in call.outputs if name not in values]
    if missing:
        raise _PredictionFailure(
            "python_output",
            f"prediction result is missing declared output {missing[0]!r}",
            stage="output",
            call=call.index,
            table=table.id,
        )
    return {"axis": axis, "values": values}


def _extract_fixed_axes(context, tables):
    if not isinstance(context, Mapping) or "axes" not in context or context["axes"] is None:
        return {}
    raw = context["axes"]
    if not isinstance(raw, Mapping):
        raise _PredictionFailure(
            "python_axes", "prepare() axes must be a mapping of table id to vector", stage="prepare"
        )
    axes = {}
    for key, value in raw.items():
        if isinstance(key, (bool, np.bool_)):
            raise _PredictionFailure("python_axes", "prepared table id must be an integer", stage="prepare")
        try:
            table_id = operator.index(key)
        except TypeError:
            raise _PredictionFailure(
                "python_axes", "prepared table id must be an integer", stage="prepare"
            ) from None
        if table_id not in tables:
            raise _PredictionFailure(
                "python_axes",
                f"prepare() returned an axis for unknown table {table_id}",
                stage="prepare",
            )
        try:
            axis = _axis_vector(value, label=f"prepared axis for table {table_id}")
        except _PredictionFailure as exc:
            raise _PredictionFailure(
                "python_axes", exc.message, stage="prepare", table=table_id
            ) from None
        axis = np.ascontiguousarray(axis, dtype="<f8").copy()
        axis.flags.writeable = False
        axes[table_id] = axis
    return axes


def _encode_results(results):
    out = bytearray()
    out += _U32.pack(len(results))
    for call_result in results:
        out += _U32.pack(len(call_result))
        for table_id, record in call_result.items():
            axis = record["axis"]
            out += _I32.pack(int(table_id))
            out += _I32.pack(-1 if axis is None else int(len(axis)))
            if axis is not None:
                out += np.ascontiguousarray(axis, dtype="<f8").tobytes()
            values = record["values"]
            out += _U32.pack(len(values))
            for name, array in values.items():
                encoded = name.encode("utf-8")
                if not encoded or len(encoded) > 65535:
                    raise _PredictionFailure(
                        "python_output", "prediction output name is too long", stage="output"
                    )
                out += _U16.pack(len(encoded))
                out += encoded
                out += _U32.pack(int(len(array)))
                out += np.ascontiguousarray(array, dtype="<f8").tobytes()
    if len(out) > MAX_FRAME:
        raise _PredictionFailure(
            "python_output_limit",
            "prediction response exceeds the binary frame limit",
            stage="output",
        )
    return bytes(out)


# This optional kernel covers just the frozen, reviewed soil.py distributed with
# the examples. A changed module, additional source or debugger stays in Python.
_SOIL_CODE = "fd43fb4412d25a9a52e8a430d9e4481bdaa3d9e07a443a3c49ef408502beab75"
_SOIL_DLL = "1849a40a9affd1b8ab7064a05845a6250ff5acf88a6888b652311f07ece2f7c6"


def _soil_library():
    """Only the app resource next to this verified worker is eligible for loading."""
    import ctypes as ct
    import os
    import msvcrt

    path = Path(__file__).resolve().with_name("constitutive_x64.dll")
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 262144:
        return None
    # Pin the file against concurrent writes/deletion until LoadLibrary completes.
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = [ct.c_wchar_p, ct.c_ulong, ct.c_ulong, ct.c_void_p,
                          ct.c_ulong, ct.c_ulong, ct.c_void_p]
    open_file.restype = ct.c_void_p
    handle = open_file(str(path), 0x80000000, 1, None, 3, 0, None)
    if handle == ct.c_void_p(-1).value:
        return None
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle(ct.c_void_p(handle))
        raise
    with os.fdopen(fd, "rb") as stream:
        if sha256(stream.read(262145)).hexdigest() != _SOIL_DLL:
            return None
        # Do not search the current directory, model folder or user PATH for dependencies.
        return ct.CDLL(str(path), winmode=0x800)


def _bind_soil_curve(module, library):
    """Map the original model's immutable grid to the checked binary64 loop."""
    import ctypes as ct
    from functools import lru_cache

    real, integer, address = ct.c_double, ct.c_int, ct.c_void_p
    integrate = library.mp_curve_v1
    integrate.restype = integer
    integrate.argtypes = [integer, integer, address, integer, real, real, real, real, real, real,
                          integer, address, integer, address, integer, address, integer]
    reference = module.curve
    families = {"CSUH": 0, "UH": 1, "MCC": 2, "MC": 3, "EB": 4}
    paths = {"ISO": 0, "CD": 1, "CU": 2, "K0": 3, "CP": 4}

    @lru_cache(maxsize=64)
    def grid(path, peak, n):
        steps = np.array(module._steps(path, peak, n), dtype=np.float64)
        steps.setflags(write=False)
        # Retain the owning array for at least as long as the cached pointer.
        return steps, steps.ctypes.data

    def curve(model, par, path, p_iso, e_iso, p0, measured_e, b, peak, n):
        if (5 <= n <= 100000 and path in paths and model.split("-")[0] in families
                and (p_iso < p0 or measured_e is not None)):
            family = families[model.split("-")[0]]
            steps = grid(path, peak, n)
            pre = grid("ISO", peak, n) if p_iso < p0 else steps
            params = (real * len(par))(*par)
            buf = np.empty((6, n), dtype=np.float64)
            size = integrate(family, paths[path], params, len(par), p_iso, e_iso, p0,
                             0.0 if measured_e is None else measured_e, b, peak, n,
                             pre[1], pre[0].size, steps[1], steps[0].size,
                             buf.ctypes.data, buf.size)
            if 1 < size <= n:
                axial, q, p, ev, pore, void = buf[:, :size]
                return dict(axial=axial, q=q, sig1=q, p=p, ev=ev, pore=pore, voidr=void)
        # Reproduce the original physical/numerical diagnostic. No new FE is submitted.
        return reference(model, par, path, p_iso, e_iso, p0, measured_e, b, peak, n)

    module.curve = curve


def _select_curve_backend(modules, sources, debug):
    if (debug or sys.platform != "win32" or sys.maxsize <= 2**32 or
            len(modules) != 1 or len(sources) != 1 or sources[0].get("name") != "simulate"):
        return "python"
    # Check the actual frozen text. Do not select a kernel by filename or
    # by a caller-supplied digest, and never compile arbitrary user input.
    code = sources[0]["code"].replace("\r\n", "\n")
    if sha256(code.encode("utf8")).hexdigest() != _SOIL_CODE:
        return "python"
    try:
        library = _soil_library()
        if library is not None:
            _bind_soil_curve(modules[0].module, library)
            return "soil-x64-v1"
    except (OSError, AttributeError, ImportError):
        pass
    return "python-fallback"


def _load_mp(resource):
    """Load the pinned source before any user imports, ignoring sibling modules and bytecode."""
    path = Path(resource["path"])
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != resource["digest"]:
        raise _PredictionFailure("python_host", "mp package digest mismatch", stage="load")
    spec = importlib.util.spec_from_file_location("mp", path)
    package = importlib.util.module_from_spec(spec)
    sys.modules["mp"] = package
    exec(compile(raw.decode("utf-8"), str(path), "exec", dont_inherit=True), package.__dict__)
    return package


def _preview(value):
    """Bound debugger text and never ask arbitrary user objects for a repr."""
    if isinstance(value, np.generic) and value.dtype.kind in "biufc":
        value = value.item()
    if type(value) in (str, bytes):
        return repr(value[:160])[:200] + ("…" if len(value) > 160 else "")
    if type(value) is int and value.bit_length() > 512:
        return f"<int {value.bit_length()} bits>"
    if value is None or type(value) in (int, float, bool, complex):
        return repr(value)
    if type(value) is _ReadOnlyTable:
        return f"<table {value.id} {value.name[:80]!r}, {len(value.row_numbers)} rows>"
    if type(value) in (dict, types.MappingProxyType):
        keys = []
        for key, item in value.items():
            if len(keys) == 4:
                keys.append("…")
                break
            text = _preview(item) if type(item) in (int, str, bool, float) else type(item).__name__
            keys.append(f"{_preview(key)}: {text}")
        return ("{" + ", ".join(keys) + "}")[:220]
    return f"<{type(value).__name__[:100]}>"


def _array_item(array, index):
    if type(array) is np.ndarray:
        if array.dtype.kind in "SU" and array.itemsize > 4096:
            return f"<{array.dtype}>"
        return _preview(array.flat[index])
    return _preview(array[index])


class _Snapshot:
    """Keep expandable arrays in the interpreter only for the duration of one stop."""

    def __init__(self, frame, mp):
        self.variables = []
        self.arrays = {}
        locals_ = frame.f_locals
        for name, value in locals_.items():
            self._add(name, value, "local")
            if type(value) is _ReadOnlyTable:
                self._table(name, value)
        self._add("mp.current", mp.current, "mp")
        self._add("mp.table", mp.table, "mp")
        self._add("mp.question", mp.question, "mp")
        if mp.current is not None:
            self._table("mp.current", mp.current)
        for group in ("params", "given", "derived", "meta", "obs", "names"):
            mapping = getattr(mp, group)
            self._add("mp." + group, mapping, "mp")
            for key, value in mapping.items():
                if len(self.variables) >= 512:
                    break
                if group == "names":
                    if key.isidentifier() and key not in mp.__dict__:
                        self._add("mp." + key, value, "mp")
                else:
                    self._add(f"mp.{group}[{json.dumps(key, ensure_ascii=False)}]", value, "mp")
        for name, value in frame.f_globals.items():
            if not name.startswith("__"):
                self._add("module." + name if name in locals_ else name, value, "module")
        for table in mp.table:
            if len(self.variables) >= 512:
                break
            self._table(f"mp.table[{table.id}]", table)

    def _table(self, label, table):
        for key in ("id", "name", "meta", "row_numbers"):
            self._add(label + "." + key, getattr(table, key), "table")
        for key, column in table.columns.items():
            if len(self.variables) >= 512:
                break
            self._add(f"{label}[{json.dumps(key, ensure_ascii=False)}]", column, "table")

    def _add(self, name, value, scope):
        if len(self.variables) >= 512 or not isinstance(name, str):
            return
        item = {"name": name[:200], "scope": scope, "type": type(value).__name__[:80], "shape": ""}
        if isinstance(value, np.ndarray) or type(value) in (list, tuple):
            if isinstance(value, np.ndarray):
                value = np.ndarray.view(value, np.ndarray)
                total = value.size
                item["shape"] = str(value.shape)
                item["dtype"] = value.dtype.name[:80]
            else:
                total = len(value)
                item["shape"] = f"({total},)"
            key = len(self.arrays) + 1
            self.arrays[key] = value
            preview = [_array_item(value, i) for i in range(min(6, total))]
            if total > 6:
                preview.append("…")
            item.update(id=key, size=total, value=("[" + ", ".join(preview) + "]")[:240])
        else:
            item["value"] = _preview(value)
        self.variables.append(item)

    def page(self, command):
        _, key, offset, limit = command.split(":")
        key, offset, limit = int(key), int(offset), min(int(limit), 100)
        if key not in self.arrays or offset < 0 or limit < 1:
            raise ValueError("invalid debug page request")
        array = self.arrays[key]
        matrix = type(array) is np.ndarray
        total = array.size if matrix else len(array)
        items = []
        for i in range(offset, min(offset + limit, total)):
            coords = np.unravel_index(i, array.shape) if matrix else (i,)
            index = "[" + ", ".join(str(n) for n in coords) + "]"
            items.append({"index": index, "value": _array_item(array, i)})
        return dict(id=key, offset=offset, limit=limit, total=total, items=items)


def _breakable_lines(compiled, source):
    """Cache executable function lines from the exact build used by the worker."""
    # Module setup and class bodies run outside the traced entry. Walk their
    # constants too, to include functions, methods and closures they define.
    text = source.splitlines()
    lines = set()
    pending = [compiled]
    while pending:
        code = pending.pop()
        pending.extend(c for c in code.co_consts if type(c) is types.CodeType)
        if not code.co_flags & inspect.CO_OPTIMIZED:
            continue
        for _, _, line in code.co_lines():
            if not line or line in lines or line > len(text):
                continue
            statement = text[line - 1].lstrip()
            if not statement or statement.startswith(("#", "@", "def ", "async def ", "class ")):
                continue
            lines.add(line)
            if len(lines) > 4096:
                # The host can fall back to source inspection. Never send a
                # truncated set that would disable valid lines near the end.
                return None
    return sorted(lines)


class _Condition:
    """One active rule. Only debug sessions instantiate these objects."""

    def __init__(self, tree):
        self.tree = tree
        self.hits = 0
        self.nth = (tree[2][1] if tree[:2] == ["==", ["name", "hit"]]
                    and tree[2][0] == "literal" and type(tree[2][1]) is int else None)

    @staticmethod
    def _scalar(value):
        # Never dispatch a user-defined __bool__, arithmetic operator or repr.
        if issubclass(type(value), np.generic) and type(value) is value.dtype.type and value.dtype.kind in "biuf":
            value = value.item()
        kind = type(value)
        if (value is None or kind is bool or kind is float and math.isfinite(value)
                or kind is int and value.bit_length() <= 512 or kind is str and len(value) <= 4096):
            return value
        raise ValueError("not a debugger scalar")

    def matches(self, frame, table_id, operations):
        self.hits += 1
        if self.nth is not None:
            return self.hits == self.nth
        # Keep references to user data only for this visit. In particular,
        # a recursive closure over frame would leave a cycle on every miss.
        scope = (frame.f_locals, frame.f_globals, table_id, operations)
        return bool(self._read(self.tree, scope))

    def _read(self, node, scope):
        local, module, table_id, operations = scope
        op = node[0]
        if op == "literal":
            return node[1]
        if op == "name":
            name = node[1]
            if name == "hit":
                return self.hits
            if name == "table_id":
                return table_id
            return self._scalar(local[name] if name in local else module[name])
        left = self._read(node[1], scope)
        if op in ("and", "or"):
            for child in node[2:]:
                if bool(left) == (op == "or"):
                    break
                left = self._read(child, scope)
            return left
        if op == "not":
            return not left
        if len(node) == 2:
            return self._scalar(operations[op](left))
        right = self._read(node[2], scope)
        if op in ("+", "-", "*", "/", "//", "%") and (type(left) is str or type(right) is str):
            raise ValueError("numeric operands required")
        return self._scalar(operations[op](left, right))


class _Debugger:
    """Track only frames belonging to the frozen modules, never the runtime or libraries."""

    def __init__(self, modules, mp):
        self.modules = {id(m.module.__dict__): m for m in modules}
        self.mp = mp
        self.running = False
        self.over = None
        self.breakpoints = {}
        self.operations = {
            "==": operator.eq, "!=": operator.ne, "<": operator.lt, "<=": operator.le,
            ">": operator.gt, ">=": operator.ge, "pos": operator.pos, "neg": operator.neg,
            "+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv,
            "//": operator.floordiv, "%": operator.mod,
        }

    def _replace(self, points):
        current = {}
        for entry in points:
            key = (entry[0], entry[1])
            rule = None
            if len(entry) >= 3:
                previous = self.breakpoints.get(key) if len(entry) == 3 else None
                rule = previous if previous and previous.tree == entry[2] else _Condition(entry[2])
            current[key] = rule
        self.breakpoints = current

    def call(self, fn, /, *args, **kwargs):
        if self.running and not self.breakpoints:
            return fn(*args, **kwargs)
        previous = sys.gettrace()
        try:
            sys.settrace(self.trace)
            return fn(*args, **kwargs)
        finally:
            sys.settrace(previous)
            self.over = None

    def trace(self, frame, event, arg):
        module = self.modules.get(id(frame.f_globals))
        if module is None or frame.f_code.co_filename != module.filename:
            return None
        if event == "return" and frame is self.over:
            self.over = None
        if event != "line":
            return self.trace
        # Match the frozen module, even when several sources share "<inline>".
        # Step-over suppresses incidental stops in callees, never a breakpoint.
        key = (module.source_index, frame.f_lineno)
        hit = key in self.breakpoints
        rule = self.breakpoints.get(key) if hit else None
        error = None
        if rule is not None:
            try:
                table = self.mp.current
                hit = rule.matches(frame, table.id if table is not None else None, self.operations)
            except KeyError:
                error = "unknown"
            except ArithmeticError:
                error = "arithmetic"
            except (TypeError, ValueError):
                error = "value"
            # Leave hit true on a condition error, so the user can correct
            # it in the current frame without failing or skipping the model.
        if not hit and (self.running or (self.over is not None and self.over is not frame)):
            return self.trace
        snapshot = _Snapshot(frame, self.mp)
        data = dict(filename=module.filename, line=frame.f_lineno, function=frame.f_code.co_name,
                    source_index=module.source_index, variables=snapshot.variables, breakpoint=hit,
                    table_id=self.mp.current.id if self.mp.current is not None else None)
        if rule is not None:
            data["breakpoint_hits"] = rule.hits
            if error:
                data["condition_error"] = error
        if module.breakable is not None:
            data["breakable"] = module.breakable
        opcode = OP_DEBUG
        while True:
            _write_frame(opcode, json.dumps(data, separators=(",", ":")).encode("ascii"))
            response = _read_frame(_PROTOCOL_IN)
            if response is None or response[0] != OP_DEBUG_COMMAND:
                raise EOFError("debug session disconnected")
            command = response[1].decode("ascii")
            if command.startswith("page:"):
                data = snapshot.page(command)
                opcode = OP_DEBUG_PAGE
                continue
            if command.startswith("{"):
                update = json.loads(command)
                command = update["action"]
                self._replace(update["breakpoints"])
            if command not in ("step", "next", "continue"):
                raise ValueError("invalid debug command")
            self.running = command == "continue"
            self.over = frame if command == "next" else None
            if self.running and not self.breakpoints:
                sys.settrace(None)
                return None
            # Resume this instruction. A later line event can hit the same
            # location again, including another iteration of a one-line loop.
            return self.trace


class _Worker:
    def __init__(self, config):
        if config.get("version") != 2:
            raise _PredictionFailure("python_protocol", "unsupported prediction config", stage="load")

        source_model = config["inputs"]
        input_file = _MappedInput(source_model["path"], int(source_model["size"]))
        self.tables = {}
        self.observed = {}
        table_records = []
        for item in config["tables"]:
            table_id = int(item["id"])
            row_record = item.get("row_numbers") or {"offset": 0, "length": 0}
            row_count = int(row_record["length"])
            row_numbers = input_file.array(row_record["offset"], row_count, "<i8")
            position_record = item.get("positions") or {"offset": 0, "length": 0}
            positions = input_file.array(
                position_record["offset"], int(position_record["length"]), "<i8"
            )
            if positions.shape[0] != row_count:
                raise _PredictionFailure(
                    "python_config",
                    f"table {table_id} positions do not match rows",
                    stage="load",
                    table=table_id,
                )
            columns = {}
            observed = {}
            for column in item["columns"]:
                array = input_file.array(column["offset"], int(column["length"]), "<f8")
                target = observed if column["observed"] else columns
                target[column["name"]] = array
            self.observed[table_id] = types.MappingProxyType(observed)
            table = _ReadOnlyTable(
                table_id,
                item.get("name", ""),
                item.get("meta", {}),
                columns,
                row_numbers,
                positions,
                {k: input_file.array(address, row_count, "?")
                 for k, address in item.get("fit_mask", {}).items()},
            )
            self.tables[table_id] = table
            table_records.append(table)

        self.sources = config.get("sources", [])
        self.calls_raw = config["calls"]
        self.parameters = tuple(config["parameters"])
        self.parameter_indices = {name: index for index, name in enumerate(self.parameters)}

        started = time.perf_counter()
        context = config["context"]
        self.derived = frozenset(context["derived"])
        self.mp = _load_mp(config["mp"])
        self.mp._configure(
            _TableDirectory(self.tables, self.tables),
            {name: _constant_value(value) for name, value in context["constants"].items()},
            context["title"],
            context["derived"],
        )
        self._module_by_globals = {}
        self._module_finder = None
        self.modules = self._load_modules(config["debug"])
        curve_backend = _select_curve_backend(self.modules, self.sources, config["debug"])
        self.calls = self._compile_calls()
        self._resolve_modules()
        self.use_mp = (context["enabled"] or config["debug"] or bool(self.derived)
                       or any(not c.args for c in self.calls))
        self.loss_entry = self._resolve_loss(context["loss"]) if context["loss"] else None
        self.loss_candidates = deque()
        self.debug = _Debugger(self.modules, self.mp) if config["debug"] else None
        load_seconds = time.perf_counter() - started

        started = time.perf_counter()
        self._prepare_modules()
        prepare_seconds = time.perf_counter() - started
        self.ready_stats = {
            "curve_backend": curve_backend,
            "load_seconds": load_seconds,
            "prepare_seconds": prepare_seconds,
            "tables": len(table_records),
            "columns": sum(len(table.columns) for table in table_records),
        }

    def _load_modules(self, debug):
        modules = []
        by_key = {}
        by_digest = {}
        by_module = {}
        entries = []
        for source_index, raw in enumerate(self.sources):
            code = raw.get("code")
            if not isinstance(code, str):
                raise _PredictionFailure(
                    "python_source",
                    "prediction source code must be text",
                    stage="load",
                    source=source_index,
                )
            role = raw.get("role", "entry")
            module_name = raw.get("module", "") or ""
            if role not in ("entry", "dependency"):
                raise _PredictionFailure(
                    "python_source", f"invalid source role {role!r}", stage="load",
                    source=source_index,
                )
            if role == "dependency" and not module_name:
                raise _PredictionFailure(
                    "python_source", "dependency requires a module name", stage="load",
                    source=source_index,
                )
            if module_name and (not isinstance(module_name, str)
                                or not module_name.isidentifier()
                                or module_name in _RESERVED_MODULES):
                raise _PredictionFailure(
                    "python_source", f"invalid imported module {module_name!r}", stage="load",
                    source=source_index,
                )
            digest = str(raw.get("digest", ""))
            previous = by_digest.get(digest)
            if previous is not None and previous != code:
                raise _PredictionFailure(
                    "python_source",
                    "two prediction sources use the same digest with different code",
                    stage="load",
                    source=source_index,
                )
            by_digest[digest] = code
            filename = str(raw.get("filename") or f"<prediction:{raw.get('name', source_index)}>")
            key = (digest, code, filename)
            loaded = by_key.get(key)
            if loaded is not None:
                if role == "entry":
                    loaded.is_entry = True
                    loaded.names.add(str(raw.get("name", "")))
                    if loaded not in entries:
                        entries.append(loaded)
                if module_name:
                    previous_module = by_module.get(module_name)
                    if previous_module is not None and previous_module is not loaded:
                        raise _PredictionFailure(
                            "python_source", f"conflicting module {module_name!r}",
                            stage="load", source=source_index,
                        )
                    by_module[module_name] = loaded
                    loaded.module_names.add(module_name)
                continue

            object_name = module_name or f"__mathparam_prediction_{len(modules)}__"
            module = types.ModuleType(object_name)
            module.__file__ = filename
            module.__package__ = ""
            try:
                compiled = compile(code, filename, "exec", dont_inherit=True)
            except BaseException as exc:
                raise _failure_from_exception(
                    exc,
                    stage="load",
                    detail="python_load",
                    source=source_index,
                ) from None
            loaded = _LoadedModule(
                len(modules), source_index, filename, module, compiled,
                is_entry=role == "entry", module_names=(),
            )
            if debug:
                loaded.breakable = _breakable_lines(compiled, code)
            if role == "entry":
                loaded.names.add(str(raw.get("name", "")))
                entries.append(loaded)
            if module_name:
                previous_module = by_module.get(module_name)
                if previous_module is not None and previous_module is not loaded:
                    raise _PredictionFailure(
                        "python_source", f"conflicting module {module_name!r}",
                        stage="load", source=source_index,
                    )
                by_module[module_name] = loaded
                loaded.module_names.add(module_name)
            modules.append(loaded)
            by_key[key] = loaded
            self._module_by_globals[id(module.__dict__)] = loaded

        if by_module:
            finder = _FrozenFinder(by_module.values())
            sys.meta_path.insert(0, finder)
            self._module_finder = finder
        for loaded in entries:
            internal = f"__mathparam_prediction_{loaded.index}__"
            sys.modules[internal] = loaded.module
            if loaded.executed:
                continue
            try:
                loaded.execute()
            except BaseException as exc:
                sys.modules.pop(internal, None)
                source_index = self._exception_source(exc)
                if source_index is None:
                    source_index = loaded.source_index
                raise _failure_from_exception(
                    exc,
                    stage="load",
                    detail="python_load",
                    source=source_index,
                ) from None
        return modules

    def _exception_source(self, exc):
        source_index = None
        traceback = exc.__traceback__
        while traceback is not None:
            frame = traceback.tb_frame
            loaded = self._module_by_globals.get(id(frame.f_globals))
            if loaded is not None and frame.f_code.co_filename == loaded.filename:
                source_index = loaded.source_index
            traceback = traceback.tb_next
        return source_index

    def _compile_calls(self):
        calls = []
        for index, raw in enumerate(self.calls_raw):
            try:
                calls.append(_CompiledCall(index, raw, self.parameter_indices, self.tables))
            except _PredictionFailure as exc:
                exc.call = index
                raise
            except BaseException as exc:
                raise _failure_from_exception(
                    exc,
                    stage="call",
                    detail="python_config",
                    call=index,
                ) from None
        return calls

    def _resolve_modules(self):
        for compiled in self.calls:
            matches = []
            for module in self.modules:
                if not module.is_entry:
                    continue
                entry = module.module.__dict__.get(compiled.name)
                if callable(entry):
                    matches.append((module, entry))
            if not matches:
                raise _PredictionFailure(
                    "python_entry",
                    f"prediction source does not define callable {compiled.name!r}",
                    stage="resolve",
                    call=compiled.index,
                )
            if len(matches) > 1:
                preferred = [item for item in matches if compiled.name in item[0].names]
                if len(preferred) == 1:
                    matches = preferred
                else:
                    raise _PredictionFailure(
                        "python_entry",
                        f"prediction entry {compiled.name!r} is ambiguous across sources",
                        stage="resolve",
                        call=compiled.index,
                    )
            module, entry = matches[0]
            compiled.bind_entry(module, entry)

    def _resolve_loss(self, name):
        matches = []
        for module in dict.fromkeys(c.module for c in self.calls):
            entry = module.module.__dict__.get(name)
            if (isinstance(entry, types.FunctionType) and entry.__globals__ is module.module.__dict__
                    and entry.__qualname__ == name):
                matches.append((module, entry))
        if len(matches) != 1:
            raise _PredictionFailure("python_loss", f"expected one top-level loss function {name!r} "
                                     "in a prediction module", stage="resolve")
        return matches[0]

    def _prepare_modules(self):
        table_ids = [table.id for table in self.tables.values()]
        used = {}
        for compiled in self.calls:
            used.setdefault(compiled.module.index, set()).update(compiled.table_ids)
        for module in self.modules:
            if not module.is_entry or module.index not in used:
                continue
            selected = [table_id for table_id in table_ids if table_id in used[module.index]]
            directory = _TableDirectory(self.tables, selected)
            prepare = module.module.__dict__.get("prepare")
            if prepare is not None and not callable(prepare):
                raise _PredictionFailure(
                    "python_prepare",
                    "prepare attribute must be callable",
                    stage="prepare",
                    source=module.source_index,
                )
            if callable(prepare):
                try:
                    module.context = (self.debug.call(prepare, directory) if self.debug
                                      else prepare(directory))
                except BaseException as exc:
                    raise _failure_from_exception(
                        exc,
                        stage="prepare",
                        detail="python_prepare",
                        source=self._exception_source(exc) or module.source_index,
                    ) from None
            try:
                module.fixed_axes = _extract_fixed_axes(module.context, self.tables)
            except _PredictionFailure as exc:
                exc.source = module.source_index
                raise

    def _invoke(self, compiled, current_table, params, step_scale):
        args = [argument.bind(params, current_table) for argument in compiled.args]
        kwargs = {}
        if compiled.supports_context:
            kwargs["context"] = compiled.module.context
        if compiled.supports_step_scale:
            kwargs["step_scale"] = float(step_scale)
        table_id = current_table.id if current_table is not None else None
        if self.use_mp:
            self.mp._select(current_table, self.observed.get(table_id))
        try:
            if self.debug:
                return self.debug.call(compiled.entry, *args, **kwargs)
            return compiled.entry(*args, **kwargs)
        except BaseException as exc:
            raise _failure_from_exception(
                exc,
                stage="call",
                detail="python_exception",
                source=self._exception_source(exc),
                call=compiled.index,
                table=table_id,
                allow_numeric=True,
            ) from None

    def _normalize_directory(self, compiled, raw):
        if not isinstance(raw, Mapping):
            raise _PredictionFailure(
                "python_output",
                "a whole-table prediction must return a mapping keyed by table id",
                stage="output",
                call=compiled.index,
            )
        by_id = {}
        for key, value in raw.items():
            if isinstance(key, (bool, np.bool_)):
                raise _PredictionFailure(
                    "python_output",
                    "whole-table result keys must be integer table ids",
                    stage="output",
                    call=compiled.index,
                )
            try:
                table_id = operator.index(key)
            except TypeError:
                raise _PredictionFailure(
                    "python_output",
                    "whole-table result keys must be integer table ids",
                    stage="output",
                    call=compiled.index,
                ) from None
            if table_id in by_id:
                raise _PredictionFailure(
                    "python_output",
                    f"duplicate result for table {table_id}",
                    stage="output",
                    call=compiled.index,
                    table=table_id,
                )
            by_id[table_id] = value
        expected = set(compiled.table_ids)
        if set(by_id) != expected:
            missing = sorted(expected - set(by_id))
            extra = sorted(set(by_id) - expected)
            if missing:
                message = f"prediction result is missing table {missing[0]}"
                table_id = missing[0]
            else:
                message = f"prediction result contains unexpected table {extra[0]}"
                table_id = extra[0]
            raise _PredictionFailure(
                "python_output",
                message,
                stage="output",
                call=compiled.index,
                table=table_id,
            )
        result = {}
        for table_id in compiled.table_ids:
            try:
                result[table_id] = _normalize_result(
                    by_id[table_id], compiled, self.tables[table_id], compiled.module
                )
            except _PredictionFailure as exc:
                exc.call = compiled.index
                exc.table = table_id
                raise
        return result

    def evaluate(self, params, step_scale, *, batch=False):
        if self.debug:
            # One candidate spans every table. A new evaluation starts a
            # fresh count without losing the user's active conditions.
            for rule in self.debug.breakpoints.values():
                if rule is not None:
                    rule.hits = 0
        if self.use_mp:
            parameters, derived = {}, {}
            for name, value in zip(self.parameters, params, strict=True):
                group = derived if name in self.derived else parameters
                group[name] = value if isinstance(value, np.ndarray) else float(value)
            candidate = self.mp._candidate(parameters, derived)
        results = []
        for compiled in self.calls:
            if compiled.directory_mode:
                raw = self._invoke(compiled, None, params, step_scale)
                results.append(self._normalize_directory(compiled, raw))
                continue
            call_result = {}
            for table_id in compiled.table_ids:
                table = self.tables[table_id]
                raw = self._invoke(compiled, table, params, step_scale)
                try:
                    call_result[table_id] = _normalize_result(
                        raw, compiled, table, compiled.module
                    )
                except _PredictionFailure as exc:
                    exc.call = compiled.index
                    exc.table = table_id
                    raise
            results.append(call_result)
        if batch and self.loss_entry and self.use_mp:
            self.loss_candidates.append(candidate)
        return results

    def loss(self, payload):
        if self.loss_entry is None:
            raise _PredictionFailure("python_loss", "no Python loss is declared", stage="loss")
        if not payload or len(payload) % (3 * _F64.size):
            raise _PredictionFailure("python_protocol", "invalid loss vectors", stage="protocol")
        module, entry = self.loss_entry
        # The bytes backing these views cannot be made writable by user code.
        observed, predicted, weights = np.frombuffer(payload, dtype="<f8").reshape(3, -1)
        self.mp._for_loss(self.loss_candidates.popleft() if self.loss_candidates else None)
        invalid_numeric = None
        try:
            result = (self.debug.call(entry, observed, predicted, weights) if self.debug
                      else entry(observed, predicted, weights))
            if isinstance(result, (bool, np.bool_)) or not isinstance(result, numbers.Real):
                raise TypeError("loss must return a real scalar")
            number = float(result)
            if not math.isfinite(number) or number < 0:
                invalid_numeric = ValueError("loss must be finite and non-negative")
                raise invalid_numeric
            return number
        except BaseException as exc:
            raise _failure_from_exception(
                exc,
                stage="loss",
                detail="python_loss",
                source=self._exception_source(exc) or module.source_index,
                allow_numeric=True,
                recoverable=exc is invalid_numeric,
            ) from None


def _candidates(payload, offset, count, width, arrays):
    if not arrays:
        if len(payload) != offset + count * width * _F64.size:
            raise _PredictionFailure("python_protocol", "invalid candidate frame length", stage="protocol")
        yield from np.frombuffer(payload, dtype="<f8", offset=offset).reshape(count, width)
        return
    for _ in range(count):
        row = []
        for _ in range(width):
            ndim = _U32.unpack_from(payload, offset)[0]
            offset += _U32.size
            if ndim == 0:
                row.append(_F64.unpack_from(payload, offset)[0])
                offset += _F64.size
            elif ndim <= 64:
                shape = struct.unpack_from(f"<{ndim}I", payload, offset)
                offset += ndim * _U32.size
                length = math.prod(shape)
                row.append(np.frombuffer(payload, dtype="<f8", count=length, offset=offset).reshape(shape))
                offset += length * _F64.size
            else:
                raise _PredictionFailure("python_protocol", "invalid array rank", stage="protocol")
        yield row
    if offset != len(payload):
        raise _PredictionFailure("python_protocol", "trailing candidate data", stage="protocol")


def _error_payload(exc, *, stage, detail, source=None, call=None, table=None):
    if isinstance(exc, _PredictionFailure):
        if exc.source is None:
            exc.source = source
        if exc.call is None:
            exc.call = call
        if exc.table is None:
            exc.table = table
        return exc
    return _failure_from_exception(
        exc,
        stage=stage,
        detail=detail,
        source=source,
        call=call,
        table=table,
    )


def main():
    global _PROTOCOL_IN, _PROTOCOL_OUT
    _PROTOCOL_IN = sys.__stdin__.buffer
    _PROTOCOL_OUT = sys.__stdout__.buffer
    sys.stdout = sys.stderr

    try:
        if len(sys.argv) != 2:
            raise _PredictionFailure(
                "python_protocol", "prediction worker requires one configuration path", stage="load"
            )
        config_path = Path(sys.argv[1])
        config = json.loads(config_path.read_text(encoding="utf-8"))
        worker = _Worker(config)
        ready = json.dumps(worker.ready_stats, allow_nan=False, separators=(",", ":")).encode("utf-8")
        _write_frame(OP_READY, ready)
    except BaseException as exc:
        failure = _error_payload(exc, stage="load", detail="python_startup")
        try:
            _write_frame(OP_ERROR, failure.payload())
        except BaseException:
            pass
        return 1

    while True:
        try:
            frame = _read_frame(_PROTOCOL_IN)
            if frame is None:
                return 0
            opcode, payload = frame
            if opcode in (
                OP_EVALUATE,
                OP_BATCH,
                OP_ARRAYS,
                OP_BATCH_ARRAYS,
                OP_BATCH_RECOVER,
                OP_BATCH_ARRAYS_RECOVER,
            ):
                batch = opcode in (
                    OP_BATCH,
                    OP_BATCH_ARRAYS,
                    OP_BATCH_RECOVER,
                    OP_BATCH_ARRAYS_RECOVER,
                )
                recover = opcode in (OP_BATCH_RECOVER, OP_BATCH_ARRAYS_RECOVER)
                arrays = opcode in (OP_ARRAYS, OP_BATCH_ARRAYS, OP_BATCH_ARRAYS_RECOVER)
                step_scale = _F64.unpack_from(payload)[0]
                count = _U32.unpack_from(payload, _F64.size)[0] if batch else 1
                offset = _F64.size + (_U32.size + 1 if batch else 0)
                if not batch or payload[offset - 1]:
                    worker.loss_candidates.clear()
                if not math.isfinite(step_scale) or step_scale <= 0 or not 1 <= count <= 128:
                    raise _PredictionFailure("python_protocol", "invalid candidate header", stage="protocol")
                started = time.perf_counter()
                if recover:
                    encoded = [_U32.pack(count)]
                    for params in _candidates(payload, offset, count, len(worker.parameters), arrays):
                        try:
                            encoded.append(
                                b"\x00" + _encode_results(worker.evaluate(params, step_scale, batch=True))
                            )
                        except _PredictionFailure as exc:
                            if not exc.recoverable:
                                raise
                            detail = exc.payload()
                            encoded.append(b"\x01" + _U32.pack(len(detail)) + detail)
                    response = OP_BATCH_RECOVER_RESULT
                else:
                    encoded = [_U32.pack(count)] if batch else []
                    for params in _candidates(payload, offset, count, len(worker.parameters), arrays):
                        encoded.append(_encode_results(worker.evaluate(params, step_scale, batch=batch)))
                    response = OP_BATCH_RESULT if batch else OP_RESULT
                elapsed = time.perf_counter() - started
                _write_frame(response, b"".join((_F64.pack(elapsed), *encoded)))
            elif opcode == OP_LOSS:
                started = time.perf_counter()
                score = worker.loss(payload)
                _write_frame(OP_LOSS_RESULT, struct.pack("<dd", time.perf_counter() - started, score))
            else:
                failure = _PredictionFailure(
                    "python_protocol",
                    f"unknown prediction request opcode {opcode}",
                    stage="protocol",
                )
                _write_frame(OP_ERROR, failure.payload())
                return 1
        except BaseException as exc:
            failure = _error_payload(exc, stage="protocol", detail="python_protocol")
            try:
                _write_frame(OP_ERROR, failure.payload())
            except BaseException:
                return 1
            if failure.stage == "protocol":
                return 1


if __name__ == "__main__":
    raise SystemExit(main())
