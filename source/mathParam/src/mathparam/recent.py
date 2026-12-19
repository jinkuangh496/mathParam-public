"""Opt-in local model paths. Listing and clearing never touch the referenced files."""
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile
from time import perf_counter

from .documents import _verified, _writer_lock
from .logging_api import get_logger
from .model import Diagnostic
from .toolbox_profile import _directory, _linked, profile_root

log = get_logger(__name__)
_MAX_FILES = 12
_MAX_BYTES = 64 * 1024


@dataclass(frozen=True, slots=True)
class Recent:
    enabled: bool = False
    paths: tuple[str, ...] = ()
    digest: str | None = None


def _path(value):
    """Lexical checks only. Do not resolve, stat or open a potentially stale path."""
    if (type(value) is not str or not 1 <= len(value) <= 2048 or value.startswith(("\\\\", "//"))
            or any(ord(ch) < 32 for ch in value)):
        raise ValueError
    path = Path(value)
    if (not path.is_absolute() or path.suffix.lower() not in (".mp", ".mparam", ".mpbook")
            or path.is_reserved() or ".." in path.parts or ":" in value[len(path.drive):]
            or any(part.endswith((" ", ".")) for part in path.parts[1:])):
        raise ValueError
    if "__compiled__" not in globals() and path.is_relative_to(Path(__file__).resolve().parents[3] / "review"):
        raise ValueError
    return str(path)


def _pairs(entries):
    if len(dict(entries)) != len(entries):
        raise ValueError
    return dict(entries)


def _load(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return Recent()
    if _linked(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _MAX_BYTES:
        raise Diagnostic("E035", detail="recent")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(info, opened) or opened.st_nlink != 1:
            raise Diagnostic("E041")
        data = stream.read(_MAX_BYTES+1)
    if len(data) != info.st_size:
        raise Diagnostic("E041")
    value = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs)
    if (type(value) is not dict or set(value) != {"format", "version", "enabled", "files"}
            or value["format"] != "mathParam.recent" or type(value["version"]) is not int
            or value["version"] != 1 or type(value["enabled"]) is not bool
            or type(value["files"]) is not list or len(value["files"]) > _MAX_FILES
            or not value["enabled"] and value["files"]):
        raise ValueError
    paths = tuple(_path(name) for name in value["files"])
    if len(set(map(os.path.normcase, paths))) != len(paths):
        raise ValueError
    return Recent(value["enabled"], paths, sha256(data).hexdigest())


def read_recent():
    try:
        return _load(profile_root() / "recent-models.json")
    except (OSError, ValueError, RecursionError) as exc:
        log.warning("recent models unavailable type=%s", type(exc).__name__)
        raise Diagnostic("E035", detail="recent") from exc


def update_recent(action, *, expected=None, model=None):
    """Compare revisions under the writer lock. Never create a history backup of paths."""
    started = perf_counter()
    try:
        root = profile_root()
        path = root / "recent-models.json"
        before = _load(path)
        if action == "record" and not before.enabled:
            return before
        if action not in ("record", "enable", "disable", "remove", "clear"):
            raise Diagnostic("E052")
        root.mkdir(parents=True, exist_ok=True)
        _directory(root)
        with _writer_lock(path):
            current = _load(path)
            if action != "record" and current.digest != expected:
                raise Diagnostic("E041")
            if action == "record" and not current.enabled:
                return current
            active = (current.enabled or action == "enable") and action != "disable"
            paths = () if action == "clear" or not active else current.paths
            if action in ("record", "remove"):
                name = _path(str(model))
                paths = tuple(v for v in paths if os.path.normcase(v) != os.path.normcase(name))
                if action == "record":
                    paths = (name, *paths)[:_MAX_FILES]
            if (active, paths) == (current.enabled, current.paths):
                return current
            payload = dict(format="mathParam.recent", version=1, enabled=active, files=paths)
            data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if len(data) > _MAX_BYTES:
                raise Diagnostic("E053")
            temp = NamedTemporaryFile(mode="w+b", dir=root, prefix=".recent-", delete=False)
            staged = Path(temp.name)
            try:
                with temp:
                    _verified(temp, data)
                if _load(path).digest != current.digest:
                    raise Diagnostic("E041")
                if current.digest is None and os.name == "nt":
                    os.rename(staged, path)
                else:
                    os.replace(staged, path)
            finally:
                staged.unlink(missing_ok=True)
            return Recent(active, paths, sha256(data).hexdigest())
    except (OSError, ValueError, RecursionError) as exc:
        log.warning("recent model update failed type=%s", type(exc).__name__)
        raise Diagnostic("E054", detail="recent") from exc
    finally:
        log.debug("recent operation action=%s elapsed=%.5f", action, perf_counter()-started)
