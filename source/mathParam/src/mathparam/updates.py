"""Signed mathParam updates. No UI, automatic execution or installer launch."""

from __future__ import annotations

from base64 import b64decode, b64encode
from hashlib import sha256
from hmac import compare_digest
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import ssl
import stat
import tempfile
from time import monotonic

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .logging_api import get_logger
from .toolbox_profile import _directory, _linked, profile_root
from .update_identity import PUBLIC_KEY, VERSION

__all__ = ["check", "verify_manifest", "download", "UpdateError", "canonical_payload"]

log = get_logger(__name__)
_HOST = "updates.yunfzk.top"
_PORT = 5007
_PATH = "/mathparam/"
MANIFEST_URL = f"https://{_HOST}:{_PORT}{_PATH}latest.json"
_MAX_MANIFEST = 128 * 1024
_MAX_SIZE = 4 * 1024**3
_CHUNK = 256 * 1024
_FIELDS = {"schema_version", "product", "version", "filename", "size", "sha256", "notes"}
_VERSION = re.compile(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}")


class UpdateError(ValueError):
    """Rejected update metadata, transport, or package. Never display untrusted server text."""


class _Verified(dict):
    """Keep the signature outside the public payload to authenticate it again on download."""

    __slots__ = ("_signature",)

    def __init__(self, payload, signature):
        super().__init__(payload)
        self._signature = signature

    def copy(self):
        return _Verified(self, self._signature)


def _require(valid, code):
    if not valid:
        raise UpdateError(code)


def _unique(items):
    result = {}
    for name, value in items:
        _require(name not in result, "duplicate_field")
        result[name] = value
    return result


def _bad_number(_):
    raise UpdateError("invalid_number")


def _version(value):
    _require(type(value) is str and _VERSION.fullmatch(value), "version")
    numbers = tuple(int(s) for s in value.split("."))
    _require(max(numbers) <= 65535, "version")
    return numbers


