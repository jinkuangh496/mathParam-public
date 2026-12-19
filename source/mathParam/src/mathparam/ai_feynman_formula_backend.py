"""Optional local AI Feynman 2.0 formula discovery for mathParam on Windows x64."""

from __future__ import annotations

import ast
from contextlib import contextmanager
from functools import partial
from hashlib import file_digest
import json
import os
from pathlib import Path
import platform
import re
import subprocess
from tempfile import gettempdir
from threading import Lock
from time import perf_counter, sleep
from uuid import uuid4
from zipfile import BadZipFile
from zlib import error as ArchiveDecodeError

import numpy as np
from app_paths import resource_path
from .logging_api import get_logger
from .ai_feynman_payload import (
    RELATIVE_BUNDLE, PayloadIntegrityError,
    _read_inventory, cache_inventory_sha256, extended_path, inspect_bundle, verify_cache,
)
from .pysr_payload import cache_fingerprint

from .formula_search_pysr import MAX_EXTERNAL_EQUATION_LENGTH, pysr_expression
from .pysr_formula_backend import _windows_job
from .pysr_runtime import (
    _cache_lock, _remove_private_directory, _replace_text, _verified, _verify_marker, private_work_directory,
)

log = get_logger(__name__)

_ASSETS = Path("resources/ai_feynman")
_RUNTIME_VERSION = "win-amd64-cp312-a05bc4a-offline-1"
_PREPARE_PREFIX = "prepare-"
# CreateProcess accepts at most 258 UTF-16 units for the verbatim cwd.
# The separator, lease prefix and 32-digit ID need 41 units.
_MAX_WORK_ROOT = 258 - 41
_PROGRAMS = ("feynman_sr1", "feynman_sr_mdl_plus", "feynman_sr_mdl_mult", "feynman_sr_mdl4", "feynman_sr_mdl5")
_INSTALL_LOCK = Lock()
_MAX_SAMPLES = 4096
_MAX_PREDICTORS = 10  # upstream generalized-search Fortran uses two columns per variable
_STARTUP_TIMEOUT = 240
_MAX_SECONDS = 3600
_DAMAGED = (BadZipFile, ArchiveDecodeError, KeyError, EOFError, ValueError)
_CACHE_DAMAGED = (PayloadIntegrityError, FileNotFoundError, NotADirectoryError)
_fingerprint_payload = partial(cache_fingerprint, inventory_reader=_read_inventory, directory_timestamps=False)
_INTEGRITY_REASONS = {
    "AI Feynman inventory digest mismatch": "inventory_digest",
    "AI Feynman cache contains an unexpected entry": "unexpected_entry",
    "AI Feynman cache contains an unexpected entry type": "entry_type",
    "AI Feynman cache file size mismatch": "entry_size",
    "AI Feynman cache file digest mismatch": "entry_digest",
    "AI Feynman cache is incomplete": "incomplete_tree",
    "runtime cache is a link": "root_type",
    "runtime cache inventory is not a regular file": "inventory_type",
    "unexpected link in runtime cache": "entry_link",
    "unexpected runtime cache entry": "unexpected_entry",
    "runtime cache size mismatch": "entry_size",
    "runtime cache is incomplete": "incomplete_tree",
    "runtime cache directory changed during verification": "root_changed",
    "runtime cache changed during verification": "metadata_changed_during_hash",
}


class AIFeynmanBackendError(RuntimeError):
    """Stable status code for the caller's translation resources."""

    def __init__(self, code, *, repairable=True):
        self.code = code
        self.repairable = repairable
        super().__init__(code)


def _check_cancelled(stop):
    if stop():
        raise AIFeynmanBackendError("cancelled")


def _supported_platform():
    if os.name != "nt":
        return False
    machine = os.environ.get("PROCESSOR_ARCHITEW6432", platform.machine()).upper()
    return machine in {"AMD64", "X86_64"}


def _runtime_root():
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    return extended_path(base / "mathParam" / "ai-feynman" / _RUNTIME_VERSION)


def _windows_path_length(path):
    return len(os.fspath(path).encode("utf-16-le", "surrogatepass")) // 2


