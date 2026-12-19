"""Pure-data views for model results and F9 session memory.

Public interface: sheets(blocks, language) -> dict[str, tables.Sheet], plus
summary_sheet, content_sheet, variable_entries and MemorySheets for lazy pages.
"""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import islice
from time import perf_counter

from . import tables
from .logging_api import get_logger
from .memory_view_i18n import text

__all__ = [
    "MemorySheets",
    "VariableEntry",
    "content_sheet",
    "sheets",
    "summary_sheet",
    "variable_entries",
]

log = get_logger(__name__)
_UNSET = object()
_PREVIEW_LIMIT = 180
_DETAIL_LIMIT = 180
_ROLE_KEYS = frozenset((
    "parameter", "constant", "table_column", "observation", "prediction", "residual",
    "weight", "active", "metric", "target", "state", "derived", "history", "session",
    "session_answer", "equation", "constraint", "metadata", "analysis", "solution", "scan",
))
_SOURCE_KEYS = frozenset((
    "solved", "model", "constant", "table", "point", "metric", "derived", "history",
    "session", "answer", "analysis",
))
_KIND_CODES = frozenset((
    "real", "whole", "integer", "binary", "choice", "batch", "given", "let",
    "table", "table_row", "table_rows",
))


@dataclass(frozen=True, slots=True)
class VariableEntry:
    """One displayable variable or result field in a memory page."""

    block: int
    title: str
    name: str
    role: str
    role_label: str
    type_key: str
    type_label: str
    shape: tuple[int, ...]
    meaning: str
    range_initial: str
    preview: str
    elements: int
    source: str
    source_label: str
    _known: bool = field(default=False, repr=False, compare=False)
    _raw: object = field(default=_UNSET, repr=False, compare=False)
    _loader: object = field(default=None, repr=False, compare=False)
    _iterator: object = field(default=None, repr=False, compare=False)

    @property
    def value(self):
        """Return the complete value, materializing a lazy table column on demand."""
        if not self._known:
            return None
        if self._loader is not None:
            return self._loader()
        return None if self._raw is _UNSET else self._raw

    def iter_elements(self, *, offset=0, limit=None):
        """Iterate one-based indexed leaf values without materializing lazy columns."""
        if not self._known:
            return iter(())
        if self._iterator is not None:
            stream = self._iterator()
        elif self._raw is not _UNSET:
            stream = _iter_value(self._raw)
        else:
            return iter(())
        stop = None if limit is None else offset + limit
        return islice(stream, offset, stop)


@dataclass(slots=True)
class _Spec:
    block: int
    title: str
    name: str
    role: str
    source: str
    meaning: str
    range_initial: str
    known: bool
    raw: object = _UNSET
    loader: object = None
    iterator: object = None
    elements: int | None = None
    shape: tuple[int, ...] | None = None
    type_key: str | None = None


def _plain(value):
    if type(value).__module__.startswith("numpy") and hasattr(value, "tolist"):
        try:
            return value.tolist()
        except (TypeError, ValueError):
            return value
    return value


def _is_mapping(value):
    return isinstance(value, Mapping)


def _is_sequence(value):
    value = _plain(value)
    return isinstance(value, (list, tuple))


def _mapping(value):
    return value if isinstance(value, Mapping) else {}


def _items(value):
    return tuple(value.items()) if isinstance(value, Mapping) else ()


def _sequence(value):
    value = _plain(value)
    if isinstance(value, (str, bytes, bytearray)):
        return ()
    return value if isinstance(value, (list, tuple, Sequence)) else ()


def _compact(value, limit=_PREVIEW_LIMIT):
    single = " ".join(str(value).replace("\r", "\n").split("\n"))
    single = " ".join(single.split())
    if len(single) > limit:
        return single[:limit - 1] + "…"
    return single


def _leaf_text(value, language):
    value = _plain(value)
    if value is None:
        return text(language, "value_missing")
    try:
        rendered = tables.display(value)
    except Exception:
        rendered = str(value)
    return _compact(rendered, 120)