def _decode(value, length):
    _require(type(value) is str and len(value) == 4*((length+2)//3), "base64")
    try:
        data = b64decode(value, validate=True)
    except ValueError as exc:
        raise UpdateError("base64") from exc
    _require(len(data) == length and b64encode(data).decode("ascii") == value, "base64")
    return data


def canonical_payload(payload: dict) -> bytes:
    """The shared UTF-8 wire format, independent of the envelope's indentation or key order."""
    return json.dumps(payload, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"), sort_keys=True).encode("utf-8")


def _authenticate(payload, signature, key):
    _require(type(payload) is dict and payload.keys() == _FIELDS, "payload")
    _require(type(payload["schema_version"]) is int and payload["schema_version"] == 1, "schema")
    _require(type(payload["product"]) is str and payload["product"] == "mathParam", "product")
    version = payload["version"]
    _version(version)
    filename = payload["filename"]
    _require(type(filename) is str and filename == f"mathParam-{version}-Setup-x64.exe", "filename")
    size = payload["size"]
    _require(type(size) is int and 0 < size <= _MAX_SIZE, "size")
    digest = payload["sha256"]
    _require(type(digest) is str and re.fullmatch("[0-9a-f]{64}", digest), "sha256")
    notes = payload["notes"]
    _require(type(notes) is str and 0 < len(notes) <= _MAX_MANIFEST, "notes")
    _require(not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]|\r(?!\n)", notes), "notes")
    _require(all(line.startswith("- ") and line[2:].strip() for line in notes.splitlines()), "notes")
    try:
        public = Ed25519PublicKey.from_public_bytes(_decode(key, 32))
        public.verify(_decode(signature, 64), canonical_payload(payload))
    except (InvalidSignature, ValueError) as exc:
        raise UpdateError("signature") from exc
    return _Verified(payload, signature)


def verify_manifest(raw: bytes, public_key=PUBLIC_KEY) -> dict:
    """Verify the exact product, schema and Ed25519 signature without a version preference."""
    _require(type(raw) is bytes and 0 < len(raw) <= _MAX_MANIFEST, "manifest_size")
    try:
        envelope = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                              parse_constant=_bad_number, parse_float=_bad_number)
    except (ValueError, RecursionError) as exc:
        raise UpdateError("manifest_json") from exc
    _require(type(envelope) is dict and envelope.keys() == {"payload", "signature"}, "envelope")
    return _authenticate(envelope["payload"], envelope["signature"], public_key)


def _cancelled(cancel):
    if cancel is not None and cancel.is_set():
        raise InterruptedError("cancelled")


def _read_size(response):
    _require(response.status == 200, "http_status")
    headers = {}
    for key, value in response.getheaders():
        key = key.lower()
        if key in ("content-length", "transfer-encoding", "content-encoding", "content-range"):
            _require(key not in headers, "duplicate_header")
            headers[key] = value.strip().lower()
    _require("content-range" not in headers and headers.get("content-encoding", "identity") == "identity",
             "encoding")
    declared = headers.get("content-length")
    if "transfer-encoding" in headers:
        _require(declared is None and headers["transfer-encoding"] == "chunked", "encoding")
    if declared is None:
        return None
    _require(re.fullmatch("[0-9]{1,12}", declared), "content_length")
    return int(declared)


def _receive(filename, consume, *, size=None, cancel=None, limit_bytes=_MAX_MANIFEST):
    """One TLS origin and one GET. http.client does not follow redirects or use proxy variables."""
    limit = limit_bytes if size is None else size
    deadline = monotonic() + (30 if size is None else 7200)
    timeout = 10 if size is None else 20
    _cancelled(cancel)
    connection = HTTPSConnection(_HOST, _PORT, timeout=timeout, context=ssl.create_default_context())
    try:
        connection.request("GET", _PATH+filename, headers={
            "Accept-Encoding": "identity", "Connection": "close", "User-Agent": "mathParam/"+VERSION,
        })
        _cancelled(cancel)
        with connection.getresponse() as response:
            length = _read_size(response)
            if length is not None:
                _require(0 < length <= limit and (size is None or length == size), "size")
            total = 0
            while True:
                _cancelled(cancel)
                if monotonic() >= deadline:
                    raise TimeoutError("update_timeout")
                chunk = response.read1(min(_CHUNK, limit-total+1))
                _cancelled(cancel)
                if monotonic() >= deadline:
                    raise TimeoutError("update_timeout")
                if not chunk:
                    break
                total += len(chunk)
                _require(total <= limit, "size")
                consume(chunk)
            _require(length is None or total == length, "content_length")
            _require(size is None or total == size, "size")
    finally:
        connection.close()


def check() -> dict | None:
    """Fetch only the signed manifest. Never create a cache, fetch or start an installer."""
    current = _version(VERSION)
    data = bytearray()
    _receive("latest.json", data.extend)
    payload = verify_manifest(bytes(data), PUBLIC_KEY)
    newer = _version(payload["version"]) > current
    log.info("update manifest verified version=%s newer=%s", payload["version"], newer)
    return payload if newer else None


def _folder(path, original):
    _directory(path)
    _require(os.path.samestat(path.lstat(), original), "cache_changed")


def _regular(info, original):
    _require(stat.S_ISREG(info.st_mode) and not _linked(info) and info.st_nlink == 1
             and os.path.samestat(info, original), "file_changed")


def _verify_file(path, identity, payload, cancel):
    info = path.lstat()
    _regular(info, identity)
    _require(info.st_size == payload["size"], "size")
    digest = sha256()
    with path.open("rb") as stream:
        _regular(os.fstat(stream.fileno()), identity)
        count = 0
        while True:
            _cancelled(cancel)
            chunk = stream.read(min(_CHUNK, payload["size"]-count+1))
            if not chunk:
                break
            count += len(chunk)
            _require(count <= payload["size"], "size")
            digest.update(chunk)
    _require(count == payload["size"] and compare_digest(digest.hexdigest(), payload["sha256"]), "digest")
    _regular(path.lstat(), identity)


def _cleanup(folder, original, path, identity):
    """Never recurse, remove another run's files, or follow a replaced cache directory."""
    try:
        _folder(folder, original)
        if path is not None and identity is not None:
            try:
                item = path.lstat()
            except FileNotFoundError:
                pass
            else:
                if not _linked(item) and os.path.samestat(item, identity):
                    path.unlink()
        folder.rmdir()
    except Exception:
        log.warning("update cleanup refused or unavailable", exc_info=True)


def download(payload: dict, progress, cancel) -> Path:
    """Save a verified package to an isolated user directory. The caller decides what to do next."""
    _cancelled(cancel)
    _require(isinstance(payload, _Verified), "signature_required")
    signed = _authenticate(dict(payload), payload._signature, PUBLIC_KEY)
    _require(_version(signed["version"]) >= _version(VERSION), "downgrade")
    expected = signed["size"]
    if progress is not None:
        progress(0, expected)
    _cancelled(cancel)
    parent = _directory(profile_root() / "updates")
    parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    _directory(parent)
    folder = Path(tempfile.mkdtemp(prefix="package-", dir=parent))
    original = folder.lstat()
    path = identity = None
    complete = False
    try:
        _folder(folder, original)
        target = folder / signed["filename"]
        path = folder / "download.part"
        with path.open("xb") as output:
            identity = os.fstat(output.fileno())
            _regular(path.lstat(), identity)
            digest = sha256()
            done = 0

            def receive(chunk):
                nonlocal done
                if output.write(chunk) != len(chunk):
                    raise OSError("short_write")
                digest.update(chunk)
                done += len(chunk)
                if progress is not None and done < expected:
                    progress(done, expected)

            _receive(signed["filename"], receive, size=expected, cancel=cancel)
            _require(compare_digest(digest.hexdigest(), signed["sha256"]), "digest")
            output.flush()
            os.fsync(output.fileno())
        _cancelled(cancel)
        _folder(folder, original)
        _regular(path.lstat(), identity)
        if os.name == "nt":
            # Windows rename fails if a foreign file already owns the target.
            os.rename(path, target)
        else:
            os.link(path, target, follow_symlinks=False)
            path.unlink()
        path = target
        if progress is not None:
            progress(done, expected)
        _cancelled(cancel)
        _folder(folder, original)
        _verify_file(path, identity, signed, cancel)
        _cancelled(cancel)
        complete = True
        log.info("verified update downloaded version=%s bytes=%d", signed["version"], done)
        return target
    finally:
        if not complete:
            _cleanup(folder, original, path, identity)
