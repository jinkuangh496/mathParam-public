"""Resolve and provision mathParam's pinned offline Windows PySR runtime."""

import errno
from contextlib import ExitStack, contextmanager
from functools import partial
import json
from pathlib import Path
import os
import re
from shutil import rmtree
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from uuid import uuid4
from zipfile import BadZipFile
from zlib import error as ArchiveDecodeError

from app_paths import resource_path, user_data_path
from .logging_api import get_logger
from .pysr_payload import (
    INVENTORY_SHA256, LEGACY_INVENTORY_SHA256, RELATIVE_BUNDLE, PayloadIntegrityError,
    bundle_inventory_sha256, cache_fingerprint, inspect_bundle, read_inventory, verify_cache,
)


log = get_logger(__name__)
_DAMAGED = (PayloadIntegrityError, BadZipFile, ArchiveDecodeError, KeyError, EOFError)
_DAMAGED_CACHE = (*_DAMAGED, FileNotFoundError, NotADirectoryError)
_VERIFY_SCHEMA = 1
_GENERATION = re.compile(r'runtime|r-[a-f0-9]{12}')
_DEPOT = re.compile(r'depot|d-[a-f0-9]{12}')
@contextmanager
def _cache_lock(path, check, *, wait=True):
    import msvcrt

    with path.open('a+b') as stream:
        while True:
            check()
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                if exc.errno != errno.EACCES:
                    raise
                if not wait:
                    yield False
                    return
                sleep(0.1)
            else:
                break
        try:
            yield True
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def _read_small(path):
    try:
        if path.is_symlink() or path.is_junction():
            return ''
        with path.open(encoding='ascii') as stream:
            return stream.read(512)
    except (FileNotFoundError, UnicodeError):
        return ''


def _selected(root, pointer, pattern, default):
    name = _read_small(root / pointer).strip()
    return root / (name if pattern.fullmatch(name) else default)


def _replace_text(path, value):
    stage = path.with_name(f'{path.name}.{uuid4().hex}.tmp')
    try:
        with stage.open('x', encoding='ascii') as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        stage.replace(path)
    finally:
        stage.unlink(missing_ok=True)


def _remove_private_directory(path, *, retry=False):
    if path.is_dir() and not path.is_symlink() and not path.is_junction():
        for attempt in range(8 if retry else 1):
            if attempt:
                sleep(0.05)
            rmtree(path, ignore_errors=True)
            if not path.is_dir():
                return


@contextmanager
def private_work_directory(root, prefix, check):
    """Create a leased work directory and remove stale work from exited processes."""
    if os.name != 'nt':
        with TemporaryDirectory(prefix=prefix, dir=root) as temporary:
            yield Path(temporary)
        return
    root = Path(root)
    with _cache_lock(root / f'.{prefix}work.lock', check):
        for path in root.glob(prefix + '*'):
            check()
            if (not re.fullmatch('[a-f0-9]{32}', path.name[len(prefix):])
                    or not path.is_dir() or path.is_symlink() or path.is_junction()):
                continue
            try:
                with _cache_lock(path / 'lease.lock', check, wait=False) as stale:
                    pass
                if stale:
                    _remove_private_directory(path)
            except (FileNotFoundError, PermissionError):
                continue
        directory = root / (prefix + uuid4().hex)
        directory.mkdir()
        lease = _cache_lock(directory / 'lease.lock', check)
        try:
            lease.__enter__()
        except BaseException:
            _remove_private_directory(directory)
            raise
    try:
        yield directory
    finally:
        lease.__exit__(None, None, None)
        # Windows may still be releasing native descendants' file handles.
        _remove_private_directory(directory, retry=True)


def _verify_marker(payload, fingerprint, inventory_sha256=INVENTORY_SHA256):
    return json.dumps([_VERIFY_SCHEMA, inventory_sha256, payload.name, fingerprint])


def _verified(cache, payload, check, *, force=False, fingerprint_payload=cache_fingerprint,
              verify_payload=verify_cache, inventory_sha256=INVENTORY_SHA256):
    marker = cache / 'verified.json'
    before = fingerprint_payload(payload, check)
    expected = _verify_marker(payload, before, inventory_sha256)
    if not force and before and _read_small(marker) == expected:
        return True
    verify_payload(payload, check)
    if before:
        if fingerprint_payload(payload, check) != before:
            raise PayloadIntegrityError('runtime cache changed during verification')
        _replace_text(marker, expected)
    return False