def _work_root(cache):
    # Even with verbatim file paths, CreateProcess limits the working directory.
    # Leave room for the random lease name and upstream's relative result files.
    cache_length = _windows_path_length(cache)
    if cache_length <= 180:
        return cache
    work = cache.parent
    if _windows_path_length(work) > 180:
        try:
            temporary = extended_path(gettempdir())
        except OSError:
            log.debug("AI Feynman 无法获取临时目录", exc_info=True)
        else:
            temporary_work = temporary / "mathParam-ai-feynman"
            if _windows_path_length(temporary_work) > _MAX_WORK_ROOT:
                temporary_work = temporary / "pyaif"
            if _windows_path_length(temporary_work) < _windows_path_length(work):
                work = temporary_work
    work_length = _windows_path_length(work)
    if work_length > _MAX_WORK_ROOT:
        log.warning("AI Feynman 工作目录过长 cache_length=%d work_length=%d limit=%d",
                    cache_length, work_length, _MAX_WORK_ROOT)
        raise _SetupFailure("work_directory", "path_too_long")
    work.mkdir(parents=True, exist_ok=True)
    log.debug("AI Feynman 使用较短的工作目录 cache_length=%d work_length=%d", cache_length, work_length)
    return work


def _ready(root):
    if root.is_symlink() or root.is_junction():
        return False
    return all((root / path).is_file() for path in (
        "inventory.json", "python/python.exe", "upstream/aifeynman/__init__.py",
        "python/Lib/site-packages/torch/__init__.py",
    ))


def _active_runtime(root):
    try:
        with (root / "active").open(encoding="ascii") as stream:
            identifier = stream.read(64).strip()
    except (OSError, UnicodeError):
        return None
    if len(identifier) == 32 and all(character in "0123456789abcdef" for character in identifier):
        runtime = root / identifier
        if _ready(runtime):
            return runtime
    return None


def ai_feynman_runtime_ready():
    """Check whether the managed runtime has been prepared without network access."""
    return _supported_platform() and _active_runtime(_runtime_root()) is not None


def _environment(directory, mpl_config=None):
    environment = {name: os.environ[name] for name in ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC")
                   if name in os.environ}
    environment.update(
        PATH=str(Path(environment.get("SYSTEMROOT", r"C:\Windows")) / "System32"),
        TEMP=str(directory), TMP=str(directory), MPLCONFIGDIR=str(mpl_config or directory / "matplotlib"),
        MPLBACKEND="Agg", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1",
    )
    return environment


def _wait(process, check, deadline, *, ready=None, poll=None, timeout_code="timeout"):
    while True:
        check()
        if ready is not None and ready.is_file():
            return True
        if process.poll() is not None:
            return ready is None and process.returncode == 0
        if perf_counter() >= deadline:
            raise AIFeynmanBackendError(timeout_code, repairable=False)
        if poll is not None:
            poll()
        sleep(0.05)


def _stop_process(process):
    if process.poll() is None:
        process.kill()
        process.wait()


