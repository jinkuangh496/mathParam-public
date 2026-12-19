"""Lossless model files and passive, versioned workbooks. Nothing here runs a model."""
from contextlib import contextmanager
import csv
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime, timezone
from hashlib import sha256
import io
import json
import math
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
from time import perf_counter
import unicodedata
from uuid import uuid4

from .logging_api import get_logger
from .language._lex import MAX_BOOK_BLOCKS
from .model import Diagnostic, Span

log = get_logger(__name__)
MAX_BYTES = 16 * 1024 * 1024
MAX_CHARS = 2_000_000
MAX_ROWS, MAX_COLUMNS, MAX_CELLS = 100_000, 512, 250_000
MAX_SHEETS, MAX_HISTORY = 64, 256
_VERSION = {"format": "mathParam.book", "version": 1, "language_version": 1,
            "model_version": 1, "result_version": 1}
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufeff]")


def _require(valid, code="E035", detail="document"):
    if not valid:
        raise Diagnostic(code, detail=detail)


def _id() -> str:
    return uuid4().hex


def _hex(value, size=64):
    return type(value) is str and len(value) == size and re.fullmatch("[0-9a-f]+", value)


def _integer(value, max_value, minimum=0):
    return type(value) is int and minimum <= value <= max_value


def _number(value):
    return ((type(value) is int and value.bit_length() <= 53)
            or (type(value) is float and math.isfinite(value)))


def _name(value, max_size=128):
    return (type(value) is str and 0 < len(value) <= max_size and value == value.strip()
            and all(unicodedata.category(c)[0] != "C" for c in value))


def _headers(columns):
    _require(type(columns) is tuple and columns, "E033", "header")
    _require(len(columns) <= MAX_COLUMNS, "E053", "columns")
    seen = set()
    for i, name in enumerate(columns, 1):
        if type(name) is str and len(name) > 128:
            raise Diagnostic("E053", Span(1, i), "header")
        if not _name(name) or "`" in name or name.startswith(("=", "@", "+", "-")):
            raise Diagnostic("E033", Span(1, i), "header")
        normalized = unicodedata.normalize("NFC", name)
        if normalized in seen:
            raise Diagnostic("E020", Span(1, i), "header")
        seen.add(normalized)


@dataclass(frozen=True, slots=True)
class Table:
    name: str
    columns: tuple[str, ...]
    rows: tuple[tuple[float | None, ...], ...]
    table_id: str = field(default_factory=_id)

    def __post_init__(self):
        _require(_hex(self.table_id, 32) and _name(self.name))
        _headers(self.columns)
        _require(type(self.rows) is tuple and self.rows, "E031", "rows")
        _require(len(self.rows) <= MAX_ROWS and len(self.rows) * len(self.columns) <= MAX_CELLS,
                 "E053", "cells")
        for row in self.rows:
            _require(type(row) is tuple and len(row) == len(self.columns), "E030", "row")
            _require(all(cell is None or _number(cell) for cell in row), "E034", "cell")


@dataclass(frozen=True, slots=True)
class View:
    cursor: int = 0
    selection: tuple[int, int] = (0, 0)
    block: int = 1
    panel: str = "editor"

    def __post_init__(self):
        _require(_integer(self.cursor, MAX_CHARS) and _integer(self.block, MAX_BOOK_BLOCKS, 1))
        _require(type(self.selection) is tuple and len(self.selection) == 2
                 and all(_integer(n, MAX_CHARS) for n in self.selection)
                 and self.selection[0] <= self.selection[1])
        _require(self.panel in ("editor", "preview", "results", "data", "plot"))


@dataclass(frozen=True, slots=True)
class Snapshot:
    """A dated result summary, never an executable plan or a confirmation token."""
    input_digest: str
    algorithm: str
    status: str
    fe: int
    parameters: tuple[tuple[str, float], ...] = ()
    objective: float | None = None
    block: int = 1
    run_id: str = field(default_factory=_id)
    recorded_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def __post_init__(self):
        _require(_hex(self.run_id, 32) and _hex(self.input_digest))
        _require(_name(self.algorithm) and re.fullmatch(r"[A-Za-z][A-Za-z0-9._+-]*", self.algorithm))
        _require(self.status in ("completed", "cancelled", "limit", "failed"))
        _require(_integer(self.fe, 2**53-1) and _integer(self.block, MAX_BOOK_BLOCKS, 1))
        _require(_name(self.recorded_at))
        try:
            _require(datetime.fromisoformat(self.recorded_at).tzinfo is not None)
        except ValueError:
            raise Diagnostic("E035", detail="recorded_at") from None
        _require(self.objective is None or _number(self.objective), "E056", "objective")
        _require(type(self.parameters) is tuple and len(self.parameters) <= 4096)
        names = set()
        for pair in self.parameters:
            # A 128-code-point identifier can also have eight signed axes and a row/group suffix.
            _require(type(pair) is tuple and len(pair) == 2 and _name(pair[0], 256) and _number(pair[1]))
            name = unicodedata.normalize("NFC", pair[0])
            _require(name not in names, "E020", "parameter")
            names.add(name)


