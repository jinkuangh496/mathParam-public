"""Capture bounded optimizer generation history in the current context.
``capture()`` yields the active list; ``record_generation`` appends snapshots.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from math import isfinite

MAX_RECORDS = 512
_CURRENT = ContextVar("mathparam_generation_history", default=None)


def _even_indices(indices, count):
    if count <= 0 or not indices:
        return []
    if count >= len(indices):
        return list(indices)
    if count == 1:
        return [indices[0]]
    last = len(indices) - 1
    return [indices[(slot * last) // (count - 1)] for slot in range(count)]


def _same_snapshot(left, right):
    return (
        left["generation"] == right["generation"]
        and left["fe"] == right["fe"]
        and left["objective"] == right["objective"]
        and left["parameters"] == right["parameters"]
    )


class _Session:
    def __init__(self, limit):
        if type(limit) is not int or limit < 2:
            raise ValueError("history limit must be an integer >= 2")
        self.limit = limit
        self.records = []
        self._priority = []
        self._last_stage = None

    def add(self, record, *, improved=False, replace_last=False, final=False):
        if replace_last and self.records:
            self.records[-1] = record
            priority = 3 if improved else 2 if final else 0
            self._priority[-1] = max(self._priority[-1], priority)
            self._last_stage = record["stage"]
            return
        if final and self.records and _same_snapshot(self.records[-1], record):
            self.records[-1] = record
            self._priority[-1] = max(self._priority[-1], 2)
            self._last_stage = record["stage"]
            return
        stage_changed = self._last_stage is not None and self._last_stage != record["stage"]
        if improved:
            priority = 3
        elif record["stage"].startswith(("restart:", "local:")):
            priority = 2
        elif final or not self.records or stage_changed:
            priority = 1
        else:
            priority = 0
        self._last_stage = record["stage"]
        if len(self.records) >= self.limit:
            if self.limit == 2:
                del self.records[1:]
                del self._priority[1:]
            else:
                keep = max(2, self.limit - max(1, self.limit // 8))
                self._shrink(keep)
        self.records.append(record)
        self._priority.append(priority)

    def _shrink(self, target):
        length = len(self.records)
        if target >= length:
            return
        target = max(2, target)
        middle = range(1, length - 1)
        slots = target - 2
        selected = []
        remaining = slots
        for level in (3, 2, 1, 0):
            if remaining <= 0:
                break
            bucket = [index for index in middle if self._priority[index] == level]
            kept = _even_indices(bucket, min(len(bucket), remaining))
            selected.extend(kept)
            remaining -= len(kept)
        selected = sorted({0, length - 1, *selected})
        self.records[:] = [self.records[index] for index in selected]
        self._priority[:] = [self._priority[index] for index in selected]


def capturing():
    """Return whether the current context has an active history capture."""
    return _CURRENT.get() is not None


@contextmanager
def capture(limit=MAX_RECORDS):
    """Bind a generation-history list to the current context."""
    session = _Session(limit)
    token = _CURRENT.set(session)
    try:
        yield session.records
    finally:
        _CURRENT.reset(token)


def record_generation(
    *,
    generation,
    fe,
    objective,
    parameters,
    stage,
    improved=False,
    replace_last=False,
    final=False,
):
    """Append one snapshot when a capture is active; otherwise do nothing."""
    session = _CURRENT.get()
    if session is None:
        return False
    try:
        generation = int(generation)
        fe = int(fe)
        objective = float(objective)
        if generation < 0 or fe < 0 or not isfinite(objective):
            return False
        if isinstance(parameters, (str, bytes, bytearray)):
            return False
        values = [float(value) for value in parameters]
    except (TypeError, ValueError, OverflowError):
        return False
    if not all(isfinite(value) for value in values):
        return False
    session.add(
        {
            "generation": generation,
            "fe": fe,
            "objective": objective,
            "parameters": values,
            "stage": str(stage),
        },
        improved=bool(improved),
        replace_last=bool(replace_last),
        final=bool(final),
    )
    return True
