"""Read-only views of the current mathParam prediction in the user interpreter.

Use `import mp` and read the module attributes inside the prediction function.
The active table changes between calls, and parameters change between candidates.
"""
from types import MappingProxyType as _readonly

__all__ = (
    "table", "current", "params", "given", "derived", "meta", "obs",
    "names", "question", "curve", "grid",
)

_empty = _readonly({})
table = current = None
question = ""
params = given = derived = meta = obs = names = _empty
_shared = _empty
_per_table = {}
_bindings = {}


def _configure(directory, constants, title, derived_names):
    global table, given, question, names, _bindings
    table = directory
    given = names = _readonly(constants)
    question = title
    # Decode private transport names once. Only the unqualified DSL names
    # become visible in the active table's public mappings.
    _bindings = {}
    for field in derived_names:
        if field.startswith("@"):
            number, name = field[1:].split(":", 1)
            _bindings[field] = (int(number), name)


def _candidate(parameters, computed):
    global params, derived, _shared, _per_table
    params = _readonly(parameters)
    _per_table = {}
    for field, (table_id, name) in _bindings.items():
        _per_table.setdefault(table_id, {})[name] = computed.pop(field)
    derived = _shared = _readonly(computed)
    return params, _shared


def _for_loss(candidate):
    global params, _shared, _per_table
    if candidate is not None:
        params, _shared = candidate
    _per_table = {}
    _select(None, None)


def _select(selected, observed):
    global current, meta, obs, names, derived
    current = selected
    meta = selected.meta if selected is not None else _empty
    obs = observed if observed is not None else _empty
    local = _per_table.get(selected.id) if selected is not None else None
    derived = _readonly({**_shared, **local}) if local else _shared
    # Qualified lookups stay unambiguous even when two groups share a name.
    merged = {**given, **params, **derived, **meta}
    if selected is not None:
        merged.update(selected.columns)
    names = _readonly(merged)


def __getattr__(name):
    try:
        return names[name]
    except KeyError:
        if name == "title":
            return question
        raise AttributeError(f"mp has no active name {name!r}") from None


def __dir__():
    return sorted(set(__all__).union(names, {"title"}))


def curve(axis, /, **values):
    """Return named predictions on the supplied increasing coordinate vector."""
    return {"axis": axis, "values": values}


def grid(start, step, /, **values):
    """Return named predictions at start, start + step, ... with positive step."""
    return {"start": start, "step": step, "values": values}