@dataclass(frozen=True, slots=True)
class Document:
    source: str
    mode: str = "script"
    digest: str | None = None
    bom: bool = False
    document_id: str = field(default_factory=_id)
    tables: tuple[Table, ...] = ()
    view: View = field(default_factory=View)
    history: tuple[Snapshot, ...] = ()

    def __post_init__(self):
        _require(self.mode in ("script", "expression") and type(self.bom) is bool)
        _require(_hex(self.document_id, 32) and (self.digest is None or _hex(self.digest)))
        _require(type(self.source) is str, "E001", "source")
        if self.source.startswith("\ufeff"):
            _require(not self.bom, "E001", "bom")
            object.__setattr__(self, "source", self.source[1:])
            object.__setattr__(self, "bom", True)
        _require(len(self.source) <= MAX_CHARS, "E053", "source")
        _require(not _CONTROL.search(self.source), "E001", "source")
        _require(type(self.tables) is tuple and all(type(t) is Table for t in self.tables))
        _require(type(self.history) is tuple and all(type(s) is Snapshot for s in self.history))
        _require(type(self.view) is View and max(self.view.cursor, self.view.selection[1]) <= len(self.source))
        _require(len(self.tables) <= MAX_SHEETS and len(self.history) <= MAX_HISTORY, "E053", "items")
        _require(sum(len(t.columns)*len(t.rows) for t in self.tables) <= MAX_CELLS, "E053", "cells")
        _require(sum(len(s.parameters) for s in self.history) <= MAX_CELLS, "E053", "history")
        ids = [self.document_id] + [t.table_id for t in self.tables] + [s.run_id for s in self.history]
        _require(len(ids) == len(set(ids)), "E035", "id")
        _require(len({unicodedata.normalize("NFC", t.name) for t in self.tables}) == len(self.tables),
                 "E020", "sheet")

    @property
    def input_digest(self) -> str:
        """Changes with the model text or sheets, independently of view and history."""
        return sha256(_json([self.source, self.mode, [asdict(t) for t in self.tables]])).hexdigest()


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def _payload(doc):
    content = asdict(doc)
    del content["digest"]
    return {**_VERSION, **content}


def _encode(doc, suffix):
    if suffix in (".mp", ".mparam"):
        _require(doc.mode == "script" and not doc.tables and not doc.history and doc.view == View(),
                 "E035", "book_required")
        _require(not doc.source.lstrip().startswith(("{", "[")), "E035", "container")
        return (b"\xef\xbb\xbf" if doc.bom else b"") + doc.source.encode("utf-8")
    payload = _payload(doc)
    return _json({**payload, "content_sha256": sha256(_json(payload)).hexdigest()}) + b"\n"


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, "E035", "duplicate_field")
        result[key] = value
    return result


def _finite_decimal(text):
    """Reject overflow and nonzero values rounded to zero, even in JSON snapshots."""
    value = float(text)
    mantissa, _, exponent = text.lower().partition("e")
    if (not math.isfinite(value) or len(exponent.lstrip("+-0")) > 5
            or (value == 0 and any(c in "123456789" for c in mantissa))):
        raise ValueError("nonfinite decimal or underflow")
    return value


def _array(value, max_count=MAX_CELLS):
    _require(type(value) is list)
    _require(len(value) <= max_count, "E053", "items")
    return tuple(value)


def _record(cls, row):
    _require(type(row) is dict and row.keys() == {f.name for f in fields(cls)})
    if cls is Table:
        row["columns"] = _array(row["columns"], MAX_COLUMNS)
        row["rows"] = tuple(_array(r, MAX_COLUMNS) for r in _array(row["rows"], MAX_ROWS))
    elif cls is View:
        row["selection"] = _array(row["selection"], 2)
    else:
        row["parameters"] = tuple(_array(p, 2) for p in _array(row["parameters"], 4096))
    return cls(**row)