def _cached_runtime(cache, inventory, check, repair_depot, started):
    for directory in cache.glob('prepare-*'):
        check()
        _remove_private_directory(directory)
    payload = _selected(cache, 'active', _GENERATION, 'runtime')
    if not (payload.exists() or payload.is_symlink()):
        return None
    inventory_reader = partial(read_inventory, inventory_sha256=inventory)
    try:
        warm = _verified(
            cache, payload, check, force=repair_depot is not None,
            fingerprint_payload=partial(cache_fingerprint, inventory_reader=inventory_reader),
            verify_payload=partial(verify_cache, inventory_reader=inventory_reader),
            inventory_sha256=inventory,
        )
    except _DAMAGED_CACHE:
        log.warning('PySR 运行库缓存校验失败，重新准备 inventory=%s', inventory[:12])
        return None
    state = _runtime_state(cache, payload)
    if repair_depot is not None and active_depot(state) == repair_depot:
        depot = state / f'd-{uuid4().hex[:12]}'
        depot.mkdir()
        _replace_text(state / 'depot-active', depot.name)
    log.info('PySR 运行库缓存验证通过 inventory=%s cached=%s elapsed=%.3fs',
             inventory[:12], warm, perf_counter() - started)
    return payload, state


def resolve_pysr_runtime(check, *, repair_depot=None):
    """Return immutable payload and separate writable Julia/runtime state roots."""
    started = perf_counter()
    check()
    if sys.platform != 'win32':
        raise OSError('managed PySR runtime requires Windows x64')
    root = user_data_path() / 'pysr'
    with ExitStack() as locks:
        locked = set()
        for inventory in (INVENTORY_SHA256, LEGACY_INVENTORY_SHA256):
            cache = root / inventory[:20]
            if inventory == LEGACY_INVENTORY_SHA256 and not cache.is_dir():
                continue
            cache.mkdir(parents=True, exist_ok=True)
            locks.enter_context(_cache_lock(cache / 'provision.lock', check))
            locked.add(inventory)
            cached = _cached_runtime(cache, inventory, check, repair_depot, started)
            if cached is not None:
                return cached
        bundle = resource_path(RELATIVE_BUNDLE)
        if not bundle.is_file():
            raise FileNotFoundError('PySR offline runtime bundle is missing')
        try:
            inventory = bundle_inventory_sha256(bundle)
        except _DAMAGED:
            raise PayloadIntegrityError('bundled PySR runtime failed verification') from None
        cache = root / inventory[:20]
        if inventory not in locked:
            cache.mkdir(parents=True, exist_ok=True)
            locks.enter_context(_cache_lock(cache / 'provision.lock', check))
            cached = _cached_runtime(cache, inventory, check, repair_depot, started)
            if cached is not None:
                return cached
        with TemporaryDirectory(prefix='prepare-', dir=cache, ignore_cleanup_errors=True) as temporary:
            stage = Path(temporary)
            extracted = stage / 'runtime'
            extracted.mkdir()
            try:
                inspect_bundle(bundle, check=check, destination=extracted, inventory_sha256=inventory)
            except _DAMAGED:
                raise PayloadIntegrityError('bundled PySR runtime failed verification') from None
            check()
            # Other app instances may still hold DLLs or Julia source files open.
            # Publish a validated generation while leaving those paths usable.
            payload = cache / f'r-{uuid4().hex[:12]}'
            fingerprint = cache_fingerprint(
                extracted, check, inventory_reader=partial(read_inventory, inventory_sha256=inventory)
            )
            check()
            extracted.rename(payload)
            try:
                _replace_text(cache / 'verified.json', _verify_marker(payload, fingerprint, inventory))
                _replace_text(cache / 'active', payload.name)
            except OSError:
                _remove_private_directory(payload)
                raise
        state = _runtime_state(cache, payload)
        log.info('PySR 运行库准备完成 inventory=%s elapsed=%.3fs', inventory[:12], perf_counter() - started)
    return payload, state


def _runtime_state(cache, payload):
    # Julia on Windows uses GetTempFileName for precompilation.
    state = cache / ('state' if payload.name == 'runtime' else f's-{payload.name[2:]}')
    state.mkdir(exist_ok=True)
    return state


def active_depot(state):
    return _selected(state, 'depot-active', _DEPOT, 'depot')
