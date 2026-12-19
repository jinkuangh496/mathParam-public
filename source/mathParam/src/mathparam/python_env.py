"""Verified, relocatable Python for explicit user work. Never modify the application interpreter."""
from contextlib import contextmanager
from dataclasses import dataclass
from email.parser import BytesHeaderParser
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
from threading import Lock
from time import monotonic

from app_paths import resource_path
from .logging_api import get_logger
from .model import Diagnostic

log = get_logger(__name__)
RUNTIME_SHA256 = "215941b14392f8739297854e9aec111c995db6eba5dec165e495004ae31266d1"
VERSIONS = {"python": "3.12.10", "uv": "0.13.15", "pip": "26.3.1",
            "numpy": "2.5.5", "scipy": "1.18.1", "packaging": "26.3"}
_INDEX = "https://pypi.org/simple"
_NAME = r"[a-zA-Z0-9](?:[a-zA-Z0-9._-]*[a-zA-Z0-9])?"
_VERSION = r"[0-9]+(?:\.[0-9]+){0,4}(?:(?:a|b|rc)[0-9]+)?(?:\.post[0-9]+)?(?:\.dev[0-9]+)?"
_PACKAGE = re.compile(f"({_NAME})(?:==({_VERSION}))?")
_OPTIONS = ("-I", "-S", "-B", "-u", "-X", "utf8")
_lock = Lock()
_verified = {}


def _released():
    return "__compiled__" in globals() or getattr(sys, "frozen", False) or hasattr(sys, "_MEIPASS")


def default_runtime_dir() -> Path:
    if _released():
        return resource_path("python-runtime")
    return Path(__file__).resolve().parents[4] / "build/mathParam/python-runtime"


def _local(value, code="E054"):
    try:
        path = Path(value)
        raw = str(path)
        if (not path.is_absolute() or raw.startswith(("//", "\\\\")) or "\0" in raw
                or ":" in raw[len(path.drive):] or ".." in path.parts or path.is_reserved()):
            raise Diagnostic(code, detail="python_path")
        for part in (*reversed(path.parents), path):
            if part.is_symlink() or part.is_junction():
                raise Diagnostic(code, detail="python_link")
        return path
    except (OSError, TypeError, ValueError):
        raise Diagnostic(code, detail="python_path") from None


def _files(root, prefix=""):
    # scandir also sees unexpected files. Never descend through a reparse point.
    with os.scandir(root) as entries:
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            if entry.is_symlink() or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise Diagnostic("E055", detail="python_link")
            # Names come from individual directory entries. Carry the relative
            # manifest key forward instead of walking every ancestor per file.
            rel = prefix + entry.name
            if stat.S_ISDIR(info.st_mode):
                yield from _files(entry.path, rel + "/")
            elif stat.S_ISREG(info.st_mode):
                yield rel, entry.path, (info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino)
            else:
                raise Diagnostic("E055", detail="python_entry")