def _book(text, digest):
    def invalid_number(_):
        raise Diagnostic("E035", detail="json_number")

    try:
        data = json.loads(text, object_pairs_hook=_unique, parse_constant=invalid_number,
                          parse_float=_finite_decimal)
        _require(type(data) is dict)
        for key, value in _VERSION.items():
            actual = data.get(key)
            _require(type(actual) is type(value) and actual == value, "E035", key)
        keys = {f.name for f in fields(Document)} - {"digest"}
        _require(data.keys() == set(_VERSION) | keys | {"content_sha256"}, "E035", "fields")
        recorded = data.pop("content_sha256")
        _require(_hex(recorded) and sha256(_json(data)).hexdigest() == recorded, "E035", "checksum")
        _require(type(data["source"]) is str and not data["source"].startswith("\ufeff"))
        tables = tuple(_record(Table, row) for row in _array(data["tables"], MAX_SHEETS))
        history = tuple(_record(Snapshot, row) for row in _array(data["history"], MAX_HISTORY))
        return Document(data["source"], data["mode"], digest, data["bom"], data["document_id"],
                        tables, _record(View, data["view"]), history)
    except RecursionError:
        raise Diagnostic("E053", detail="json_depth") from None
    except (ValueError, OverflowError):
        raise Diagnostic("E035", detail="book") from None


@contextmanager
def _operation(name):
    start = perf_counter()
    log.info("document %s started", name)
    try:
        yield
    except Diagnostic as issue:
        log.debug("document %s rejected code=%s elapsed=%.4f", name, issue.code, perf_counter()-start)
        raise
    except OSError as exc:
        log.exception("document %s I/O failed elapsed=%.4f", name, perf_counter()-start)
        raise Diagnostic("E054", detail=type(exc).__name__) from None
    except Exception:
        log.exception("document %s failed elapsed=%.4f", name, perf_counter()-start)
        raise
    log.info("document %s completed elapsed=%.4f", name, perf_counter()-start)


def _local(path, allowed):
    try:
        path = Path(path)
    except (TypeError, ValueError):
        raise Diagnostic("E035", detail="path") from None
    _require(path.suffix.casefold() in allowed, "E035", "extension")
    raw = str(path)
    _require(not raw.startswith(("\\\\", "//")) and "\0" not in raw and ":" not in raw[len(path.drive):],
             "E035", "path")
    path = path.absolute()
    _require(not path.is_reserved(), "E035", "path")
    for parent in reversed(path.parents):
        _require(not parent.is_symlink() and not parent.is_junction(), "E035", "link")
    return path


def _read(path):
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "E035", "regular_file")
    _require(info.st_size <= MAX_BYTES, "E053", "bytes")
    with path.open("rb") as file:
        _require(os.path.samestat(info, os.fstat(file.fileno())), "E041", "changed")
        raw = file.read(MAX_BYTES + 1)
    _require(len(raw) <= MAX_BYTES, "E053", "bytes")
    return raw


def _text(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Diagnostic("E001", detail="utf8") from None


def _decode(raw, suffix):
    digest = sha256(raw).hexdigest()
    text = _text(raw)
    if suffix == ".mpbook":
        return _book(text, digest)
    document = Document(text, digest=digest)
    _require(not document.source.lstrip().startswith(("{", "[")), "E035", "container")
    return document


def read_document(path) -> Document:
    """Load text without interpreting it. Only the explicit check/run paths bind a model."""
    with _operation("read"):
        target = _local(path, {".mp", ".mparam", ".mpbook"})
        return _decode(_read(target), target.suffix.casefold())


@contextmanager
def _writer_lock(target):
    # No existing sidecar is ever opened or deleted. The Windows handle deletes its own lock.
    path = target.with_name("." + target.name + ".write-lock")
    temporary = getattr(os, "O_TEMPORARY", 0)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | temporary, 0o600)
    except FileExistsError:
        raise Diagnostic("E041", detail="busy") from None
    try:
        yield
    finally:
        os.close(fd)
        if not temporary:
            path.unlink(missing_ok=True)


def _verified(file, data):
    file.write(data)
    file.flush()
    os.fsync(file.fileno())
    file.seek(0)
    _require(file.read(len(data)+1) == data, "E054", "verify")


def _backup(target, data):
    backup = target.with_name(target.name + ".bak")
    try:
        file = backup.open("x+b")
    except FileExistsError:
        backup = target.with_name(f"{target.name}.{_id()}.bak")
        file = backup.open("x+b")
    try:
        with file:
            _verified(file, data)
    except BaseException:
        backup.unlink(missing_ok=True)
        raise
    return backup


def _existing(target):
    try:
        return _read(target)
    except FileNotFoundError:
        return None