def _popen(command, directory):
    mpl_config = directory.parent / "matplotlib"
    try:
        mpl_config.mkdir(exist_ok=True)
    except OSError:
        mpl_config = None
    return subprocess.Popen(
        command, executable=command[0], cwd=directory, env=_environment(directory, mpl_config),
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


class _SetupFailure(AIFeynmanBackendError):
    def __init__(self, stage, reason, number=None, *, code="runtime_setup_failed"):
        super().__init__(code)
        self.stage = stage
        self.reason = reason
        self.number = number

    @property
    def diagnostic(self):
        return f"{self.stage}/{self.reason}" if self.number is None else f"{self.stage}/{self.reason} ({self.number})"


def _safe_status(directory):
    try:
        with (directory / "status.json").open(encoding="ascii") as stream:
            state = json.loads(stream.read(1024))
        stage, kind, number = state["stage"], state["kind"], state.get("number")
        if (re.fullmatch(r"[a-z_]{1,32}", stage) and re.fullmatch(r"[A-Za-z0-9_]{1,48}", kind)
                and (number is None or type(number) is int)):
            return stage, kind, number
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return "worker", "exit", None


def _record_setup_failure(root, error):
    log.warning("AI Feynman 运行时准备失败 code=%s stage=%s reason=%s number=%s",
                error.code, error.stage, error.reason, error.number)
    if root is None:
        return
    try:
        _replace_text(root / "last-setup-status.json", json.dumps({
            "code": error.code, "stage": error.stage, "reason": error.reason, "number": error.number,
        }))
    except OSError:
        pass


@contextmanager
def _job_process(command, directory):
    job, close_job = _windows_job()
    process = None
    try:
        process = _popen([*command, job], directory)
        yield process
    finally:
        close_job()
        if process is not None:
            _stop_process(process)


def _bundle_path():
    return extended_path(resource_path(RELATIVE_BUNDLE))


def _verify_native(native):
    try:
        with (native / "SHA256SUMS.txt").open(encoding="ascii") as stream:
            manifest = stream.read(1024)
        hashes = {filename: digest for digest, filename in (line.split() for line in manifest.splitlines())}
        if set(hashes) != {f"{name}.exe" for name in _PROGRAMS}:
            raise ValueError
        for name, expected in hashes.items():
            with (native / name).open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() != expected:
                    raise ValueError
    except (OSError, ValueError) as error:
        log.exception("AI Feynman 原生搜索组件校验失败")
        reason = "integrity_error" if isinstance(error, ValueError) else type(error).__name__
        raise _SetupFailure("native", reason, getattr(error, "winerror", None)) from None


def _probe(python, upstream, worker, directory, check):
    started = perf_counter()
    log.info("AI Feynman 开始验证离线依赖导入")
    with _job_process([python, "-I", "-B", worker, "--probe", upstream], directory) as process:
        try:
            if _wait(process, check, perf_counter() + _STARTUP_TIMEOUT, timeout_code="runtime_setup_failed"):
                # The probe normally exits before _wait returns. The extra wait
                # also covers a worker that signals readiness immediately before
                # exit, so executable/DLL mappings are released before promotion;
                # closing the job first can make the rename transiently fail
                # with WinError 5 on Windows.
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    pass
                log.info("AI Feynman 离线依赖导入完成 elapsed=%.3fs", perf_counter() - started)
                return
        except AIFeynmanBackendError as error:
            if error.code != "runtime_setup_failed":
                raise
            stage, kind, _ = _safe_status(directory)
            raise _SetupFailure(stage if kind == "starting" else "probe", "timeout") from None
        stage, kind, number = _safe_status(directory)
        if kind == "starting":
            kind = "exit"
        raise _SetupFailure(stage, kind, number if number is not None else process.returncode)


def _verify_generation(root, generation, check, *, force=False):
    check()
    inventory_digest = cache_inventory_sha256(generation)
    return _verified(root, generation, check, force=force, fingerprint_payload=_fingerprint_payload,
                     verify_payload=verify_cache, inventory_sha256=inventory_digest)


def _integrity_reason(error):
    if isinstance(error, PayloadIntegrityError):
        return _INTEGRITY_REASONS.get(str(error), "integrity_error")
    return type(error).__name__


def _install(root, bundle, worker, check):
    with private_work_directory(_work_root(root), "install-", check) as temporary:
        generation = root / uuid4().hex
        # Only directories with the preparation name are safe to reclaim after a crash.
        # A published generation can still be in use by a different mathParam process.
        staged = root / f"{_PREPARE_PREFIX}{generation.name}"
        staged.mkdir()
        promoted = False
        published = False
        try:
            extraction_started = perf_counter()
            try:
                bundle_identity = inspect_bundle(bundle, check=check, destination=staged)
            except FileNotFoundError:
                raise _SetupFailure("bundle", "missing", code="aifeynman_bundle_missing") from None
            except _DAMAGED as error:
                raise _SetupFailure("bundle", _integrity_reason(error), code="aifeynman_bundle_invalid") from None
            log.info("AI Feynman 离线归档校验和解包完成 elapsed=%.3fs", perf_counter() - extraction_started)
            identity = staged.lstat()
            _probe(staged / "python/python.exe", staged / "upstream", worker, temporary, check)
            check()
            try:
                current = staged.lstat()
                if (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino):
                    raise _SetupFailure("fingerprint_after_probe", "root_changed")
                # Extraction verified the file bodies. Capture metadata from the
                # same inactive generation after the import probe has finished.
                fingerprint = _fingerprint_payload(staged, check)
                if not fingerprint:
                    log.info("AI Feynman 安装后重新校验文件 mode=metadata_unavailable")
                    verify_cache(staged, check)
            except _CACHE_DAMAGED as error:
                raise _SetupFailure("fingerprint_after_probe", _integrity_reason(error)) from None
            check()
            for attempt in range(40):
                check()
                try:
                    staged.rename(generation)
                    break
                except PermissionError as error:
                    if getattr(error, "winerror", None) not in (5, 32) or attempt == 39:
                        raise
                    if attempt == 0:
                        log.info("AI Feynman 暂存目录仍被占用，等待释放后再发布")
                    sleep(0.25)
            promoted = True
            if fingerprint:
                _replace_text(root / "verified.json", _verify_marker(
                    generation, fingerprint, bundle_identity.inventory_sha256,
                ))
            _replace_text(root / "active", generation.name)
            published = True
        finally:
            if not published:
                _remove_private_directory(generation if promoted else staged, retry=True)
        return generation


def prepare_ai_feynman_runtime(*, should_stop=None):
    """Verify or prepare the isolated offline runtime without starting a search."""
    stop = should_stop or (lambda: False)
    runtime, _ = _prepare_runtime(lambda: _check_cancelled(stop))
    return runtime


def _prepare_runtime(check, damaged=None, progress=None):
    check()
    if not _supported_platform():
        raise AIFeynmanBackendError("unsupported_platform")
    root = None
    try:
        root = _runtime_root()
        worker = extended_path(resource_path(_ASSETS) / "search_worker.py.txt")
        if not worker.is_file():
            raise _SetupFailure("worker", "missing")
        while not _INSTALL_LOCK.acquire(timeout=0.1):
            check()
        try:
            root.mkdir(parents=True, exist_ok=True)
            with _cache_lock(root / "install.lock", check):
                for staged in root.glob(f"{_PREPARE_PREFIX}*"):
                    check()
                    if re.fullmatch(r"[a-f0-9]{32}", staged.name[len(_PREPARE_PREFIX):]):
                        started = perf_counter()
                        _remove_private_directory(staged, retry=True)
                        log.info("AI Feynman 中断暂存目录清理 remains=%s elapsed=%.3fs",
                                 staged.exists(), perf_counter() - started)
                active = _active_runtime(root)
                if active is not None and active != damaged:
                    started = perf_counter()
                    try:
                        metadata_match = _verify_generation(root, active, check)
                    except _CACHE_DAMAGED as error:
                        log.warning("AI Feynman 缓存校验失败 reason=%s", _integrity_reason(error))
                    else:
                        log.info("AI Feynman 缓存校验完成 metadata_match=%s elapsed=%.3fs",
                                 metadata_match, perf_counter() - started)
                        return active, False
                started = perf_counter()
                if progress is not None:
                    progress("preparing")
                log.info("AI Feynman 正在验证并解包离线运行时 version=%s", _RUNTIME_VERSION)
                active = _install(root, _bundle_path(), worker, check)
                try:
                    (root / "last-setup-status.json").unlink(missing_ok=True)
                except OSError:
                    pass
                log.info("AI Feynman 运行时准备完成 elapsed=%.3fs", perf_counter() - started)
                return active, True
        finally:
            _INSTALL_LOCK.release()
    except _SetupFailure as error:
        _record_setup_failure(root, error)
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        log.exception("AI Feynman 离线运行时准备异常")
        failure = _SetupFailure("setup", type(error).__name__, getattr(error, "winerror", None))
        _record_setup_failure(root, failure)
        raise failure from None


def _search_table(inputs, target):
    try:
        x, y = np.asarray(inputs), np.asarray(target)
        if np.iscomplexobj(x) or np.iscomplexobj(y):
            raise ValueError
        x, y = x.astype(np.float64, copy=False), y.astype(np.float64, copy=False)
    except (TypeError, ValueError, OverflowError):
        raise AIFeynmanBackendError("invalid_data") from None
    if (x.ndim != 2 or y.ndim != 1 or len(y) < 2 or len(x) != len(y)
            or not 1 <= x.shape[1] <= _MAX_PREDICTORS
            or not np.isfinite(x).all() or not np.isfinite(y).all()):
        raise AIFeynmanBackendError("invalid_data")
    if len(x) > _MAX_SAMPLES:
        rows = np.linspace(0, len(x) - 1, _MAX_SAMPLES, dtype=np.intp)
        x, y = x[rows], y[rows]
    return np.column_stack((x, y))


class _Frontier:
    def __init__(self, predictors, stop, notify):
        self.variables = {f"x{index}": f"x{index}" for index in range(predictors)}
        self.stop = stop
        self.notify = notify
        self.seen = set()
        self.last = b""
        self.records = ()

    def read(self, checkpoint):
        try:
            with checkpoint.open("rb") as stream:
                content = stream.read(256 * 1024 + 1)
            if content == self.last or len(content) > 256 * 1024:
                return
            raw = json.loads(content)
        except (OSError, ValueError, RecursionError):
            return
        if not isinstance(raw, list):
            return
        equations = {}
        for equation in raw:
            _check_cancelled(self.stop)
            if not isinstance(equation, str) or len(equation) > MAX_EXTERNAL_EQUATION_LENGTH:
                continue
            try:
                record = {"equation": equation}
                canonical = pysr_expression(record, self.variables)
                tree = ast.parse(equation.replace("^", "**"), mode="eval")
                complexity = sum(isinstance(node, (ast.BinOp, ast.UnaryOp, ast.Call, ast.Constant, ast.Name))
                                 for node in ast.walk(tree))
            except (TypeError, SyntaxError, ValueError, RecursionError):
                continue
            record["complexity"] = complexity
            if canonical not in equations or complexity < equations[canonical]["complexity"]:
                equations[canonical] = record
        self.records = tuple(equations.values())
        self.last = content
        if self.notify is not None:
            batch = [record.copy() for key, record in equations.items() if key not in self.seen]
            if batch:
                _check_cancelled(self.stop)
                self.seen.update(equations)
                log.debug("AI Feynman 候选更新 count=%d frontier=%d", len(batch), len(equations))
                self.notify(batch)


def _run_search(root, assets, table, *, time_limit, bf_try_time, polyfit_deg, nn_epochs,
                stop, on_progress, on_candidates):
    worker, native = assets / "search_worker.py.txt", assets / "win_amd64"

    def check():
        _check_cancelled(stop)

    with private_work_directory(_work_root(root.parent), "search-", check) as directory:
        np.save(directory / "input.npy", table, allow_pickle=False)
        check()
        ready = directory / "ready"
        checkpoint = directory / "checkpoint.json"
        frontier = _Frontier(table.shape[1] - 1, stop, on_candidates)
        deadline_reached = False
        command = [
            root / "python/python.exe", "-I", "-B", worker, root / "upstream", native,
            str(bf_try_time), str(polyfit_deg), str(nn_epochs),
        ]
        try:
            started = perf_counter()
            if on_progress is not None:
                on_progress("starting")
            with _job_process(command, directory) as process:
                if not _wait(process, check, started + _STARTUP_TIMEOUT,
                             ready=ready, timeout_code="runtime_start_failed"):
                    status = _safe_status(directory)
                    log.warning("AI Feynman 工作进程启动失败 status=%s returncode=%s",
                                status, process.returncode)
                    raise AIFeynmanBackendError("runtime_start_failed", repairable=status[0] != "job")
                search_started = perf_counter()
                log.info("AI Feynman 求解器启动完成 elapsed=%.3fs", search_started - started)
                deadline = search_started + time_limit
                if on_progress is not None:
                    on_progress("searching")
                if not _wait(process, check, deadline, poll=(
                    (lambda: frontier.read(checkpoint)) if on_candidates is not None else None
                )):
                    log.warning("AI Feynman 搜索进程失败 status=%s returncode=%s",
                                _safe_status(directory), process.returncode)
                    raise AIFeynmanBackendError("search_failed")
        except OSError as error:
            if ready.is_file():
                raise
            log.warning("AI Feynman 无法启动运行时 winerror=%s", getattr(error, "winerror", None))
            raise AIFeynmanBackendError("runtime_start_failed") from None
        except AIFeynmanBackendError as error:
            if error.code == "runtime_start_failed" and not error.repairable:
                log.warning("AI Feynman 工作进程启动中止 status=%s", _safe_status(directory))
            if error.code != "timeout" or not ready.is_file():
                raise
            deadline_reached = True
        frontier.read(checkpoint)
        _check_cancelled(stop)
        if not frontier.records and deadline_reached:
            raise AIFeynmanBackendError("timeout")
        status = _safe_status(directory)
        if status[0] == "native_search":
            log.warning("AI Feynman 原生搜索程序失败 status=%s", status)
            if not frontier.records:
                raise AIFeynmanBackendError("search_failed")
        log.info("AI Feynman 上游搜索结束 deadline_reached=%s elapsed=%.3fs",
                 deadline_reached, perf_counter() - search_started)
        return frontier.records


def search_ai_feynman(inputs, target, *, time_limit=600, bf_try_time=60, polyfit_deg=3, nn_epochs=500,
                      should_stop=None, on_progress=None, on_candidates=None):
    """Search for x0-based equation records for up to time_limit seconds after startup."""
    stop = should_stop or (lambda: False)
    started = perf_counter()
    log.info("AI Feynman 搜索开始")
    try:
        _check_cancelled(stop)
        if (type(time_limit) not in (int, float) or not 0 < time_limit <= _MAX_SECONDS
                or type(bf_try_time) not in (int, float) or not 0 < bf_try_time <= _MAX_SECONDS
                or type(polyfit_deg) is not int or polyfit_deg < 0
                or type(nn_epochs) is not int or nn_epochs < 1):
            raise AIFeynmanBackendError("invalid_settings")

        def check():
            _check_cancelled(stop)

        table = _search_table(inputs, target)
        if not _supported_platform():
            raise AIFeynmanBackendError("unsupported_platform")
        assets = extended_path(resource_path(_ASSETS))
        _verify_native(assets / "win_amd64")
        root, installed = _prepare_runtime(check, progress=on_progress)
        log.info("AI Feynman 搜索样本 rows=%d predictors=%d budget=%ss bf=%ss degree=%d epochs=%d",
                 len(table), table.shape[1] - 1, time_limit, bf_try_time, polyfit_deg, nn_epochs)
        options = dict(time_limit=time_limit, bf_try_time=bf_try_time, polyfit_deg=polyfit_deg,
                       nn_epochs=nn_epochs, stop=stop, on_progress=on_progress, on_candidates=on_candidates)
        try:
            records = _run_search(root, assets, table, **options)
        except AIFeynmanBackendError as error:
            if error.code != "runtime_start_failed" or not error.repairable or installed:
                raise
            log.warning("AI Feynman 工作进程启动失败，重新准备离线运行时")
            root, _ = _prepare_runtime(check, damaged=root, progress=on_progress)
            records = _run_search(root, assets, table, **options)
        log.info("AI Feynman 搜索完成 candidates=%d elapsed=%.3fs", len(records), perf_counter() - started)
        return records
    except AIFeynmanBackendError as error:
        if error.code == "cancelled":
            log.info("AI Feynman 搜索取消 elapsed=%.3fs", perf_counter() - started)
        else:
            log.exception("AI Feynman 搜索失败 code=%s elapsed=%.3fs", error.code, perf_counter() - started)
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        log.warning("AI Feynman 搜索进程失败 type=%s winerror=%s elapsed=%.3fs",
                    type(error).__name__, getattr(error, "winerror", None), perf_counter() - started)
        raise AIFeynmanBackendError("search_failed") from None
