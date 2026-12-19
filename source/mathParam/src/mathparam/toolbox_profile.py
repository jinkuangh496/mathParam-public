"""Per-user registration of the closed, built-in calibration toolbox.

No package, model, module, or script is read from the profile. All public reads
are passive, including when the profile directory has never been created.
"""
from dataclasses import dataclass
from functools import wraps
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys
from tempfile import NamedTemporaryFile
from time import perf_counter
from uuid import uuid4

from app_paths import resource_path
from .documents import _verified, _writer_lock
from .logging_api import get_logger
from .model import Diagnostic
from .toolbox import require_toolbox


log = get_logger(__name__)
_FILE = "toolboxes.json"
_LIMIT = 4096
_ID = "calibration"
_FORMAT = "mathParam.toolboxes"
_TRANSITIONS = {
    "builtin": {"install": "enabled", "disable": "disabled", "uninstall": "uninstalled"},
    "enabled": {"disable": "disabled", "uninstall": "uninstalled", "restore": "builtin"},
    "disabled": {"enable": "enabled", "uninstall": "uninstalled", "restore": "builtin"},
    "uninstalled": {"install": "enabled", "restore": "builtin"},
}
_DAMAGED = "toolbox_profile_damaged"


@dataclass(frozen=True, slots=True)
class ToolboxProfile:
    state: str
    digest: str | None
    name: str = _ID
    version: int = 1
    protocol: int = 1

    @property
    def enabled(self) -> bool:
        return self.state in ("builtin", "enabled")

    @property
    def installed(self) -> bool:
        return self.state != "uninstalled"

    @property
    def disabled_toolboxes(self) -> tuple[str, ...]:
        return () if self.enabled else (self.name,)

    @property
    def actions(self) -> tuple[str, ...]:
        return tuple(_TRANSITIONS[self.state])