def _count_elements(value):
    value = _plain(value)
    if isinstance(value, Mapping):
        return sum(_count_elements(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return sum(_count_elements(item) for item in value)
    return 1


def _iter_value(value, path=()):
    value = _plain(value)
    if isinstance(value, Mapping):
        for key, item in value.items():
            yield from _iter_value(item, (*path, str(key)))
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value, 1):
            yield from _iter_value(item, (*path, str(index)))
        return
    yield (",".join(path) if path else "1", value)


def _classify(value):
    value = _plain(value)
    if isinstance(value, Mapping):
        keys = {str(key) for key in value}
        if keys == {"real", "imaginary"} and all(
                not isinstance(_plain(item), (Mapping, list, tuple)) for item in value.values()):
            return "complex", (), 2
        return "object", (len(value),), _count_elements(value)
    if isinstance(value, (list, tuple)):
        size = len(value)
        if not size:
            return "empty", (0,), 0
        if all(not isinstance(_plain(item), (Mapping, list, tuple)) for item in value):
            return "vector", (size,), size
        first = _plain(value[0])
        if isinstance(first, (list, tuple)) and first:
            width = len(first)
            if all(
                isinstance(_plain(row), (list, tuple))
                and len(_plain(row)) == width
                and all(not isinstance(_plain(cell), (Mapping, list, tuple)) for cell in _plain(row))
                for row in value
            ):
                return "matrix", (size, width), size * width
        return "object", (size,), _count_elements(value)
    if value is None:
        return "missing", (), 1
    if isinstance(value, bool):
        return "boolean", (), 1
    if isinstance(value, complex):
        return "complex", (), 1
    if isinstance(value, (str, bytes, bytearray)):
        return "text", (), 1
    if isinstance(value, (int, float)):
        return "scalar", (), 1
    return "object", (), 1


def _type_label(type_key, shape, elements, language):
    if type_key == "vector":
        return text(language, "type_vector", n=shape[0] if shape else elements)
    if type_key == "matrix":
        return text(language, "type_matrix", rows=shape[0], cols=shape[1])
    if type_key == "object":
        return text(language, "type_object", n=shape[0] if shape else elements)
    return text(language, f"type_{type_key}")


def _short_item(value, language, depth=0):
    value = _plain(value)
    if not isinstance(value, Mapping) and not isinstance(value, (list, tuple)):
        return _leaf_text(value, language)
    if depth >= 2:
        return "{…}" if isinstance(value, Mapping) else "[…]"
    if isinstance(value, Mapping):
        if not value:
            return "{}"
        parts = []
        for index, (key, item) in enumerate(value.items()):
            if index >= 3:
                break
            parts.append(f"{key}: {_short_item(item, language, depth + 1)}")
        if len(value) > len(parts):
            parts.append("…")
        return "{" + ", ".join(parts) + "}"
    if not value:
        return "[]"
    parts = [_short_item(item, language, depth + 1) for item in value[:3]]
    if len(value) > len(parts):
        parts.append("…")
    return "[" + ", ".join(parts) + "]"


def _preview(spec, type_key, shape, elements, language):
    if not spec.known:
        return text(language, "value_unavailable")
    if spec.raw is _UNSET:
        if spec.iterator is None or elements == 0:
            return "[]"
        sample = []
        try:
            for _index, value in islice(spec.iterator(), 5):
                sample.append(_short_item(value, language))
        except Exception:
            log.exception("memory preview failed")
            return text(language, "value_unavailable")
        suffix = ", …" if elements > len(sample) else ""
        return _compact("[" + ", ".join(sample) + suffix + "]")
    value = _plain(spec.raw)
    if value is None:
        return text(language, "value_missing")
    if type_key == "empty":
        return "{}" if isinstance(value, Mapping) else "[]"
    if type_key == "text":
        return _compact(value) or '""'
    if type_key in ("scalar", "boolean"):
        return _leaf_text(value, language)
    if type_key == "complex":
        if isinstance(value, Mapping):
            real = _leaf_text(value.get("real"), language)
            imag = _leaf_text(value.get("imaginary"), language)
            return _compact(f"{real} + ({imag})i")
        return _leaf_text(value, language)
    if type_key == "vector" and isinstance(value, (list, tuple)):
        sample = [_short_item(item, language) for item in value[:5]]
        suffix = ", …" if len(value) > len(sample) else ""
        return _compact("[" + ", ".join(sample) + suffix + "]")
    if type_key == "matrix" and isinstance(value, (list, tuple)):
        rows = []
        for row in value[:3]:
            cells = [_short_item(item, language) for item in _sequence(row)[:4]]
            suffix = ", …" if len(_sequence(row)) > len(cells) else ""
            rows.append("[" + ", ".join(cells) + suffix + "]")
        suffix = ", …" if len(value) > len(rows) else ""
        return _compact("[" + ", ".join(rows) + suffix + "]")
    if isinstance(value, Mapping):
        if not value:
            return "{}"
        parts = []
        for index, (key, item) in enumerate(value.items()):
            if index >= 4:
                break
            parts.append(f"{key}: {_short_item(item, language)}")
        if len(value) > len(parts):
            parts.append("…")
        return _compact("{" + ", ".join(parts) + "}")
    pairs = list(islice(_iter_value(value), 5))
    parts = [f"{index}={_short_item(item, language)}" for index, item in pairs]
    if elements > len(parts):
        parts.append("…")
    return _compact("; ".join(parts))


def _number_text(value):
    if value is None:
        return "—"
    try:
        return tables.display(value)
    except Exception:
        return str(value)


def _format_range(language, *, lower=None, upper=None, initial=None, fixed=False,
                  choices=(), search=None, decimals=None, definition=None):
    parts = []
    if lower is not None or upper is not None or fixed:
        low = _number_text(lower) if lower is not None else "−∞"
        high = _number_text(upper) if upper is not None else "+∞"
        parts.append(f"[{low}, {high}]")
    if initial is not None:
        parts.append(f'{text(language, "fmt_initial")} {_number_text(initial)}')
    if fixed:
        parts.append(text(language, "fmt_fixed"))
    choices = tuple(choices or ())
    if choices:
        parts.append(f'{text(language, "fmt_choices")} [{", ".join(_number_text(v) for v in choices)}]')
    if isinstance(search, (list, tuple)) and len(search) == 2:
        parts.append(f'{text(language, "fmt_search")} [{_number_text(search[0])}, {_number_text(search[1])}]')
    if decimals is not None:
        parts.append(f'{text(language, "fmt_decimals")} {_number_text(decimals)}')
    if definition:
        parts.append(f'{text(language, "fmt_definition")} {_compact(definition, 90)}')
    return " · ".join(parts)


def _format_domain(domain, initial, language):
    domain = _mapping(domain)
    return _format_range(
        language,
        lower=domain.get("lower"),
        upper=domain.get("upper"),
        initial=initial if initial is not None else domain.get("start"),
        fixed=bool(domain.get("fixed")),
        choices=domain.get("choices") or (),
        search=domain.get("search"),
        decimals=domain.get("decimals"),
    )


def _format_detail(detail, language):
    detail = _mapping(detail)
    lower = detail.get("lower")
    upper = detail.get("upper")
    bounds = detail.get("range")
    if isinstance(bounds, (list, tuple)) and len(bounds) == 2:
        lower, upper = bounds
    has_initial = detail.get("has_start", detail.get("has_initial"))
    initial = detail.get("start", detail.get("initial"))
    if has_initial is False:
        initial = None
    return _format_range(
        language,
        lower=lower,
        upper=upper,
        initial=initial,
        fixed=bool(detail.get("fixed")),
        choices=detail.get("choices") or (),
        search=detail.get("search"),
        decimals=detail.get("decimals"),
        definition=detail.get("definition"),
    )


def _kind_label(kind, language):
    return text(language, f"kind_{kind}") if kind in _KIND_CODES else str(kind or "")


def _detail_current(detail):
    detail = _mapping(detail)
    if detail.get("evaluated") is False:
        return False, None
    if detail.get("missing") is True:
        return True, None
    if "value" in detail:
        return True, detail.get("value")
    return False, None


def _session_role_meaning(detail, name, language):
    detail = _mapping(detail)
    kind = str(detail.get("kind") or "")
    batch = bool(detail.get("batch"))
    if kind in ("real", "whole", "integer", "binary", "choice"):
        kind_label = text(language, "kind_batch") if batch else _kind_label(kind, language)
        return "parameter", text(language, "meaning_parameter", kind=kind_label)
    if kind == "batch":
        return "parameter", text(language, "meaning_parameter", kind=text(language, "kind_batch"))
    if kind == "given":
        return "constant", text(language, "meaning_constant")
    if kind == "let":
        return "derived", f'{text(language, "role_derived")} · {name}'
    if kind in ("table", "table_column", "table_cell", "table_row", "table_rows"):
        table = detail.get("table")
        meaning = f'{text(language, "role_table_column")} · {name}'
        if table:
            meaning = f'{text(language, "role_table_column")} · {table} · {name}'
        return "table_column", meaning
    return "session", text(language, "meaning_session")


def _resolve(role, source, language):
    if role not in _ROLE_KEYS:
        raise KeyError(role)
    if source not in _SOURCE_KEYS:
        raise KeyError(source)
    return text(language, f"role_{role}"), text(language, f"source_{source}")


class _BlockCatalog:
    def __init__(self, block, title, language):
        self.block = block
        self.title = title
        self.language = language
        self.records = []
        self.by_name = {}

    def get(self, name):
        return self.by_name.get(str(name))

    def unique(self, name):
        candidate = name
        suffix = 2
        while candidate in self.by_name:
            candidate = f"{name}[{suffix}]"
            suffix += 1
        return candidate

    def add(self, name, *, role, meaning, source, value=_UNSET, known=True,
            range_initial="", loader=None, iterator=None, elements=None, shape=None,
            type_key=None, on_conflict="skip", prefix="value."):
        name = str(name).strip() or "value"
        existing = self.by_name.get(name)
        if existing is not None:
            if on_conflict == "fill_unresolved" and not existing.known and known:
                existing.known = True
                existing.raw = value
                existing.loader = loader
                existing.iterator = iterator
                existing.elements = elements
                existing.shape = shape
                existing.type_key = type_key
                existing.source = source
                if range_initial and not existing.range_initial:
                    existing.range_initial = range_initial
                return existing
            if on_conflict in ("alias", "fill_unresolved"):
                name = self.unique(prefix + name)
            else:
                return existing
        record = _Spec(
            block=self.block,
            title=self.title,
            name=name,
            role=role,
            source=source,
            meaning=meaning,
            range_initial=range_initial,
            known=known,
            raw=value if known else _UNSET,
            loader=loader if known else None,
            iterator=iterator if known else None,
            elements=elements,
            shape=shape,
            type_key=type_key,
        )
        self.records.append(record)
        self.by_name[name] = record
        return record

    def enrich(self, name, *, range_text="", known=False, value=_UNSET, source=None):
        record = self.by_name.get(str(name))
        if record is None:
            return None
        if range_text and not record.range_initial:
            record.range_initial = range_text
        if known and not record.known:
            record.known = True
            record.raw = value
            record.loader = None
            record.iterator = None
            record.elements = None
            record.shape = None
            record.type_key = None
            if source:
                record.source = source
        return record

    def finalize(self):
        return tuple(_finalize(record, self.language) for record in self.records)


def _finalize(record, language):
    if not record.known:
        type_key, shape, elements = "unavailable", (), 0
    elif record.type_key is not None:
        type_key = record.type_key
        shape = tuple(record.shape or ())
        elements = record.elements if record.elements is not None else _count_elements(record.raw)
    elif record.raw is not _UNSET:
        type_key, shape, elements = _classify(record.raw)
    else:
        type_key, shape, elements = "unavailable", (), 0
    role_label, source_label = _resolve(record.role, record.source, language)
    return VariableEntry(
        block=record.block,
        title=record.title,
        name=record.name,
        role=record.role,
        role_label=role_label,
        type_key=type_key,
        type_label=_type_label(type_key, shape, elements, language),
        shape=shape,
        meaning=record.meaning,
        range_initial=record.range_initial,
        preview=_preview(record, type_key, shape, elements, language),
        elements=elements,
        source=record.source,
        source_label=source_label,
        _known=record.known,
        _raw=record.raw,
        _loader=record.loader,
        _iterator=record.iterator,
    )


def _current_point(row):
    for key in ("point", "best_feasible", "best_candidate"):
        value = row.get(key)
        if isinstance(value, Mapping) and value:
            return value
    for root in _sequence(row.get("roots")):
        if isinstance(root, Mapping) and root.get("feasible", True):
            return root
    return {}


def _column_loader(rows, position):
    def load():
        result = []
        for row in rows:
            row = _plain(row)
            result.append(row[position] if isinstance(row, (list, tuple))
                          and position < len(row) else None)
        return result
    return load


def _column_iterator(rows, position):
    def iterate():
        for index, row in enumerate(rows, 1):
            row = _plain(row)
            value = (row[position] if isinstance(row, (list, tuple)) and position < len(row)
                     else None)
            if isinstance(_plain(value), (Mapping, list, tuple)):
                yield from _iter_value(value, (str(index),))
            else:
                yield str(index), value
    return iterate


def _add_parameters(catalog, row, point, plan, domains, parameter_names, language):
    point_parameters = _sequence(point.get("parameters")) if point else ()
    plan_initial = _sequence(plan.get("initial"))
    inferred_names = set(str(item) for item in _sequence(row.get("inferred")))
    domain_by_name = {}
    ordered = []
    for domain in domains:
        if not isinstance(domain, Mapping):
            continue
        name = domain.get("name")
        if not isinstance(name, str) or not name:
            continue
        domain_by_name[name] = domain
        if name not in ordered:
            ordered.append(name)
    for name in parameter_names:
        if name not in ordered:
            ordered.append(name)
    for position, name in enumerate(ordered):
        domain = domain_by_name.get(name, {})
        initial = plan_initial[position] if position < len(plan_initial) else domain.get("start")
        solved = point_parameters[position] if position < len(point_parameters) else _UNSET
        known = solved is not _UNSET and solved is not None
        kind = str(domain.get("kind") or "")
        inferred = bool(domain.get("inferred")) or name in inferred_names
        if kind:
            meaning = text(language, "meaning_inferred" if inferred else "meaning_parameter",
                           kind=_kind_label(kind, language))
        else:
            meaning = text(language, "role_parameter")
        catalog.add(
            name,
            role="parameter",
            meaning=meaning,
            source="solved" if known else "model",
            value=solved if known else _UNSET,
            known=known,
            range_initial=_format_domain(domain, initial, language),
        )


def _add_tables(catalog, row, language):
    plot_tables = [item for item in _sequence(row.get("plot_tables")) if isinstance(item, Mapping)]
    multiple = len(plot_tables) > 1
    response_fields = (
        ("observed", "observation", "table"),
        ("predictions", "prediction", "point"),
        ("residuals", "residual", "point"),
        ("weights", "weight", "table"),
        ("active", "active", "table"),
    )
    response_series = False
    for table_position, table in enumerate(plot_tables, 1):
        table_index = table.get("index")
        if not isinstance(table_index, int) or isinstance(table_index, bool) or table_index < 1:
            table_index = table_position
        table_name = str(table.get("name") or f'{text(language, "table_word")} {table_index}')
        columns = [str(item) for item in _sequence(table.get("columns"))]
        rows = _sequence(table.get("rows"))
        for column_position, column in enumerate(columns):
            name = f"table[{table_index}].{column}" if multiple else column
            if rows:
                catalog.add(
                    name,
                    role="table_column",
                    meaning=f'{text(language, "role_table_column")} · {table_name} · {column}',
                    source="table",
                    known=True,
                    loader=_column_loader(rows, column_position),
                    iterator=_column_iterator(rows, column_position),
                    elements=len(rows),
                    shape=(len(rows),),
                    type_key="vector",
                    on_conflict="alias",
                    prefix="table.",
                )
            else:
                catalog.add(
                    name,
                    role="table_column",
                    meaning=f'{text(language, "role_table_column")} · {table_name} · {column}',
                    source="table",
                    value=[],
                    known=True,
                    on_conflict="alias",
                    prefix="table.",
                )
        for response in _sequence(table.get("responses")):
            if not isinstance(response, Mapping):
                continue
            response_name = str(response.get("column") or "")
            if not response_name:
                continue
            base = f"table[{table_index}].{response_name}" if multiple else response_name
            for field_name, role, source in response_fields:
                if field_name not in response:
                    continue
                raw = response.get(field_name)
                if not isinstance(raw, (list, tuple)):
                    continue
                if field_name in ("observed", "predictions", "residuals"):
                    response_series = True
                catalog.add(
                    f"{base}.{field_name}",
                    role=role,
                    meaning=f'{text(language, f"role_{role}")} · {table_name} · {response_name}',
                    source=source,
                    value=raw,
                    known=True,
                    elements=len(raw),
                    shape=(len(raw),),
                    type_key="empty" if not raw else "vector",
                    on_conflict="alias",
                    prefix="table.",
                )
            metrics = response.get("metrics")
            if isinstance(metrics, Mapping) and metrics:
                catalog.add(
                    f"{base}.metrics",
                    role="metric",
                    meaning=(f'{text(language, "role_metric")} · '
                             f'{text(language, "scope_response", table=table_name, response=response_name)}'),
                    source="metric",
                    value=metrics,
                    known=True,
                    on_conflict="alias",
                    prefix="table.",
                )
        metrics = table.get("metrics")
        if isinstance(metrics, Mapping) and metrics:
            catalog.add(
                f"table[{table_index}].metrics",
                role="metric",
                meaning=(f'{text(language, "role_metric")} · '
                         f'{text(language, "scope_table", table=table_name)}'),
                source="metric",
                value=metrics,
                known=True,
                on_conflict="alias",
                prefix="table.",
            )
    if not plot_tables:
        for column in _sequence(row.get("columns")):
            if column is None or column == "":
                continue
            catalog.add(
                str(column),
                role="table_column",
                meaning=text(language, "meaning_declared_column", column=str(column)),
                source="model",
                known=False,
                on_conflict="alias",
                prefix="table.",
            )
    return response_series


def _add_point(catalog, row, point, plan, parameter_names, response_series, language):
    if not point:
        return
    if not response_series:
        for field_name, role in (
            ("observed", "observation"),
            ("predictions", "prediction"),
            ("residuals", "residual"),
            ("weights", "weight"),
        ):
            raw = point.get(field_name)
            if isinstance(raw, (list, tuple)) and raw:
                catalog.add(
                    field_name,
                    role=role,
                    meaning=f'{text(language, f"role_{role}")} · {text(language, "scope_point")}',
                    source="point",
                    value=raw,
                    known=True,
                    on_conflict="alias",
                    prefix="point.",
                )
    if point.get("objective") is not None:
        catalog.add(
            "objective",
            role="target",
            meaning=text(language, "meaning_objective"),
            source="point",
            value=point["objective"],
            known=True,
            on_conflict="alias",
            prefix="result.",
        )
    if point.get("value") is not None:
        catalog.add(
            "value",
            role="target",
            meaning=text(language, "meaning_value"),
            source="point",
            value=point["value"],
            known=True,
            on_conflict="alias",
            prefix="result.",
        )
    if "feasible" in point and point.get("feasible") is not None:
        catalog.add(
            "feasible",
            role="state",
            meaning=text(language, "meaning_feasible"),
            source="point",
            value=bool(point["feasible"]),
            known=True,
            on_conflict="alias",
            prefix="state.",
        )
    if "is_root" in point and point.get("is_root") is not None:
        catalog.add(
            "is_root",
            role="state",
            meaning=text(language, "meaning_is_root"),
            source="point",
            value=bool(point["is_root"]),
            known=True,
            on_conflict="alias",
            prefix="state.",
        )
    weighted = point.get("weighted")
    if isinstance(weighted, (list, tuple)) and weighted:
        catalog.add(
            "point.weighted",
            role="residual",
            meaning=text(language, "meaning_weighted"),
            source="point",
            value=weighted,
            known=True,
            on_conflict="alias",
            prefix="point.",
        )
    for field_name, meaning_key in (("violations", "meaning_violations"), ("margins", "meaning_margins")):
        raw = point.get(field_name)
        if isinstance(raw, (list, tuple)) and raw:
            catalog.add(
                field_name,
                role="constraint",
                meaning=text(language, meaning_key),
                source="point",
                value=raw,
                known=True,
                on_conflict="alias",
                prefix="point.",
            )
    sides = _sequence(point.get("equation_sides"))
    if sides:
        left, right, residual = [], [], []
        for pair in sides:
            if isinstance(pair, Mapping):
                a, b = pair.get("left"), pair.get("right")
            else:
                values = _sequence(pair)
                if len(values) < 2:
                    continue
                a, b = values[0], values[1]
            left.append(a)
            right.append(b)
            try:
                residual.append(float(b) - float(a))
            except (TypeError, ValueError, OverflowError):
                residual.append(None)
        if left:
            for name, values, meaning_key in (
                ("equation.left", left, "meaning_equation_left"),
                ("equation.right", right, "meaning_equation_right"),
                ("equation.residual", residual, "meaning_equation_residual"),
            ):
                catalog.add(
                    name,
                    role="equation",
                    meaning=text(language, meaning_key),
                    source="point",
                    value=values,
                    known=True,
                    on_conflict="alias",
                    prefix="point.",
                )
    trajectory = point.get("trajectory")
    states = [str(item) for item in _sequence(plan.get("states"))]
    if isinstance(trajectory, Mapping):
        times = trajectory.get("times")
        if isinstance(times, (list, tuple)):
            catalog.add(
                "trajectory.times",
                role="state",
                meaning=text(language, "meaning_state_time"),
                source="point",
                value=times,
                known=True,
                on_conflict="alias",
                prefix="state.",
            )
        names = [str(item) for item in _sequence(trajectory.get("names"))] or states
        rows = _sequence(trajectory.get("values"))
        if names and rows:
            for position, state_name in enumerate(names):
                series = []
                for values in rows:
                    values = _plain(values)
                    series.append(values[position] if isinstance(values, (list, tuple))
                                  and position < len(values) else None)
                catalog.add(
                    f"trajectory.{state_name}",
                    role="state",
                    meaning=text(language, "meaning_state_trajectory", name=state_name),
                    source="point",
                    value=series,
                    known=True,
                    on_conflict="alias",
                    prefix="state.",
                )
    elif states:
        for state_name in states:
            catalog.add(
                f"trajectory.{state_name}",
                role="state",
                meaning=f'{text(language, "role_state")} · {state_name}',
                source="model",
                known=False,
                on_conflict="skip",
            )
    readouts = point.get("readouts")
    if isinstance(readouts, Mapping):
        for name, value in readouts.items():
            catalog.add(
                str(name),
                role="derived",
                meaning=f'{text(language, "role_derived")} · {name}',
                source="derived",
                value=value,
                known=True,
                on_conflict="alias",
                prefix="readout.",
            )


def _add_metrics(catalog, row, language):
    summary = row.get("fit_summary")
    if not isinstance(summary, Mapping) or not summary:
        return
    catalog.add(
        "fit_summary",
        role="metric",
        meaning=f'{text(language, "role_metric")} · {text(language, "scope_overall")}',
        source="metric",
        value=summary,
        known=True,
        on_conflict="alias",
        prefix="fit.",
    )
    if catalog.get("objective") is None and summary.get("objective") is not None:
        catalog.add(
            "objective",
            role="target",
            meaning=text(language, "meaning_objective"),
            source="metric",
            value=summary["objective"],
            known=True,
            on_conflict="alias",
            prefix="result.",
        )
    for key, value in summary.items():
        if key == "objective":
            continue
        catalog.add(
            f"metric.{key}",
            role="metric",
            meaning=f'{text(language, "role_metric")} · {key}',
            source="metric",
            value=value,
            known=True,
            on_conflict="alias",
            prefix="fit.",
        )


def _add_history(catalog, row, language):
    history = row.get("optimization_history")
    if not isinstance(history, (list, tuple)) or not history:
        return
    catalog.add(
        "optimization_history",
        role="history",
        meaning=text(language, "meaning_history"),
        source="history",
        value=history,
        known=True,
        on_conflict="alias",
        prefix="history.",
    )
    records = [item for item in history if isinstance(item, Mapping)]
    if not records:
        return
    for field_name in ("generation", "fe", "objective"):
        if any(field_name in item for item in records):
            catalog.add(
                f"history.{field_name}",
                role="history",
                meaning=f'{text(language, "role_history")} · {field_name}',
                source="history",
                value=[item.get(field_name) for item in records],
                known=True,
                on_conflict="alias",
                prefix="history.",
            )
    if any("stage" in item for item in records):
        catalog.add(
            "history.stage",
            role="history",
            meaning=f'{text(language, "role_history")} · stage',
            source="history",
            value=[item.get("stage") for item in records],
            known=True,
            on_conflict="alias",
            prefix="history.",
        )
    parameter_rows = [item.get("parameters") for item in records]
    widths = [len(row) for row in parameter_rows if isinstance(row, (list, tuple))]
    if widths:
        width = max(widths)
        matrix = []
        for values in parameter_rows:
            if isinstance(values, (list, tuple)):
                matrix.append(list(values) + [None] * (width - len(values)))
            else:
                matrix.append([None] * width)
        catalog.add(
            "history.parameters",
            role="history",
            meaning=text(language, "meaning_history_parameters"),
            source="history",
            value=matrix,
            known=True,
            on_conflict="alias",
            prefix="history.",
        )


def _add_results(catalog, row, language):
    roots = row.get("roots")
    if isinstance(roots, (list, tuple)) and roots:
        catalog.add(
            "roots",
            role="solution",
            meaning=text(language, "meaning_roots"),
            source="point",
            value=roots,
            known=True,
            on_conflict="alias",
            prefix="result.",
        )
    scan = row.get("scan")
    if isinstance(scan, (list, tuple)) and scan:
        catalog.add(
            "scan",
            role="scan",
            meaning=text(language, "meaning_scan"),
            source="analysis",
            value=scan,
            known=True,
            on_conflict="alias",
            prefix="result.",
        )
    for field_name, meaning_key in (
        ("analysis_result", "meaning_analysis"),
        ("curve_report", "meaning_curve_report"),
    ):
        value = row.get(field_name)
        if value not in (None, {}, []):
            catalog.add(
                field_name,
                role="analysis",
                meaning=text(language, meaning_key),
                source="analysis",
                value=value,
                known=True,
                on_conflict="alias",
                prefix="analysis.",
            )
    sensitivities = row.get("sensitivities")
    if isinstance(sensitivities, Mapping) and sensitivities:
        for position, (name, value) in enumerate(sensitivities.items(), 1):
            catalog.add(
                f"sensitivity.{name or position}",
                role="analysis",
                meaning=f'{text(language, "role_analysis")} · {name or position}',
                source="analysis",
                value=value,
                known=True,
                on_conflict="alias",
                prefix="analysis.",
            )
    elif sensitivities not in (None, {}, []):
        catalog.add(
            "sensitivities",
            role="analysis",
            meaning=text(language, "meaning_analysis"),
            source="analysis",
            value=sensitivities,
            known=True,
            on_conflict="alias",
            prefix="analysis.",
        )
    plan = row.get("plan")
    if isinstance(plan, Mapping) and plan:
        catalog.add(
            "plan",
            role="metadata",
            meaning=text(language, "meaning_plan"),
            source="model",
            value=dict(plan),
            known=True,
            on_conflict="alias",
            prefix="run.",
        )
    for field_name in ("diagnostic", "warnings", "analysis", "trace", "stages"):
        value = row.get(field_name)
        if value in (None, {}, []):
            continue
        catalog.add(
            field_name,
            role="metadata",
            meaning=f'{text(language, "role_metadata")} · {field_name}',
            source="model",
            value=list(value) if isinstance(value, tuple) else value,
            known=True,
            on_conflict="alias",
            prefix="run.",
        )
    if "fe" in row and row.get("fe") is not None:
        catalog.add(
            "fe",
            role="metadata",
            meaning=text(language, "meaning_fe"),
            source="model",
            value=row["fe"],
            known=True,
            on_conflict="alias",
            prefix="run.",
        )
    for field_name, meaning_key in (
        ("analysis_count", "meaning_analysis_count"),
        ("rhs_count", "meaning_rhs_count"),
    ):
        value = row.get(field_name)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value:
            catalog.add(
                field_name,
                role="metadata",
                meaning=text(language, meaning_key),
                source="model",
                value=value,
                known=True,
                on_conflict="alias",
                prefix="run.",
            )


def _add_session(catalog, row, language):
    session_variables = _mapping(row.get("session_variables"))
    session_details = _mapping(row.get("session_details"))
    for raw_name, value in session_variables.items():
        name = str(raw_name)
        detail = session_details.get(name)
        role, meaning = _session_role_meaning(detail, name, language)
        existing = catalog.get(name)
        conflict = existing is not None and existing.known
        if conflict:
            role = "session"
            meaning = text(language, "meaning_session_conflict", name=name)
        catalog.add(
            name,
            role=role,
            meaning=meaning,
            source="session",
            value=value,
            known=True,
            range_initial=_format_detail(detail, language),
            on_conflict="fill_unresolved",
            prefix="session.",
        )
    for raw_name, detail in session_details.items():
        if not isinstance(detail, Mapping):
            continue
        name = str(raw_name)
        range_text = _format_detail(detail, language)
        existing = catalog.get(name)
        if existing is not None:
            known, value = _detail_current(detail)
            catalog.enrich(name, range_text=range_text, known=known and not existing.known,
                           value=value, source="session")
            continue
        role, meaning = _session_role_meaning(detail, name, language)
        known, value = _detail_current(detail)
        catalog.add(
            name,
            role=role,
            meaning=meaning,
            source="session",
            value=value if known else _UNSET,
            known=known,
            range_initial=range_text,
            on_conflict="fill_unresolved",
            prefix="session.",
        )
    if "session_answer" in row:
        catalog.add(
            "session_answer",
            role="session_answer",
            meaning=text(language, "meaning_session_answer"),
            source="answer",
            value=row.get("session_answer"),
            known=True,
            on_conflict="alias",
            prefix="session.",
        )


def _block_entries(row, position, language):
    block_index = row.get("index")
    if not isinstance(block_index, int) or isinstance(block_index, bool) or block_index < 1:
        block_index = position
    title = str(row.get("title") or "")
    catalog = _BlockCatalog(block_index, title, language)
    plan = _mapping(row.get("plan"))
    domains = [domain for domain in _sequence(row.get("domains")) if isinstance(domain, Mapping)]
    parameter_names = [str(item) for item in _sequence(row.get("parameter_names"))
                       if isinstance(item, str) and item]
    point = _current_point(row)
    _add_parameters(catalog, row, point, plan, domains, parameter_names, language)
    constants = dict(_items(row.get("memory_constants")))
    constants.update(_items(_mapping(row.get("prediction")).get("strings")))
    for name, value in constants.items():
        catalog.add(
            str(name),
            role="constant",
            meaning=text(language, "meaning_constant"),
            source="constant",
            value=value,
            known=True,
            on_conflict="alias",
            prefix="constant.",
        )
    response_series = _add_tables(catalog, row, language)
    _add_point(catalog, row, point, plan, parameter_names, response_series, language)
    _add_metrics(catalog, row, language)
    _add_history(catalog, row, language)
    _add_results(catalog, row, language)
    _add_session(catalog, row, language)
    notes = _mapping(row.get("variable_notes"))
    if notes:
        for record in catalog.records:
            note = notes.get(record.name.partition("[")[0])
            if note and record.role in {"parameter","constant","derived","session"}:
                record.meaning = f"{note}   ·   {record.meaning}"
    return catalog.finalize()


def variable_entries(blocks, language):
    """Return the ordered, translated variable catalogue without solving anything."""
    started = perf_counter()
    text(language, "memory_variables")
    rows = (blocks,) if isinstance(blocks, Mapping) else tuple(
        item for item in (blocks or ()) if isinstance(item, Mapping)
    )
    entries = []
    for position, row in enumerate(rows, 1):
        entries.extend(_block_entries(row, position, language))
    log.debug("memory catalogue blocks=%d entries=%d elapsed=%.6f",
              len(rows), len(entries), perf_counter() - started)
    return tuple(entries)


def _block_text(entry):
    return f"{entry.block} · {entry.title}" if entry.title else str(entry.block)


def _summary_from_entries(entries, language):
    headers = (
        text(language, "column_block"),
        text(language, "column_variable"),
        text(language, "column_role"),
        text(language, "column_type"),
        text(language, "column_meaning"),
        text(language, "column_range_initial"),
        text(language, "column_preview"),
        text(language, "column_elements"),
        text(language, "column_source"),
    )
    rows = tuple(
        (
            _block_text(entry),
            entry.name,
            entry.role_label,
            entry.type_label,
            entry.meaning,
            entry.range_initial,
            entry.preview,
            entry.elements,
            entry.source_label,
        )
        for entry in entries
    )
    return tables.Sheet(headers, rows)


def _validate_slice(offset, limit):
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a non-negative integer")
    if limit is not None and (type(limit) is not int or limit < 0):
        raise ValueError("limit must be a non-negative integer or None")


def _content_from_entry(entry, language, offset=0, limit=None):
    _validate_slice(offset, limit)
    headers = (text(language, "column_index"), text(language, "column_value"))
    rows = tuple(entry.iter_elements(offset=offset, limit=limit))
    return tables.Sheet(headers, rows)


def summary_sheet(blocks, language):
    """Return only the first memory overview page."""
    entries = variable_entries(blocks, language)
    return _summary_from_entries(entries, language)


def content_sheet(blocks, language, block: int, name: str, *, offset=0, limit=None):
    """Build one variable contents page on demand, optionally sliced by flat index."""
    _validate_slice(offset, limit)
    for entry in variable_entries(blocks, language):
        if entry.block == block and entry.name == name:
            return _content_from_entry(entry, language, offset, limit)
    return None


class MemorySheets(dict):
    """A dict-compatible memory-view catalogue whose detail sheets are built lazily."""

    def __init__(self, blocks, language):
        super().__init__()
        started = perf_counter()
        self.language = language
        self.blocks = ((blocks,) if isinstance(blocks, Mapping) else
                       tuple(item for item in (blocks or ()) if isinstance(item, Mapping)))
        self.entries = variable_entries(self.blocks, language)
        self._summary_key = text(language, "memory_variables")
        self._summary = _summary_from_entries(self.entries, language)
        self._key_to_entry = {}
        detail_keys = []
        used = {self._summary_key}
        prefix = text(language, "variable_contents")
        block_word = text(language, "block_word")
        for entry in self.entries:
            base = f"{prefix} · {block_word} {entry.block} · {entry.name}"
            key = base
            suffix = 2
            while key in used:
                key = f"{base}[{suffix}]"
                suffix += 1
            used.add(key)
            self._key_to_entry[key] = entry
            detail_keys.append(key)
        self._detail_keys = tuple(detail_keys)
        self._all_keys = (self._summary_key, *self._detail_keys)
        self._key_set = frozenset(self._all_keys)
        log.debug("memory lazy sheets blocks=%d pages=%d elapsed=%.6f",
                  len(self.blocks), len(self._all_keys), perf_counter() - started)

    @property
    def summary_key(self):
        return self._summary_key

    @property
    def detail_keys(self):
        return self._detail_keys

    def entry_for_page(self, key):
        if key == self._summary_key:
            return None
        return self._key_to_entry.get(key)

    def entry_for(self, block, name):
        for entry in self.entries:
            if entry.block == block and entry.name == name:
                return entry
        return None

    def content(self, key, *, offset=0, limit=None):
        """Return a page, or a sliced detail page, without forcing unrelated pages."""
        if key == self._summary_key:
            _validate_slice(offset, limit)
            return self._summary
        entry = self._key_to_entry.get(key)
        if entry is None:
            return None
        return _content_from_entry(entry, self.language, offset, limit)

    def __getitem__(self, key):
        if key == self._summary_key:
            return self._summary
        if dict.__contains__(self, key):
            return dict.__getitem__(self, key)
        entry = self._key_to_entry.get(key)
        if entry is None:
            raise KeyError(key)
        sheet = _content_from_entry(entry, self.language)
        dict.__setitem__(self, key, sheet)
        return sheet

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    def keys(self):
        return self._all_keys

    def __iter__(self):
        return iter(self._all_keys)

    def __len__(self):
        return len(self._all_keys)

    def __contains__(self, key):
        return key in self._key_set

    def items(self):
        return tuple((key, self[key]) for key in self._all_keys)

    def values(self):
        return tuple(self[key] for key in self._all_keys)

    def copy(self):
        """Return a plain dictionary containing every page."""
        return dict(self.items())

    def __eq__(self, other):
        if isinstance(other, Mapping):
            if len(self) != len(other):
                return False
            return all(key in other and self[key] == other[key] for key in self._all_keys)
        return NotImplemented


def sheets(blocks, language):
    """Return the ordered, lazy mapping of translated memory pages to Sheets."""
    return MemorySheets(blocks, language)
