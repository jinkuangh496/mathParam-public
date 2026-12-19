"""Validate a release-bound optional package list and compare actual installed files."""
from __future__ import annotations
import hashlib
import json
import os
import stat
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import re

from . import updates as u
from .logging_api import get_logger

log = get_logger(__name__)
IDS = ("pysr", "aifeynman", "python")
LIMIT = 2 * 1024**2
DOMAIN = b"mathParam.components.v1\0"
ANCHORS = {
    "pysr": "resources/pysr/pysr-win-x64.zip",
    "aifeynman": "resources/ai_feynman/aifeynman-win-x64.zip",
    "python": "python-runtime/runtime.json",
}


def group(path):
    if path.startswith("python-runtime/"):
        return "python"
    if path.startswith("resources/pysr/") or path == "third-party/Julia-sources.zip":
        return "pysr"
    if path.startswith(("resources/ai_feynman/", "third-party/Intel/")):
        return "aifeynman"
    return "core"


@dataclass(frozen=True)
class Part:
    id: str
    size: int
    sha256: str
    files: tuple

    @property
    def filename(self):
        return f"{self.id}-{self.sha256}.7z"


@dataclass(frozen=True)
class Choice:
    part: Part
    state: str


def _hash(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value)


def parse(data, release):
    u._require(type(data) is dict and set(data) == {"product", "schema", "version", "base", "parts"}
               and type(data["schema"]) is int and data["schema"] == 1
               and data["product"] == "mathParam" and data["version"] == release["version"]
               and data["base"] == release["sha256"], "component_release")
    u._require(type(data["parts"]) is dict and set(data["parts"]) == set(IDS), "component_set")
    result = []
    for key in IDS:
        item = data["parts"][key]
        u._require(type(item) is dict and set(item) == {"size", "sha256", "files"}
                   and type(item["size"]) is int and 0 < item["size"] <= u._MAX_SIZE
                   and _hash(item["sha256"]) and type(item["files"]) is dict
                   and ANCHORS[key] in item["files"], "component_metadata")
        seen = set()
        for name, checksum in item["files"].items():
            u._require(type(name) is str and group(name) == key and _hash(checksum)
                       and not re.search(r'[\x00-\x1f\\:*?"<>|]', name)
                       and PurePosixPath(name).as_posix() == name
                       and all(not s.endswith((" ", ".")) and not Path(s).is_reserved()
                               for s in name.split("/"))
                       and name.casefold() not in seen, "component_path")
            seen.add(name.casefold())
        result.append(Part(key, item["size"], item["sha256"], tuple(item["files"].items())))
    return tuple(result)


def verify(raw, release, public_key=None):
    u._require(isinstance(raw, bytes) and 0 < len(raw) <= LIMIT, "component_size")
    try:
        env = json.loads(raw.decode("utf8"), object_pairs_hook=u._unique,
                         parse_float=u._bad_number, parse_constant=u._bad_number)
        u._require(type(env) is dict and set(env) == {"payload", "signature"}, "component_envelope")
        key = u.Ed25519PublicKey.from_public_bytes(u._decode(u.PUBLIC_KEY if public_key is None else public_key, 32))
        key.verify(u._decode(env["signature"], 64), DOMAIN + u.canonical_payload(env["payload"]))
        return parse(env["payload"], release)
    except (ValueError, TypeError, u.InvalidSignature, RecursionError) as exc:
        raise u.UpdateError("component_signature") from exc


def _inspect(root, entries, cancel):
    checked = set()
    states = set()
    for name, expected in entries:
        u._cancelled(cancel)
        target = root
        try:
            for segment in name.split("/"):
                target /= segment
                if target in checked:
                    continue
                info = target.lstat()
                if u._linked(info):
                    raise u.UpdateError("component_link")
                if stat.S_ISDIR(info.st_mode):
                    checked.add(target)
            if not stat.S_ISREG(info.st_mode):
                return {"changed"}
            with target.open("rb") as stream:
                u._regular(os.fstat(stream.fileno()), info)
                h = hashlib.sha256()
                while chunk := stream.read(1024 ** 2):
                    u._cancelled(cancel)
                    h.update(chunk)
            if h.hexdigest() != expected:
                return {"changed"}
            states.add("current")
        except FileNotFoundError:
            states.add("absent")
        if len(states) > 1:
            return {"changed"}
    return states


def status(root, part, cancel=None):
    """Old full installations need no migration marker. Hash files off the GUI thread."""
    if u._linked(root.lstat()):
        raise u.UpdateError("component_root")
    if len(part.files) < 64:
        states = _inspect(root, part.files, cancel)
    else:
        # The independent Python runtime has several thousand small files.
        with ThreadPoolExecutor(max_workers=8) as pool:
            jobs = [pool.submit(_inspect, root, part.files[i::8], cancel) for i in range(8)]
            states = set().union(*(job.result() for job in jobs))
    return next(iter(states)) if len(states) == 1 else "changed"


def prepare(release, root, cancel):
    """Only post-1.2 versions use the component channel. Missing catalogs fail closed."""
    if u._version(release["version"]) <= (1, 2, 0):
        return None
    log.info("checking component inventory version=%s", release["version"])
    raw = bytearray()
    u._receive(f"components/{release['version']}.json", raw.extend, cancel=cancel, limit_bytes=LIMIT)
    parts = verify(bytes(raw), release)
    choices = tuple(Choice(p, status(root, p, cancel)) for p in parts)
    log.info("component comparison %s", [(x.part.id,x.state) for x in choices])
    return bytes(raw), choices


def download(release, raw, selected, progress, cancel):
    """Stage selected archives next to the verified installer, before closing the app."""
    parts = verify(raw, release)
    u._require(set(selected) <= set(IDS) and len(selected) == len(set(selected)), "component_selection")
    queue = [p for p in parts if p.id in selected]
    total = release["size"] + sum(p.size for p in queue)
    log.info("downloading update bytes=%s components=%s", total, selected)
    done = 0
    def report(count, size):
        progress(done + count, total)
    setup = u.download(release, report, cancel)
    done += release["size"]
    folder = setup.parent
    original = folder.lstat()
    setup_id = setup.lstat()
    staged = []
    try:
        for p in queue:
            u._folder(folder, original)
            dst = folder / p.filename
            with dst.open("xb") as f:
                identity = os.fstat(f.fileno())
                staged.append((dst,identity))
                count = 0
                def write(block):
                    nonlocal count
                    u._require(f.write(block) == len(block), "component_write")
                    count += len(block)
                    report(count, p.size)
                u._receive("components/" + p.filename, write, size=p.size, cancel=cancel)
            u._verify_file(dst, identity, {"size":p.size,"sha256":p.sha256}, cancel)
            done += p.size
        u._cancelled(cancel)
        log.info("update files verified bytes=%s", done)
        return setup
    except Exception:
        for dst, identity in staged:
            try:
                u._folder(folder, original)
                u._regular(dst.lstat(), identity)
                dst.unlink()
            except (OSError, u.UpdateError):
                log.warning("unable to clean staged component", exc_info=True)
        u._cleanup(folder, original, setup, setup_id)
        raise
