"""Explicit per-user text-book preference, separate from the optional recent-file list."""
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path

from app_paths import resource_path

from . import documents
from .logging_api import get_logger
from .model import Diagnostic
from .recent import _path, _pairs
from .toolbox_profile import profile_root

log = get_logger(__name__)
LEGACY_617_NAME = "启动-验算合集.mp"
LEGACY_617_SHA256 = "e44ac8aa4a7842cd3ee6fe4ed5e5a109f453ef562a124944a613279bed478eb8"


@dataclass(frozen=True, slots=True)
class Startup:
    enabled: bool = False
    script: str = ""
    suite: str = ""
    digest: str | None = None

    @property
    def configured(self):
        return self.digest is not None


def _script(value):
    if not value:
        return ""
    name = _path(value)
    if Path(name).suffix.lower() not in (".mp", ".mparam"):
        raise Diagnostic("E035", detail="startup")
    return name


def settings_path():
    return profile_root()/"startup-script.json"


def settings():
    try:
        path = settings_path()
        if not path.exists():
            return Startup()
        raw = documents._read(path)
        if len(raw)>16_384:
            raise ValueError
        value = json.loads(raw.decode("utf-8"),object_pairs_hook=_pairs)
        if (not isinstance(value,dict) or value.keys() != {"format","enabled","script","suite"}
                or value["format"]!="mathParam.startup/1" or type(value["enabled"]) is not bool
                or type(value["script"]) is not str or type(value["suite"]) is not str
                or (value["enabled"] and not value["script"])):
            raise ValueError
        return Startup(value["enabled"],_script(value["script"]),_script(value["suite"]),
                       sha256(raw).hexdigest())
    except (OSError, ValueError, RecursionError) as exc:
        log.warning("invalid startup preferences type=%s",type(exc).__name__)
        raise Diagnostic("E035",detail="startup") from exc


def remember(current, *, script=None, suite=None, enabled=True):
    """Only called on a user choice. Never run, compile, or follow tablefile declarations here."""
    try:
        chosen = _script(current.script if script is None else str(Path(script).absolute()))
        archive = _script(current.suite if suite is None else str(Path(suite).absolute()))
        if not chosen and enabled:
            chosen = archive
        if enabled and not chosen:
            raise Diagnostic("E035",detail="startup")
        if enabled:
            documents.read_document(chosen)
        path = settings_path()
        path.parent.mkdir(parents=True,exist_ok=True)
        raw = json.dumps(dict(format="mathParam.startup/1",enabled=bool(enabled),script=chosen,suite=archive),
                         ensure_ascii=False,indent=2).encode("utf-8")
        digest = documents.atomic_write(path,raw,expected_digest=current.digest)
        log.info("startup preference saved enabled=%s",enabled)
        return Startup(bool(enabled),chosen,archive,digest)
    except (OSError,ValueError) as exc:
        raise Diagnostic("E054",detail="startup") from exc


def is_legacy_default_617(current):
    """Recognize only the unchanged app-managed 617 default; never modify it."""
    if not (current.configured and current.enabled and current.script and current.suite
            and Path(current.script).name == LEGACY_617_NAME):
        return False
    script = os.path.normcase(os.path.abspath(current.script))
    suite = os.path.normcase(os.path.abspath(current.suite))
    if script != suite:
        return False
    try:
        managed = (
            profile_root() / "Examples" / LEGACY_617_NAME,
            resource_path("resources/examples") / LEGACY_617_NAME,
        )
        if script not in {os.path.normcase(os.path.abspath(path)) for path in managed}:
            return False
        return documents.read_document(current.script).digest == LEGACY_617_SHA256
    except (OSError, Diagnostic):
        return False
