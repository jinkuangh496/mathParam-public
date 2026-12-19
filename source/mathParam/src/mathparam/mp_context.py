"""Bind one checked question to the read-only namespace of the user interpreter."""
from collections import defaultdict
from math import prod

import numpy as np

from .logging_api import get_logger

log = get_logger(__name__)


def _arrays(names):
    """Recover declared rectangular arrays from the model's indexed coordinates."""
    grouped = defaultdict(list)
    for name in names:
        if "[" in name and name.endswith("]"):
            base, _, suffix = name.partition("[")
            grouped[base].append((tuple(map(int, suffix[:-1].split(","))), name))
    for base, entries in grouped.items():
        coords, keys = zip(*sorted(entries))
        shape = tuple(len(set(axis)) for axis in zip(*coords))
        if prod(shape) == len(keys):
            yield base, keys, shape


class Context:
    def __init__(self, model, bindings, definitions, tables, slots):
        from .evaluation import _ROW_NAMES
        self._row_names = _ROW_NAMES
        self.slots = slots
        self.tables = tables
        self.names = model.parameter_names
        self.param_arrays = tuple(_arrays(self.names))
        declared = set(model.prediction.context_derived)
        constants = {name: expr.value for name, expr in model.definitions
                     if name not in declared and expr.op == "number"}
        for name, keys, shape in tuple(_arrays(constants)):
            constants[name] = np.array([constants[k] for k in keys]).reshape(shape).tolist()
        self.fixed = constants
        self.rows = {k: np.asarray(idx) for k, idx in bindings.items() if not isinstance(idx, int)}
        by_row = set(self.rows) | set(model.columns)
        self.common, self.local = [], []
        for name, (fn, required) in definitions:
            if name in constants:
                continue
            if by_row.intersection(required):
                by_row.add(name)
                self.local.append((name, fn, required))
            else:
                self.common.append((name, fn))
        self.by_row = by_row
        self.plans = {}
        derived = [name for name, _ in self.common]
        for t in tables:
            tid = t["id"]
            known = set(t["columns"]) | self.rows.keys()
            plan = []
            for name, fn, required in self.local:
                if required.intersection(by_row) <= known:
                    plan.append((name, fn))
                    known.add(name)
            self.plans[tid] = plan
            derived.extend(f"@{tid}:{k}" for k in [*self.rows, *(name for name, _ in plan)])
        self.metadata = dict(context_params=(*self.names, *(n for n, _, _ in self.param_arrays)),
                             context_constants=tuple(constants.items()), context_derived=tuple(derived),
                             context_title=model.title)
        log.debug("mp context bound parameters=%d constants=%d derived=%d tables=%d",
                  len(self.names),len(constants),len(derived),len(tables))

    def values(self, scope, vector, work):
        params = dict(zip(self.names, vector, strict=True))
        for name, keys, shape in self.param_arrays:
            params[name] = np.array([params[k] for k in keys]).reshape(shape)
        if not (self.rows or self.common or self.local):
            return params
        shared = {**self.fixed, **scope}
        for name, fn in self.common:
            shared[name] = params[name] = fn(shared, work)
        for table in self.tables:
            tid = table["id"]
            if self.rows or self.plans[tid]:
                frame = {**shared, **table["columns"], self._row_names: self.by_row}
                for name, idx in self.rows.items():
                    frame[name] = params[f"@{tid}:{name}"] = vector[idx[self.slots[tid]]]
                for name, fn in self.plans[tid]:
                    frame[name] = params[f"@{tid}:{name}"] = fn(frame, work)
        return params
