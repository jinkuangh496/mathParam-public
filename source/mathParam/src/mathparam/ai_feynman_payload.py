"""Immutable Windows AI Feynman runtime used by mathParam at runtime."""

import json
import os
from hashlib import sha256
from pathlib import Path, PurePosixPath
import stat
from typing import NamedTuple
from zipfile import ZipFile

from .pysr_payload import PayloadIntegrityError, file_fingerprint, safe_member


RELATIVE_BUNDLE = Path('resources/ai_feynman/aifeynman-win-x64.zip')
LEGACY_BUILD_BUNDLE = Path('build/ai-feynman-runtime') / RELATIVE_BUNDLE.name
BUILD_BUNDLE = LEGACY_BUILD_BUNDLE.parent / 'slim-1' / RELATIVE_BUNDLE.name
INVENTORY = 'inventory.json'
INVENTORY_SHA256 = '2314791836c6ad913953cb3d8ea3a8f58f67406cb84cf43f40a370d990fa293a'
BUNDLE_SHA256 = 'efd911902b72cd45ca285bfa945a9a09bd71485f6de0622eeb284111ccefec27'


class BundleIdentity(NamedTuple):
    sha256: str
    inventory_sha256: str


_SUPPORTED_BUNDLES = {
    BUNDLE_SHA256: INVENTORY_SHA256,
    '76413d55326c160c83cfe5592ad160db0872a3bb6a67c7364673b4cb2fa74101':
        'd5e31b2f74e319f673ac2362c7fc2ae93d745aa3e18eed15d2ea7f2a5a4728be',
}
_SUPPORTED_INVENTORIES = frozenset(_SUPPORTED_BUNDLES.values())


def extended_path(path):
    """Give Windows file APIs a fully qualified, long-path-safe name."""
    if os.name != 'nt':
        return Path(path)
    absolute = os.path.abspath(path)
    if absolute.startswith('\\\\?\\'):
        return Path(absolute)
    if absolute.startswith('\\\\'):
        return Path('\\\\?\\UNC\\' + absolute[2:])
    return Path('\\\\?\\' + absolute)


def _no_check():
    pass


def _read_inventory(stream, *, expected=None):
    raw = stream.read(8 * 1024 * 1024 + 1)
    digest = sha256(raw).hexdigest()
    if digest not in _SUPPORTED_INVENTORIES or (expected is not None and digest != expected):
        raise PayloadIntegrityError('AI Feynman inventory digest mismatch')
    return raw, json.loads(raw)


def inspect_bundle(bundle, *, check=_no_check, destination=None):
    """Identify a pinned ZIP, optionally extracting into an empty private directory.

    The caller owns the staging directory and discards it if extraction fails.
    The check callback can raise to cancel verification or extraction.
    """
    check()
    with extended_path(bundle).open('rb') as stream:
        digest = file_fingerprint(stream, check)
        expected = _SUPPORTED_BUNDLES.get(digest)
        if expected is None:
            raise PayloadIntegrityError('AI Feynman archive digest mismatch')
        identity = BundleIdentity(digest, expected)
        if destination is None:
            return identity
        destination = extended_path(destination)
        destination.mkdir(parents=True, exist_ok=True)
        _require_regular(destination, directory=True)
        if any(destination.iterdir()):
            raise PayloadIntegrityError('AI Feynman extraction directory is not empty')
        with ZipFile(stream) as archive:
            with archive.open(INVENTORY) as inventory:
                raw, files = _read_inventory(inventory, expected=identity.inventory_sha256)
            for name, (size, expected) in files.items():
                check()
                member = archive.getinfo(name)
                if member.file_size != size:
                    raise PayloadIntegrityError('AI Feynman member size mismatch')
                target = destination / safe_member(name)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, target.open('xb') as output:
                    if file_fingerprint(source, check, output) != expected:
                        raise PayloadIntegrityError('AI Feynman member digest mismatch')
        with (destination / INVENTORY).open('xb') as output:
            output.write(raw)
    return identity


def _require_regular(path, *, directory=False):
    try:
        status = path.lstat()
    except FileNotFoundError:
        raise PayloadIntegrityError('AI Feynman cache is incomplete') from None
    expected_type = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected_type(status.st_mode) or (
        getattr(status, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise PayloadIntegrityError('AI Feynman cache contains an unexpected entry type')
    return status


def cache_inventory_sha256(directory):
    directory = extended_path(directory)
    _require_regular(directory, directory=True)
    inventory = directory / INVENTORY
    _require_regular(inventory)
    with inventory.open('rb') as stream:
        raw, _ = _read_inventory(stream)
    return sha256(raw).hexdigest()


def verify_cache(directory, check=_no_check):
    """Verify the extracted tree, including each file's bytes and absence of extras."""
    directory = extended_path(directory)
    check()
    _require_regular(directory, directory=True)
    inventory = directory / INVENTORY
    _require_regular(inventory)
    with inventory.open('rb') as stream:
        _, files = _read_inventory(stream)
    directories = {parent.as_posix() for name in files for parent in PurePosixPath(name).parents}
    pending = [directory]
    while pending:
        for path in pending.pop().iterdir():
            check()
            name = path.relative_to(directory).as_posix()
            if name == INVENTORY:
                continue
            if name in directories:
                _require_regular(path, directory=True)
                pending.append(path)
                continue
            if name not in files:
                raise PayloadIntegrityError('AI Feynman cache contains an unexpected entry')
            size, expected = files.pop(name)
            if _require_regular(path).st_size != size:
                raise PayloadIntegrityError('AI Feynman cache file size mismatch')
            with path.open('rb') as source:
                if file_fingerprint(source, check) != expected:
                    raise PayloadIntegrityError('AI Feynman cache file digest mismatch')
    if files:
        raise PayloadIntegrityError('AI Feynman cache is incomplete')