def _commit(target, data, expected_digest, overwrite):
    _require(type(data) is bytes and type(overwrite) is bool, "E052", "write_options")
    _require(len(data) <= MAX_BYTES, "E053", "bytes")
    _require(expected_digest is None or _hex(expected_digest), "E041", "expected_digest")
    digest = sha256(data).hexdigest()
    with _writer_lock(target):
        previous = _existing(target)
        if expected_digest is not None:
            _require(previous is not None and sha256(previous).hexdigest() == expected_digest,
                     "E041", "changed")
        elif previous is not None and not overwrite:
            raise Diagnostic("E041", detail="exists")
        if previous == data:
            return digest
        if previous is not None and target.suffix.casefold() == ".mpbook":
            _decode(previous, ".mpbook")  # Never downgrade an unrecognized workbook.

        backup = None
        temp = NamedTemporaryFile(dir=target.parent, prefix=".mp-", suffix=".tmp", delete=False)
        staged = Path(temp.name)
        try:
            with temp:
                _verified(temp, data)
            if previous is None:
                # Publishing a new name must fail if another writer just claimed it.
                try:
                    if os.name == "nt":
                        os.rename(staged, target)
                    else:
                        os.link(staged, target)
                except FileExistsError:
                    raise Diagnostic("E041", detail="created") from None
            else:
                backup = _backup(target, previous)
                _require(_existing(target) == previous, "E041", "changed")
                os.replace(staged, target)
                backup = None  # Keep the verified preimage of a successful replacement.
        finally:
            staged.unlink(missing_ok=True)
            if backup is not None:
                backup.unlink(missing_ok=True)
    return digest


def atomic_write(path, data: bytes, *, expected_digest=None, overwrite=False) -> str:
    """Write an explicit result export. Scripts and workbooks require save_document."""
    with _operation("export"):
        return _commit(_local(path, {".json", ".txt"}), data, expected_digest, overwrite)


def save_document(path, doc: Document, *, expected_digest=None, overwrite=False) -> Document:
    """When saving back to an open file, pass its last physical digest as expected_digest."""
    with _operation("save"):
        _require(type(doc) is Document)
        target = _local(path, {".mp", ".mparam", ".mpbook"})
        data = _encode(doc, target.suffix.casefold())
        return replace(doc, digest=_commit(target, data, expected_digest, overwrite))


def _cell(cell, row, column):
    text = cell.strip(" \t")
    span = Span(row, column)
    if not text:
        raise Diagnostic("E031", span, "cell")
    if len(text) - int(text.startswith(("+", "-"))) > 128:
        raise Diagnostic("E053", span, "field")
    if not _NUMBER.fullmatch(text):
        raise Diagnostic("E034", span, "cell")
    try:
        _finite_decimal(text)
    except ValueError:
        raise Diagnostic("E034", span, "cell") from None
    return text


def parse_table(text: str, *, delimiter=None) -> str:
    """Validate neutral CSV/TSV and render inert numeric literals with quoted column names."""
    with _operation("parse_table"):
        _require(type(text) is str, "E001", "text")
        text = text.removeprefix("\ufeff")
        _require(len(text) <= MAX_CHARS, "E053", "text")
        _require(not _CONTROL.search(text), "E001", "text")
        if delimiter is None:
            first = re.split(r"[\r\n]", text, maxsplit=1)[0]
            delimiter = "\t" if "\t" in first else ","
        _require(delimiter in (",", "\t"), "E035", "delimiter")
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
        try:
            columns = tuple(c.strip(" \t") for c in next(reader, ()))
            _headers(columns)
            names = ", ".join(f"`{name}`" for name in columns)
            lines = [f"table ({names}) ["]
            tokens = 2 * len(columns) + 4
            for line, row in enumerate(reader, 2):
                if line > MAX_ROWS + 1:
                    raise Diagnostic("E053", detail="rows")
                if len(row) != len(columns):
                    raise Diagnostic("E030", Span(line, 1), "row")
                values = [_cell(value, line, pos) for pos, value in enumerate(row, 1)]
                tokens += len(values) + sum(v.startswith(("+", "-")) for v in values)
                _require(tokens <= MAX_CELLS, "E053", "tokens")
                lines.append(" ".join(values))
        except csv.Error as exc:
            code = "E053" if "field larger" in str(exc) else "E030"
            raise Diagnostic(code, detail="csv") from None
        _require(len(lines) > 1, "E031", "rows")
        result = "\n".join([*lines, "]"])
        _require(len(result) <= MAX_CHARS, "E053", "text")
        return result


def import_table(path) -> str:
    with _operation("import_table"):
        target = _local(path, {".csv", ".tsv"})
        delimiter = "\t" if target.suffix.casefold() == ".tsv" else ","
        return parse_table(_text(_read(target)), delimiter=delimiter)
