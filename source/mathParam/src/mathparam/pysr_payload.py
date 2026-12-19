"""Pinned Windows PySR payload format used by mathParam at runtime."""

from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
from struct import Struct
from zipfile import ZipFile


RELATIVE_BUNDLE = Path('resources/pysr/pysr-win-x64.zip')
BUILD_BUNDLE = Path('build/pysr-runtime/slim-v2') / RELATIVE_BUNDLE.name
INVENTORY = 'inventory.json'
INVENTORY_SHA256 = 'd5dded8aa7adcbc8fbd6cf96a73ac6137f9ab57be1e9a7f3c6f74316ba8af310'
LEGACY_INVENTORY_SHA256 = '35e26349c0581b59e163e5cb3ca79e47195317137a966c031fcfd175d926cbb3'
_REQUIRED = {
    'python/python.exe', 'python/python312.dll', 'python/python312._pth',
    'julia/bin/julia.exe', 'project/Project.toml', 'project/Manifest.toml',
}
_WINDOWS_DEVICE = re.compile(r'(?i)(CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])(?:\..*)?$')


class PayloadIntegrityError(ValueError):
    pass


def safe_member(name):
    path = PurePosixPath(name)
    if not path.parts or path.as_posix() != name or path.is_absolute() or any(
        any(character in part for character in '\\:<>"|?*')
        or any(ord(character) < 32 for character in part)
        or part in ('.', '..') or part.endswith(('.', ' ')) or _WINDOWS_DEVICE.fullmatch(part)
        for part in path.parts
    ):
        raise PayloadIntegrityError('invalid archive member name')
    return path


def file_fingerprint(stream, check, output=None):
    digest = sha256()
    while chunk := stream.read(1024 * 1024):
        check()
        digest.update(chunk)
        if output is not None:
            output.write(chunk)
    return digest.hexdigest()


def read_inventory(stream, *, inventory_sha256=INVENTORY_SHA256):
    raw = stream.read(8 * 1024 * 1024 + 1)
    actual = sha256(raw).hexdigest()
    if actual not in (INVENTORY_SHA256, LEGACY_INVENTORY_SHA256) or (
            inventory_sha256 is not None and actual != inventory_sha256):
        raise PayloadIntegrityError('unexpected runtime inventory digest')
    files = json.loads(raw)
    if not _REQUIRED.issubset(files):
        raise PayloadIntegrityError('required runtime file absent from inventory')
    for name in files:
        safe_member(name)
    return raw, files


def bundle_inventory_sha256(bundle):
    """Identify the archive layout using only the two pinned inventories."""
    with ZipFile(bundle) as archive, archive.open(INVENTORY) as stream:
        raw, _ = read_inventory(stream, inventory_sha256=None)
    return sha256(raw).hexdigest()


def inspect_bundle(bundle, *, check=lambda: None, destination=None, inventory_sha256=None):
    """Verify the complete ZIP against the pinned inventory, optionally extracting it."""
    with ZipFile(bundle) as archive:
        with archive.open(INVENTORY) as stream:
            raw, files = read_inventory(stream, inventory_sha256=inventory_sha256)
        members = archive.infolist()
        names = {member.filename.casefold() for member in members}
        if len(names) != len(members) or names != {name.casefold() for name in (*files, INVENTORY)}:
            raise PayloadIntegrityError('unexpected payload contents')
        for name, (size, expected) in files.items():
            check()
            member = archive.getinfo(name)
            if member.file_size != size or stat.S_ISLNK(member.external_attr >> 16):
                raise PayloadIntegrityError('unexpected payload member metadata')
            with archive.open(member) as source:
                if destination is None:
                    actual = file_fingerprint(source, check)
                else:
                    target = destination / safe_member(name)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open('xb') as output:
                        actual = file_fingerprint(source, check, output)
            if actual != expected:
                raise PayloadIntegrityError('runtime file digest mismatch')
        if destination is not None:
            (destination / INVENTORY).write_bytes(raw)