def _verify_files(items):
    """Check a small group of files before publishing any cache entry."""
    for path, size, expected in items:
        info = os.stat(path, follow_symlinks=False)
        if (info.st_nlink != 1 or not stat.S_ISREG(info.st_mode)
                or info.st_size != size or size > 64 * 1024 * 1024):
            raise Diagnostic("E055", detail="python_integrity")
        with open(path, "rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != expected:
                raise Diagnostic("E055", detail="python_integrity")


def _verify(root):
    started = monotonic()
    log.debug("Python runtime verification started")
    with _lock:
        try:
            manifest = _local(root / "runtime.json", "E055")
            if not manifest.is_file() or manifest.stat().st_size > 1_000_000:
                raise Diagnostic("E055", detail="python_missing")
            raw = manifest.read_bytes()
            if sha256(raw).hexdigest() != RUNTIME_SHA256:
                raise Diagnostic("E055", detail="python_manifest")
            inventory = json.loads(raw)
            if inventory["versions"] != VERSIONS:
                raise Diagnostic("E055", detail="python_version")
            expected = inventory["files"]
            previous, stamps = _verified.get(root, {}), {}
            pending = []
            for rel, path, stamp in _files(root):
                if rel == "runtime.json":
                    continue
                if rel not in expected:
                    raise Diagnostic("E055", detail="python_extra")
                # Recheck the launch boundary even if an executable's timestamps were preserved.
                if previous.get(rel) != stamp or rel in (
                    "python/python.exe", "python/python312._pth", "python/python312.dll", "uv/uv.exe"
                ):
                    pending.append((path, stamp[0], expected[rel]))
                stamps[rel] = stamp
            if stamps.keys() != expected.keys():
                raise Diagnostic("E055", detail="python_incomplete")
            # Overlap file reads on the initial scan. A warm session usually
            # rechecks only the four launch files and starts no threads.
            changed = len(pending)
            if changed < 128:
                _verify_files(pending)
            else:
                from concurrent.futures import ThreadPoolExecutor
                chunks = (pending[i:i+32] for i in range(0, changed, 32))
                with ThreadPoolExecutor(max_workers=4, thread_name_prefix="mp-verify") as pool:
                    for _ in pool.map(_verify_files, chunks):
                        pass
            _verified.clear()
            _verified[root] = stamps
        except OSError as exc:
            log.exception("Python runtime inaccessible")
            raise Diagnostic("E055", detail="python_unreadable") from exc
    log.debug("Python runtime verified files=%d hashed=%d elapsed=%.3f", len(stamps), changed, monotonic()-started)


# This constant runs only in the separate, explicitly selected Python process.
# Keep user input in a distinct argv field, never interpolate it into shell commands.
_START = """import sys, json, runpy, os
_base, _layers, _entry, *_args = sys.argv[1:]
sys.path[-1:-1] = [os.path.join(_base, name) for name in json.loads(_layers)]
if _entry == '-c':
    sys.argv = ['-c', *_args[1:]]
    exec(compile(_args[0], '<string>', 'exec'), {'__name__':'__main__', '__package__':None})
else:
    sys.argv = [_entry, *_args]
    runpy.run_path(_entry, run_name='__main__')
"""


@dataclass(frozen=True, slots=True)
class PythonEnvironment:
    runtime: Path
    home: Path

    @property
    def python(self) -> Path:
        return self.runtime / "python/python.exe"

    @property
    def uv(self) -> Path:
        return self.runtime / "uv/uv.exe"

    @property
    def site(self) -> Path:
        return self.home / "site-packages"

    @property
    def cwd(self) -> Path:
        return self.home / "work"

    def _layers(self):
        try:
            return sorted((p for p in _local(self.site).iterdir()
                           if re.fullmatch(r"lib-[0-9]{8}", p.name) and _local(p).is_dir()), reverse=True)
        except OSError as exc:
            raise Diagnostic("E054", detail="python_layers") from exc

    def argv(self, *args) -> list[str]:
        """Return argv only. The host decides if/when to run, what cwd to use, and when to stop."""
        if args and isinstance(args[0], os.PathLike):
            args = (os.fspath(args[0]), *args[1:])
        if not args or any(type(a) is not str or "\0" in a for a in args):
            raise Diagnostic("E052", detail="python_argv")
        if args[0] == "-c":
            if len(args) < 2:
                raise Diagnostic("E052", detail="python_command")
        else:
            if not _released() and Path(args[0]).is_relative_to(Path(__file__).resolve().parents[3] / "review"):
                raise Diagnostic("E035", detail="restricted")
            script = _local(args[0], "E052")
            if (script.suffix.casefold() not in (".py", ".pyw") or not script.is_file()
                    or script.stat().st_nlink != 1):
                raise Diagnostic("E052", detail="python_script")
        # Explicit paths only, never site.addsitedir or automatic .pth/sitecustomize activation.
        layers = [path.name for path in self._layers()]
        return [str(self.python), *_OPTIONS, "-c", _START, str(self.site), json.dumps(layers), *args]

    def environment(self) -> dict[str, str]:
        """No inherited Python, installer, index, credential, proxy, or application variables."""
        values = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT",
                  "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS") if k in os.environ}
        system = Path(os.environ["SYSTEMROOT"]) / "System32"
        path = os.pathsep.join(map(str, (self.python.parent, self.python.parent / "DLLs", self.uv.parent, system)))
        values.update(PATH=path, HOME=str(self.home), USERPROFILE=str(self.home), APPDATA=str(self.home),
                      LOCALAPPDATA=str(self.home), TMP=str(self.home / "temp"), TEMP=str(self.home / "temp"),
                      PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK="1", PIP_NO_INDEX="1",
                      UV_OFFLINE="1", UV_NO_CONFIG="1", UV_PYTHON_DOWNLOADS="never",
                      PIP_CACHE_DIR=str(self.home / "cache"), UV_CACHE_DIR=str(self.home / "cache"),
                      OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
        return values


def prepare_environment(user_dir, *, runtime_dir=None) -> PythonEnvironment:
    """Verify the application payload, then provision directories without running Python or going online."""
    started = monotonic()
    log.info("user Python environment setup started")
    try:
        root = _local(default_runtime_dir() if runtime_dir is None else runtime_dir, "E055")
        home = _local(user_dir)
        app = resource_path("") if _released() else Path(__file__).resolve().parents[3]
        if home == home.parent or home.is_relative_to(app) or home.is_relative_to(root) or root.is_relative_to(home):
            raise Diagnostic("E054", detail="python_profile")
        _verify(root)
        env = PythonEnvironment(root, home)
        for folder in (home, env.cwd, env.site, home / "temp", home / "cache"):
            _local(folder).mkdir(parents=True, exist_ok=True)
    except Diagnostic as exc:
        log.debug("user Python setup rejected code=%s detail=%s", exc.code, exc.detail)
        raise
    except OSError as exc:
        log.exception("user Python profile inaccessible")
        raise Diagnostic("E054", detail="python_profile") from exc
    log.info("user Python environment ready elapsed=%.3f", monotonic()-started)
    return env


def _request(requirement):
    match = _PACKAGE.fullmatch(requirement) if type(requirement) is str and len(requirement) <= 160 else None
    if not match:
        raise Diagnostic("E052", detail="python_requirement")
    name, version = match.groups()
    name = re.sub(r"[_.-]+", "-", name).lower()
    return name, version


def _command(env, tool, requirement, destination, online):
    # Both installers run outside the active user package layers. Never build source distributions.
    if tool == "uv":
        args = [str(env.uv), "pip", "install", "--python", str(env.python), "--no-config",
                "--no-managed-python", "--no-python-downloads", "--no-cache", "--no-progress",
                "--link-mode", "copy"]
        args.extend(["--default-index", _INDEX] if online else ["--offline"])
    else:
        args = [str(env.python), *_OPTIONS, "-m", "pip", "--isolated", "--disable-pip-version-check",
                "--no-input", "--no-cache-dir", "install", "--no-compile", "--progress-bar", "off"]
        if online:
            args.extend(["--index-url", _INDEX])
    if not online:
        args.extend(["--no-index", "--find-links", str(env.runtime / "wheels"), "--no-deps"])
    return [*args, "--only-binary", ":all:", "--target", str(destination), requirement]


@contextmanager
def _install_lock(home):
    lock = home / "install.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_TEMPORARY, 0o600)
    except FileExistsError:
        raise Diagnostic("E041", detail="python_install_busy") from None
    try:
        yield
    finally:
        os.close(fd)


def _install_process(command, folder, environment, deadline, cancel):
    with TemporaryFile(dir=folder) as stream:
        proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                                env=environment, cwd=folder, creationflags=subprocess.CREATE_NO_WINDOW)
        status = None
        try:
            while proc.poll() is None:
                if cancel is not None and cancel.is_set():
                    status = "cancelled"
                    break
                if monotonic() >= deadline:
                    status = "timeout"
                    break
                try:
                    proc.wait(timeout=0.1)
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=10)
        stream.seek(max(0, os.fstat(stream.fileno()).st_size - 16384))
        output = stream.read(16384).decode("utf-8", errors="replace").strip()
        return status or ("completed" if proc.returncode == 0 else "failed"), proc.returncode, output