def _operation(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        start = perf_counter()
        log.debug("toolbox %s started", fn.__name__)
        try:
            result = fn(*args, **kwargs)
        except Diagnostic as issue:
            log.debug("toolbox %s rejected code=%s detail=%s elapsed=%.5f",
                      fn.__name__, issue.code, issue.detail, perf_counter()-start)
            raise
        except OSError as exc:
            log.exception("toolbox %s I/O failed elapsed=%.5f", fn.__name__, perf_counter()-start)
            raise Diagnostic("E054", detail="toolbox_profile_io") from exc
        except Exception:
            log.exception("toolbox %s failed elapsed=%.5f", fn.__name__, perf_counter()-start)
            raise
        log.debug("toolbox %s complete state=%s elapsed=%.5f",
                  fn.__name__, getattr(result, "state", ""), perf_counter()-start)
        return result
    return run


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _directory(value) -> Path:
    try:
        path = Path(value)
        raw = str(path)
        if (not path.is_absolute() or path == path.parent or raw.startswith(("\\\\", "//"))
                or ".." in path.parts or ":" in raw[len(path.drive):] or "\0" in raw
                or any(component.endswith((" ", ".")) for component in path.parts[1:])):
            raise ValueError
        if "__compiled__" in globals() or getattr(sys, "frozen", False) or hasattr(sys, "_MEIPASS"):
            if path.is_relative_to(resource_path("")) or path.is_relative_to(Path(sys.executable).parent):
                raise ValueError
        else:
            repository = Path(__file__).resolve().parents[4]
            if path.is_relative_to(repository) and not path.is_relative_to(repository / "test-output"):
                raise ValueError
        for parent in (*reversed(path.parents), path):
            if parent.is_reserved():
                raise ValueError
            try:
                info = parent.lstat()
            except FileNotFoundError:
                continue
            if _linked(info) or not stat.S_ISDIR(info.st_mode):
                raise ValueError
    except (TypeError, ValueError, OverflowError) as exc:
        raise Diagnostic("E035", detail="toolbox_profile_path") from exc
    return path


@_operation
def profile_root() -> Path:
    """Match the application's user-data convention without calling mkdir."""
    if os.name == "nt":
        parent = os.environ["LOCALAPPDATA"] if "LOCALAPPDATA" in os.environ else Path.home()
    else:
        parent = os.environ["XDG_DATA_HOME"] if "XDG_DATA_HOME" in os.environ else Path.home() / ".local/share"
    return _directory(Path(parent) / "mathParam")


def _path(user_dir):
    return (profile_root() if user_dir is None else _directory(user_dir)) / _FILE


def _read(path):
    _directory(path.parent)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if _linked(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise Diagnostic("E035", detail="toolbox_profile_file")
    if info.st_size > _LIMIT:
        raise Diagnostic("E053", detail="toolbox_profile_size")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(info, opened) or opened.st_nlink != 1:
            raise Diagnostic("E041", detail="toolbox_profile_changed")
        raw = stream.read(_LIMIT+1)
    if len(raw) > _LIMIT:
        raise Diagnostic("E053", detail="toolbox_profile_size")
    if len(raw) != info.st_size:
        raise Diagnostic("E041", detail="toolbox_profile_changed")
    return raw


def _json(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _encode(state):
    # A fresh revision makes a disable/enable cycle visible to a stale writer.
    record = dict(format=_FORMAT, schema=1, name=_ID, version=1, protocol=1, state=state,
                  revision=uuid4().hex)
    return _json({**record, "checksum": sha256(_json(record)).hexdigest()}) + b"\n"


def _unique(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("duplicate field")
    return record


def _decode(raw):
    if raw is None:
        return ToolboxProfile("builtin", None)
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError) as exc:
        raise Diagnostic("E035", detail=_DAMAGED) from exc
    # Never turn a foreign document or a new schema into an older local profile.
    if type(data) is not dict or data.get("format") != _FORMAT or data.get("name") != _ID:
        raise Diagnostic("E035", detail="toolbox_profile_identity")
    if any(type(data.get(key)) is not int or data[key] != 1 for key in ("schema", "version", "protocol")):
        raise Diagnostic("E035", detail="toolbox_profile_version")
    checksum = data.pop("checksum", None)
    if (data.keys() != {"format", "schema", "name", "version", "protocol", "revision", "state"}
            or type(data["state"]) is not str or data["state"] not in _TRANSITIONS
            or type(data["revision"]) is not str or not re.fullmatch("[a-f0-9]{32}", data["revision"])
            or checksum != sha256(_json(data)).hexdigest()):
        raise Diagnostic("E035", detail=_DAMAGED)
    return ToolboxProfile(data["state"], sha256(raw).hexdigest())


@_operation
def read_profile(user_dir=None) -> ToolboxProfile:
    """Strict read. Absence alone selects the default bundled capability."""
    require_toolbox(_ID, version=1, protocol=1)
    return _decode(_read(_path(user_dir)))


def disabled_toolboxes(user_dir=None) -> tuple[str, ...]:
    """Fail closed for this optional capability while leaving ordinary models available."""
    try:
        return read_profile(user_dir).disabled_toolboxes
    except Diagnostic as issue:
        log.warning("toolbox disabled after profile rejection code=%s detail=%s", issue.code, issue.detail)
        return (_ID,)


def _check_revision(raw, expected):
    if raw is None:
        if expected is None:
            return
    elif type(expected) is str and sha256(raw).hexdigest() == expected:
        return
    raise Diagnostic("E041", detail="toolbox_profile_changed")


def _preserve(path, raw):
    folder = _directory(path.parent / "toolbox-recovery")
    folder.mkdir(exist_ok=True)
    _directory(folder)
    copy = NamedTemporaryFile(dir=folder, prefix="toolboxes-", suffix=".bak", delete=False)
    try:
        with copy:
            _verified(copy, raw)
        if _read(Path(copy.name)) != raw:
            raise Diagnostic("E054", detail="toolbox_backup")
    except BaseException:
        Path(copy.name).unlink(missing_ok=True)
        raise
    log.info("preserved damaged toolbox registration bytes=%d", len(raw))


def _write(path, raw, state, *, preserve=False):
    """Publish only a complete, verified local registration, never an executable payload."""
    data = _encode(state)
    updated = _decode(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    _directory(path.parent)
    with _writer_lock(path):
        if _read(path) != raw:
            raise Diagnostic("E041", detail="toolbox_profile_changed")
        if preserve:
            _preserve(path, raw)
        staged = NamedTemporaryFile(dir=path.parent, prefix=".toolboxes-", suffix=".tmp", delete=False)
        try:
            with staged:
                _verified(staged, data)
            temp = Path(staged.name)
            if _read(temp) != data:
                raise Diagnostic("E054", detail="toolbox_profile_verify")
            if _read(path) != raw:
                raise Diagnostic("E041", detail="toolbox_profile_changed")
            if raw is not None:
                os.replace(temp, path)
            elif os.name == "nt":
                os.rename(temp, path)  # Windows rename refuses an existing destination.
            else:
                os.link(temp, path)
        except FileExistsError as exc:
            raise Diagnostic("E041", detail="toolbox_profile_changed") from exc
        finally:
            Path(staged.name).unlink(missing_ok=True)
    log.info("toolbox registration saved state=%s", state)
    return updated


@_operation
def update_profile(action, *, expected_digest, user_dir=None, name=_ID, version=1, protocol=1) -> ToolboxProfile:
    """Apply an explicit local operation to the exact revision previously inspected."""
    require_toolbox(name, version=version, protocol=protocol)
    if type(action) is not str or not any(action in choices for choices in _TRANSITIONS.values()):
        raise Diagnostic("E052", detail="toolbox_action")
    path = _path(user_dir)
    raw = _read(path)
    _check_revision(raw, expected_digest)
    current = _decode(raw)
    if action not in current.actions:
        raise Diagnostic("E050", detail="toolbox_transition")
    return _write(path, raw, _TRANSITIONS[current.state][action])


@_operation
def recovery_digest(user_dir=None) -> str:
    """Read-only eligibility check. No recovery of links, oversized files or other versions."""
    raw = _read(_path(user_dir))
    try:
        _decode(raw)
    except Diagnostic as issue:
        if issue.detail == _DAMAGED:
            return sha256(raw).hexdigest()
        raise
    raise Diagnostic("E050", detail="toolbox_recovery_unnecessary")


@_operation
def recover_profile(*, expected_digest, confirmed=False, user_dir=None) -> ToolboxProfile:
    """Preserve the confirmed damaged bytes separately before restoring the bundled default."""
    if confirmed is not True:
        raise Diagnostic("E041", detail="toolbox_recovery_consent")
    require_toolbox(_ID, version=1, protocol=1)
    path = _path(user_dir)
    raw = _read(path)
    if raw is None or type(expected_digest) is not str:
        raise Diagnostic("E041", detail="toolbox_profile_changed")
    _check_revision(raw, expected_digest)
    if recovery_digest(path.parent) != expected_digest:
        raise Diagnostic("E041", detail="toolbox_profile_changed")
    return _write(path, raw, "builtin", preserve=True)