def _is_link(status):
    return (stat.S_ISLNK(status.st_mode)
            or bool(getattr(status, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def _verify_digest(path, digest, check):
    check()
    with path.open('rb') as stream:
        if file_fingerprint(stream, check) != digest:
            raise PayloadIntegrityError('runtime cache digest mismatch')


def _windows_entries():
    """Enumerate Windows directory entries with NTFS change times and file IDs."""
    import ctypes as c
    from ctypes import wintypes as w

    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    kernel.CreateFileW.restype = w.HANDLE
    kernel.GetFileInformationByHandleEx.argtypes = [w.HANDLE, c.c_int, w.LPVOID, w.DWORD]
    kernel.GetFileInformationByHandleEx.restype = w.BOOL
    kernel.CloseHandle.argtypes = [w.HANDLE]
    invalid_handle = c.c_void_p(-1).value
    # FILE_ID_BOTH_DIR_INFO up to (but excluding) the variable-width FileName.
    record = Struct('<IIqqqqqqIII28xq')
    buffer = (c.c_uint64 * 8192)()
    view = memoryview(buffer).cast('B')

    def entries(directory):
        # FILE_LIST_DIRECTORY, share all, OPEN_EXISTING,
        # FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT.
        path = str(directory.absolute())
        if not path.startswith('\\\\?\\'):
            path = ('\\\\?\\UNC\\' + path[2:] if path.startswith('\\\\') else '\\\\?\\' + path)
        handle = kernel.CreateFileW(path, 1, 7, None, 3, 0x02200000, None)
        if handle == invalid_handle:
            raise c.WinError(c.get_last_error())
        try:
            while kernel.GetFileInformationByHandleEx(handle, 10, buffer, len(view)):
                offset = 0
                while True:
                    next_entry, _, created, _, modified, changed, size, _, flags, length, _, identity = (
                        record.unpack_from(view, offset)
                    )
                    start = offset + record.size
                    name = bytes(view[start:start + length]).decode('utf-16-le')
                    if name not in ('.', '..'):
                        yield name, flags, size, (identity, created, modified, changed)
                    if not next_entry:
                        break
                    offset += next_entry
            if c.get_last_error() != 18:  # ERROR_NO_MORE_FILES
                raise c.WinError(c.get_last_error())
        finally:
            kernel.CloseHandle(handle)

    return entries


def cache_fingerprint(directory, check, *, inventory_reader=read_inventory, directory_timestamps=True):
    """Fingerprint every pinned entry without rereading file bodies on Windows.

    A filesystem without change times/file IDs must use full verification instead.
    """
    if os.name != 'nt':
        return None
    status = directory.lstat()
    if _is_link(status) or not stat.S_ISDIR(status.st_mode):
        raise PayloadIntegrityError('runtime cache is a link')
    if not status.st_ino:
        return None
    inventory = directory / INVENTORY
    inventory_status = inventory.lstat()
    if _is_link(inventory_status) or not stat.S_ISREG(inventory_status.st_mode):
        raise PayloadIntegrityError('runtime cache inventory is not a regular file')
    with inventory.open('rb') as stream:
        _, files = inventory_reader(stream)
    directories = {folder.as_posix() for name in files for folder in PurePosixPath(name).parents}
    entries = _windows_entries()
    pending = ['']
    metadata = {}
    try:
        while pending:
            parent = pending.pop()
            for name, flags, size, fingerprint in entries(directory / parent):
                check()
                relative = f'{parent}/{name}' if parent else name
                if flags & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise PayloadIntegrityError('unexpected link in runtime cache')
                folder = bool(flags & stat.FILE_ATTRIBUTE_DIRECTORY)
                if folder and relative in directories:
                    pending.append(relative)
                elif folder or (relative != INVENTORY and relative not in files):
                    raise PayloadIntegrityError('unexpected runtime cache entry')
                elif relative != INVENTORY and not folder and size != files[relative][0]:
                    raise PayloadIntegrityError('runtime cache size mismatch')
                # Directory write/change times can settle after extraction. The
                # directory ID and the individually checked children pin the tree.
                check_times = directory_timestamps or not folder
                if not fingerprint[0] or (check_times and not fingerprint[3]):
                    return None
                metadata[relative] = fingerprint if check_times else fingerprint[:2]
    except OSError as error:
        if getattr(error, 'winerror', None) in (1, 5, 50, 87, 120, 124):  # Metadata query unavailable.
            return None
        raise
    if metadata.keys() != set(files) | (directories - {'.'}) | {INVENTORY}:
        raise PayloadIntegrityError('runtime cache is incomplete')
    current = directory.lstat()
    if (_is_link(current) or not stat.S_ISDIR(current.st_mode)
            or (current.st_dev, current.st_ino) != (status.st_dev, status.st_ino)):
        raise PayloadIntegrityError('runtime cache directory changed during verification')
    raw = json.dumps([status.st_dev, status.st_ino, metadata], sort_keys=True, separators=(',', ':'))
    return sha256(raw.encode('ascii')).hexdigest()


def verify_cache(directory, check, *, inventory_reader=read_inventory):
    """Reject missing, changed and extra files before executing cached binaries."""
    status = directory.lstat()
    if _is_link(status) or not stat.S_ISDIR(status.st_mode):
        raise PayloadIntegrityError('runtime cache is a link')
    inventory = directory / INVENTORY
    status = inventory.lstat()
    if _is_link(status) or not stat.S_ISREG(status.st_mode):
        raise PayloadIntegrityError('runtime cache inventory is absent')
    with inventory.open('rb') as stream:
        _, files = inventory_reader(stream)
    directories = {folder.as_posix() for name in files for folder in PurePosixPath(name).parents}
    pending = [directory]
    digests = []
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                check()
                path = Path(entry.path)
                relative = path.relative_to(directory).as_posix()
                if relative == INVENTORY:
                    continue
                status = entry.stat(follow_symlinks=False)
                if _is_link(status):
                    raise PayloadIntegrityError('unexpected link in runtime cache')
                if stat.S_ISDIR(status.st_mode) and relative in directories:
                    pending.append(path)
                    continue
                if not stat.S_ISREG(status.st_mode) or relative not in files:
                    raise PayloadIntegrityError('unexpected runtime cache entry')
                size, digest = files[relative]
                if status.st_size != size:
                    raise PayloadIntegrityError('runtime cache size mismatch')
                digests.append((path, digest))
    if len(digests) != len(files):
        raise PayloadIntegrityError('runtime cache is incomplete')
    # Overlap small-file I/O with a bounded number of readers.
    pool = ThreadPoolExecutor(max_workers=4)
    try:
        for _ in pool.map(lambda entry: _verify_digest(*entry, check), digests):
            pass
    finally:
        pool.shutdown(cancel_futures=True)