def _metadata(folder):
    packages = {}
    for directory in _local(folder).glob("*.dist-info"):
        file = _local(directory / "METADATA", "E055")
        if not file.is_file() or file.stat().st_nlink != 1:
            raise Diagnostic("E055", detail="python_metadata")
        if file.stat().st_size > 8_000_000:
            raise Diagnostic("E053", detail="python_metadata")
        record = BytesHeaderParser().parsebytes(file.read_bytes())
        name, version = record.get("Name"), record.get("Version")
        if (not name or not version or not re.fullmatch(_NAME, name) or len(name) > 160
                or not re.fullmatch(r"[a-zA-Z0-9+!._-]{1,100}", version)):
            raise Diagnostic("E055", detail="python_metadata")
        key = re.sub("[._-]+", "-", name).lower()
        if key in packages:
            raise Diagnostic("E055", detail="python_duplicate")
        packages[key] = version
    return packages


def list_packages(env: PythonEnvironment) -> dict[str, str]:
    """Report distribution metadata in this interpreter's order, without loading any user package."""
    if type(env) is not PythonEnvironment:
        raise Diagnostic("E052", detail="python_environment")
    log.debug("user package inventory started")
    try:
        packages = _metadata(env.python.parent / "Lib/site-packages")
        for layer in reversed(env._layers()):
            packages.update(_metadata(layer))
    except OSError as exc:
        log.exception("user package inventory failed")
        raise Diagnostic("E054", detail="python_metadata") from exc
    log.debug("user package inventory complete count=%d", len(packages))
    return dict(sorted(packages.items()))


def _installed(folder, requested):
    # Reject unexpected links before the new directory can enter any user interpreter.
    for _, file, _ in _files(_local(folder)):
        if os.stat(file, follow_symlinks=False).st_nlink != 1:
            raise Diagnostic("E055", detail="python_shared_file")
    packages = _metadata(folder)
    name, version = requested
    if name not in packages or (version and packages[name] != version):
        raise Diagnostic("E055", detail="python_installed_version")
    return [f"{n}=={v}" for n, v in sorted(packages.items())]


def install_package(env: PythonEnvironment, requirement: str, *, tool="uv", online=False,
                    timeout=180, cancel=None) -> dict:
    """Run one explicitly requested wheel installation. A failed transaction adds no package path."""
    requested = _request(requirement)
    if (type(env) is not PythonEnvironment or type(tool) is not str or tool not in ("uv", "pip")
            or type(online) is not bool or type(timeout) not in (int, float) or not 0 < timeout <= 1800
            or (cancel is not None and not callable(getattr(cancel, "is_set", None)))):
        raise Diagnostic("E052", detail="python_install_options")
    started = monotonic()
    deadline = started + timeout
    log.info("user package install requested tool=%s online=%s", tool, online)
    result = dict(ok=False, status="cancelled", tool=tool, requirement=requirement,
                  returncode=None, output="", packages=[])

    def stopped():
        if cancel is not None and cancel.is_set():
            result["status"] = "cancelled"
            return True
        if monotonic() >= deadline:
            result["status"] = "timeout"
            return True
        return False

    try:
        if stopped():
            return result
        env = prepare_environment(env.home, runtime_dir=env.runtime)
        with _install_lock(env.home), TemporaryDirectory(prefix="package-", dir=env.home / "temp") as temp:
            work = _local(temp)
            destination = work / "packages"
            values = env.environment()
            values["TEMP"] = values["TMP"] = temp
            if online:
                values.pop("PIP_NO_INDEX")
                values.pop("UV_OFFLINE")
            if stopped():
                return result
            command = _command(env, tool, requirement, destination, online)
            state, exit_code, output = _install_process(command, work, values, deadline, cancel)
            result.update(status=state, returncode=exit_code, output=output)
            if state == "completed":
                packages = _installed(destination, requested)
                layers = env._layers()
                number = int(layers[0].name[4:]) + 1 if layers else 1
                if number > 99999999:
                    raise Diagnostic("E053", detail="python_packages")
                target = _local(env.site / f"lib-{number:08d}")
                if stopped():
                    return result
                # Same profile volume. A new directory name makes the whole layer visible at once.
                os.rename(_local(destination), target)
                result.update(ok=True, packages=packages)
            return result
    except Diagnostic as exc:
        result["status"] = "rejected"
        log.debug("user package install rejected code=%s detail=%s", exc.code, exc.detail)
        raise
    except OSError as exc:
        result["status"] = "failed"
        log.exception("user package installation I/O error")
        raise Diagnostic("E054", detail="python_install") from exc
    finally:
        log.info("user package install end status=%s count=%d elapsed=%.3f",
                 result["status"], len(result["packages"]), monotonic()-started)
