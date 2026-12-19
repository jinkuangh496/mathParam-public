"""Run optional PySR discovery and return candidates for mathParam fit scoring."""

from __future__ import annotations

import ast
import atexit
from collections.abc import Callable
import csv
from dataclasses import dataclass, field, replace
from hashlib import sha256
import io
import json
import math
import os
from pathlib import Path
import re
from shutil import rmtree
import signal
import subprocess
import sys
import tempfile
from threading import Lock
from time import perf_counter, sleep
from uuid import uuid4

import numpy as np
from app_paths import resource_path
from .logging_api import get_logger
from .pysr_payload import PayloadIntegrityError

from .pysr_runtime import active_depot, private_work_directory, resolve_pysr_runtime

log = get_logger(__name__)
_WORKER = Path("resources/pysr/pysr_formula_worker.py.txt")
_BINARY = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Pow: "^"}
_PY_OPERATORS = {"abs": "abs", "sqrt": "sqrt", "ln": "log", "exp": "exp",
                 "sin": "sin", "cos": "cos", "tanh": "tanh"}
_DSL_FUNCTIONS = {"abs": "abs", "sqrt": "sqrt", "log": "log", "exp": "exp",
                  "sin": "sin", "cos": "cos", "tanh": "tanh"}
PYSR_OPERATORS = (*_PY_OPERATORS, "power")
_WORKER_ERRORS = {
    "unsupported_python", "pysr_missing", "unsupported_pysr", "julia_unprepared",
    "startup_failed", "search_failed",
}
_MANAGED_LOCK = Lock()
_managed_worker = None
_INHERITED_ENVIRONMENT = {
    "PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT",
    "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
    "LANG", "LC_ALL", "LC_CTYPE",
    "JULIA_DEPOT_PATH", "PYTHON_JULIAPKG_PROJECT", "PYTHON_JULIACALL_EXE",
    "PYTHON_JULIACALL_PROJECT", "PYTHON_JULIACALL_COMPILED_MODULES",
}


@dataclass(frozen=True)
class PySRSettings:
    """Search settings. Omit interpreter paths for the managed runtime."""

    python_executable: str | os.PathLike[str] | None = None
    operators: tuple[str, ...] = PYSR_OPERATORS
    niterations: int = 100
    max_size: int = 20
    max_depth: int = 8
    max_samples: int = 4096
    timeout_seconds: float = 60.0
    startup_timeout_seconds: float = 900.0
    julia_executable: str | os.PathLike[str] | None = None
    julia_project: str | os.PathLike[str] | None = None
    julia_depot_path: str | os.PathLike[str] | None = None
    temp_directory: str | os.PathLike[str] | None = None
    _managed: bool = field(default=False, repr=False)


@dataclass(frozen=True)
class PySRCandidate:
    """A validated expression with x0-based column references and AST node count."""

    expression: str
    complexity: int
    tree: ast.Expression = field(repr=False, compare=False)


class PySRBackendError(RuntimeError):
    """A stable machine-readable status for the caller to localize."""

    def __init__(self, code: str, detail: str = ""):
        self.code = code
        self.detail = detail
        super().__init__(code)


def managed_pysr_settings(
    *, operators: tuple[str, ...] = PYSR_OPERATORS, niterations: int = 100,
    should_stop: Callable[[], bool] | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> PySRSettings:
    """Prepare the automatic PySR environment from a background thread."""
    settings = PySRSettings(operators=operators, niterations=niterations)
    _options(settings)
    return _managed_settings(settings, should_stop or (lambda: False), on_progress)


def _managed_settings(settings, stop, progress, *, repair_depot=None):
    def check():
        if stop():
            raise PySRBackendError('cancelled')

    check()
    if progress is not None:
        progress('preparing')
    log.info('PySR 正在验证和准备独立运行库')
    try:
        payload, state = resolve_pysr_runtime(check, repair_depot=repair_depot)
        writable_depot = active_depot(state)
        writable_depot.mkdir(exist_ok=True)
    except PayloadIntegrityError:
        log.exception('PySR 运行库完整性校验失败')
        raise PySRBackendError('runtime_integrity') from None
    except OSError:
        log.exception('PySR 运行库准备失败')
        raise PySRBackendError('runtime_unavailable') from None
    return replace(
        settings,
        python_executable=payload / 'python/python.exe',
        julia_executable=payload / 'julia/bin/julia.exe',
        julia_project=payload / 'project',
        julia_depot_path=os.pathsep.join((str(writable_depot), str(payload / 'depot'))),
        temp_directory=settings.temp_directory or state.parent,
        _managed=True,
    )


def _options(settings: PySRSettings) -> dict:
    for value, minimum, maximum in (
        (settings.niterations, 1, 2000),
        (settings.max_size, 7, 36),
        (settings.max_depth, 2, 36),
        (settings.max_samples, 2, 20_000),
    ):
        if type(value) is not int or not minimum <= value <= maximum:
            raise PySRBackendError("invalid_settings")
    for value, maximum in ((settings.timeout_seconds, 2400), (settings.startup_timeout_seconds, 900)):
        if type(value) not in (int, float) or not 0 < value <= maximum:
            raise PySRBackendError("invalid_settings")
    operators = set(settings.operators)
    if operators - set(PYSR_OPERATORS):
        raise PySRBackendError("invalid_settings")
    binary = ["+", "-", "*", "/"]
    constraints = {}
    if "power" in operators:
        binary.append("^")
        constraints["^"] = (-1, 1)
    return {
        "niterations": settings.niterations,
        "maxsize": settings.max_size,
        "maxdepth": min(settings.max_depth, settings.max_size),
        "timeout_in_seconds": settings.timeout_seconds,
        "binary_operators": binary,
        "unary_operators": [_PY_OPERATORS[name] for name in _PY_OPERATORS if name in operators],
        "constraints": constraints,
    }


def _candidate(expression: str, names: set[str], options: dict) -> PySRCandidate:
    if not isinstance(expression, str) or len(expression) > 1024:
        raise ValueError
    tree = ast.parse(expression.strip().replace("^", "**"), mode="eval")
    functions = {name: _DSL_FUNCTIONS[name] for name in options["unary_operators"]}
    binary = set(options["binary_operators"])
    nodes = 0

    def render(node, depth=1):
        nonlocal nodes
        nodes += 1
        if nodes > options["maxsize"] or depth > options["maxdepth"]:
            raise ValueError
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            if math.isfinite(node.value):
                return repr(node.value)
        if isinstance(node, ast.Name) and node.id in names:
            return node.id
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            sign = "-" if isinstance(node.op, ast.USub) else "+"
            if (isinstance(node.operand, ast.Constant) and type(node.operand.value) in (int, float)
                    and math.isfinite(node.operand.value)):
                return f"({sign}{node.operand.value!r})"
            return f"({sign}{render(node.operand, depth + 1)})"
        if isinstance(node, ast.BinOp) and _BINARY.get(type(node.op)) in binary:
            left, right = render(node.left, depth + 1), render(node.right, depth + 1)
            return f"({left}{_BINARY[type(node.op)]}{right})"
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in functions and len(node.args) == 1 and not node.keywords):
            return f"{functions[node.func.id]}({render(node.args[0], depth + 1)})"
        raise ValueError

    dsl = render(tree.body)
    return PySRCandidate(dsl, nodes, ast.parse(dsl.replace("^", "**"), mode="eval"))


def _environment(settings, directory):
    env = {key: value for key, value in os.environ.items() if key.upper() in _INHERITED_ENVIRONMENT}
    if settings._managed:
        env = {key: value for key, value in env.items() if not key.upper().startswith(('JULIA_', 'PYTHON_JULIA'))}
        env['JULIA_PYTHONCALL_EXE'] = os.fspath(settings.python_executable)
        env['PATH'] = str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32')
    if settings.julia_executable is not None and os.name == 'nt':
        julia_bin = Path(settings.julia_executable).parent
        env['PATH'] = os.pathsep.join((str(julia_bin.parent / 'lib/julia'), str(julia_bin), env.get('PATH', '')))
    for key, value in (
        ("PYTHON_JULIACALL_EXE", settings.julia_executable),
        ("PYTHON_JULIACALL_PROJECT", settings.julia_project),
        ("JULIA_DEPOT_PATH", settings.julia_depot_path),
    ):
        if value is not None:
            env[key] = os.fspath(value)
    env.update(
        TEMP=str(directory), TMP=str(directory), TMPDIR=str(directory),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHON_JULIAPKG_OFFLINE="yes", JULIA_PKG_OFFLINE="true", JULIA_PKG_SERVER="",
        JULIA_PKG_PRECOMPILE_AUTO="0", JULIA_CONDAPKG_BACKEND="Null",
        JULIA_LOAD_PATH="@;@stdlib" if os.name == "nt" else "@:@stdlib",
        JULIA_NUM_PRECOMPILE_TASKS="1", PYTHON_JULIACALL_STARTUP_FILE="no",
        PYTHON_JULIACALL_THREADS="1", PYTHON_JULIACALL_PROCS="1",
        PYTHON_JULIACALL_AUTOLOAD_IPYTHON_EXTENSION="no",
        OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OMP_NUM_THREADS="1",
    )
    # Julia's artifact loader can try native libcurl even in Pkg offline mode.
    # Keep that fallback local and fail fast if a required artifact is absent.
    env.update(http_proxy="http://127.0.0.1:1", https_proxy="http://127.0.0.1:1",
               all_proxy="http://127.0.0.1:1", no_proxy="")
    return env


def _stop_worker(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/taskkill.exe"
        try:
            subprocess.run(
                [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW, timeout=2, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def _windows_job():
    """Create a job the worker joins before loading any optional dependency."""
    import ctypes as c
    from ctypes import wintypes as w

    class BasicLimits(c.Structure):
        _fields_ = [
            ("process_time", c.c_int64), ("job_time", c.c_int64), ("flags", w.DWORD),
            ("min_working", c.c_size_t), ("max_working", c.c_size_t), ("active_limit", w.DWORD),
            ("affinity", c.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD),
        ]

    class ExtendedLimits(c.Structure):
        _fields_ = [
            ("basic", BasicLimits), ("io", c.c_uint64 * 6), ("memory", c.c_size_t * 4),
        ]

    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [w.LPVOID, w.LPCWSTR]
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, w.LPVOID, w.DWORD]
    kernel.SetInformationJobObject.restype = w.BOOL
    kernel.CloseHandle.argtypes = [w.HANDLE]
    name = f"Local\\mathParam-PySR-{uuid4()}"
    handle = kernel.CreateJobObjectW(None, name)
    if not handle:
        raise c.WinError(c.get_last_error())
    limits = ExtendedLimits()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel.SetInformationJobObject(handle, 9, c.byref(limits), c.sizeof(limits)):
        error = c.WinError(c.get_last_error())
        kernel.CloseHandle(handle)
        raise error
    return name, lambda: kernel.CloseHandle(handle)


def _wait_file(path, process, stop, seconds, timeout_code, *, reply=None, poll=None):
    deadline = perf_counter() + seconds
    while True:
        if stop():
            raise PySRBackendError("cancelled")
        for result in (path,) if reply is None else (reply, path):
            if result.is_file():
                try:
                    with result.open(encoding="utf-8") as stream:
                        payload = json.loads(stream.read(64 * 1024 + 1))
                except (ValueError, UnicodeError):
                    raise PySRBackendError("worker_failed") from None
                if not isinstance(payload, dict):
                    raise PySRBackendError("worker_failed")
                if "error" in payload:
                    code, kind = payload["error"], payload.get("type", "")
                    if not isinstance(code, str) or code not in _WORKER_ERRORS:
                        code = "worker_failed"
                    detail = kind if isinstance(kind, str) and re.fullmatch(r"[A-Za-z0-9_]{1,64}", kind) else ""
                    raise PySRBackendError(code, detail)
                return payload
        if perf_counter() >= deadline:
            raise PySRBackendError(timeout_code)
        # Recheck after an exit to account for a final atomic reply written at exit.
        if process.poll() is not None and not path.is_file() and (reply is None or not reply.is_file()):
            raise PySRBackendError("worker_failed", f"exit_{process.returncode}")
        if poll is not None:
            poll()
        sleep(0.04)


def _check_cancelled(stop):
    if stop():
        raise PySRBackendError("cancelled")


class _HallOfFame:
    def __init__(self, directory, notify):
        self.path = directory / "results/search/hall_of_fame.csv"
        self.notify = notify
        self.previous = b""
        self.next_poll = 0.0

    def poll(self):
        now = perf_counter()
        if now < self.next_poll:
            return
        self.next_poll = now + 0.35
        try:
            with self.path.open("rb") as stream:
                content = stream.read(128 * 1024 + 1)
            # Julia writes this file in place. Ignore incomplete snapshots and
            # let the next poll read the replacement.
            if content == self.previous or not content.endswith(b"\n") or len(content) > 128 * 1024:
                return
            rows = csv.DictReader(io.StringIO(content.decode("utf-8")), strict=True)
            if rows.fieldnames != ["Complexity", "Loss", "Equation"]:
                return
            formulas = [row["Equation"] for row in rows if None not in row and row["Equation"]]
        except (OSError, UnicodeError, csv.Error):
            return
        self.previous = content
        self.notify(formulas)


class _Worker:
    def __init__(self, python, worker, settings, stop, progress):
        self.process = None
        self.close_job = None
        self.workspace = None
        try:
            if progress is not None:
                progress('starting')
            _check_cancelled(stop)
            workspace = private_work_directory(
                Path(settings.temp_directory or tempfile.gettempdir()).absolute(),
                "mathparam-pysr-", lambda: _check_cancelled(stop),
            )
            self.directory = workspace.__enter__()
            self.workspace = workspace
            job, self.close_job = _windows_job() if os.name == "nt" else ("", None)
            self.process = subprocess.Popen(
                [str(python), "-I", "-B", str(worker), job],
                cwd=self.directory, env=_environment(settings, self.directory),
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                start_new_session=os.name != "nt",
            )
            status = _wait_file(
                self.directory / "ready.json", self.process, stop, settings.startup_timeout_seconds,
                "startup_timeout", reply=self.directory / "startup-error.json",
            )
            release = status.get("version", "")
            if (status.get("protocol") != 1 or not isinstance(release, str)
                    or not re.fullmatch(r"[a-zA-Z0-9.+-]{1,40}", release)):
                raise PySRBackendError("worker_failed")
            log.info("PySR worker 就绪 version=%s", release)
        except BaseException:
            self.close()
            raise

    def run(self, settings, table, options, stop, progress, notify):
        directory = self.directory / uuid4().hex
        directory.mkdir()
        try:
            request = {"rows": len(table), "predictors": table.shape[1] - 1, "options": options}
            (directory / "request.json").write_text(json.dumps(request, allow_nan=False), encoding="utf-8")
            with (directory / "input.bin").open("wb") as stream:
                data = memoryview(table).cast("B")
                for offset in range(0, data.nbytes, 1024 * 1024):
                    _check_cancelled(stop)
                    stream.write(data[offset:offset + 1024 * 1024])
            if progress is not None:
                progress('searching')
            _check_cancelled(stop)
            self.process.stdin.write(directory.name.encode("ascii") + b"\n")
            self.process.stdin.flush()
            frontier = _HallOfFame(directory, notify) if notify is not None else None
            # A new operator set can still incur JIT after a warm fit.
            fit_grace = 120 if settings._managed else 10
            result = _wait_file(
                directory / "reply.json", self.process, stop, settings.timeout_seconds + fit_grace,
                'timeout', poll=frontier.poll if frontier is not None else None,
            )
            formulas = result.get("formulas")
            if not isinstance(formulas, list) or len(formulas) > settings.max_size:
                raise PySRBackendError("worker_failed")
            return formulas
        except BaseException:
            self.close()
            raise
        finally:
            rmtree(directory, ignore_errors=True)

    def close(self):
        close_job, self.close_job = self.close_job, None
        process, self.process = self.process, None
        try:
            if close_job is not None:
                close_job()
            if process is not None:
                try:
                    if close_job is None:
                        _stop_worker(process)
                    else:
                        try:
                            process.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            _stop_worker(process)
                finally:
                    try:
                        process.stdin.close()
                    except OSError:
                        pass
        finally:
            if self.workspace is not None:
                workspace, self.workspace = self.workspace, None
                workspace.__exit__(None, None, None)


def _close_managed_worker():
    global _managed_worker
    if _managed_worker is not None:
        _, worker = _managed_worker
        _managed_worker = None
        worker.close()


atexit.register(_close_managed_worker)


def _interpreter(settings):
    python = Path(settings.python_executable).expanduser().absolute()
    if not python.is_file() or (
        getattr(sys, "frozen", False) and python.resolve() == Path(sys.executable).resolve()
    ):
        raise PySRBackendError("invalid_python")
    return python


def _run_worker(worker, settings, table, options, stop, progress, notify):
    global _managed_worker
    if settings.python_executable is not None and not settings._managed:
        instance = _Worker(_interpreter(settings), worker, settings, stop, progress)
        try:
            return instance.run(settings, table, options, stop, progress, notify)
        finally:
            instance.close()

    while not _MANAGED_LOCK.acquire(timeout=0.05):
        _check_cancelled(stop)
    try:
        managed = _managed_settings(settings, stop, progress)
        python = _interpreter(managed)
        script = sha256(worker.read_bytes()).digest()

        def worker_key(python, managed):
            return (python, worker, script, managed.julia_executable, managed.julia_project,
                    managed.julia_depot_path, managed.temp_directory)

        key = worker_key(python, managed)
        if _managed_worker is not None:
            cached_key, cached = _managed_worker
            if cached_key != key or cached.process.poll() is not None:
                _close_managed_worker()
        if _managed_worker is None:
            try:
                _managed_worker = (key, _Worker(python, worker, managed, stop, progress))
            except (OSError, PySRBackendError) as error:
                if not isinstance(error, OSError) and error.code not in {"startup_failed", "worker_failed"}:
                    raise
                log.warning("PySR worker 启动失败，验证缓存并恢复独立状态 type=%s",
                            getattr(error, "detail", type(error).__name__))
                depot = Path(managed.julia_depot_path.split(os.pathsep, 1)[0])
                repaired = _managed_settings(settings, stop, progress, repair_depot=depot)
                repaired_python = _interpreter(repaired)
                key = worker_key(repaired_python, repaired)
                _managed_worker = (key, _Worker(repaired_python, worker, repaired, stop, progress))
        else:
            log.info("PySR 复用已启动 worker")
        try:
            return _managed_worker[1].run(managed, table, options, stop, progress, notify)
        except BaseException:
            _close_managed_worker()
            raise
    finally:
        _MANAGED_LOCK.release()


def search_pysr(
    inputs, target, *, settings: PySRSettings | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_progress: Callable[[str], None] | None = None,
    on_candidates: Callable[[list[PySRCandidate]], None] | None = None,
) -> tuple[PySRCandidate, ...]:
    """Search sampled rows locally. The caller evaluates and ranks on all rows.

    Raises PySRBackendError with a canonical code on failure, timeout or
    cancellation. Candidate batches are distinct discoveries delivered on the
    calling thread. The returned tuple is the authoritative final frontier.
    """
    started = perf_counter()
    settings = settings if settings is not None else PySRSettings()
    stop = should_stop if should_stop is not None else lambda: False
    log.info("PySR 公式搜索开始")
    try:
        if stop():
            raise PySRBackendError("cancelled")
        options = _options(settings)
        worker = resource_path(_WORKER)
        if not worker.is_file():
            raise PySRBackendError("worker_missing")

        try:
            x, y = np.asarray(inputs), np.asarray(target)
            if np.iscomplexobj(x) or np.iscomplexobj(y):
                raise ValueError
            x, y = x.astype(np.float64, copy=False), y.astype(np.float64, copy=False)
        except (TypeError, ValueError, OverflowError):
            raise PySRBackendError("invalid_data") from None
        if (x.ndim != 2 or y.ndim != 1 or len(x) != len(y) or len(x) < 2
                or not 1 <= x.shape[1] <= 256
                or not np.isfinite(x).all() or not np.isfinite(y).all()):
            raise PySRBackendError("invalid_data")
        rows, predictors = x.shape
        indices = slice(None)
        if rows > settings.max_samples:
            indices = np.linspace(0, rows - 1, settings.max_samples, dtype=np.intp)
        table = np.ascontiguousarray(np.column_stack((x[indices], y[indices])), dtype="<f8")
        if stop():
            raise PySRBackendError("cancelled")
        log.info("PySR 搜索数据 rows=%d sample=%d predictors=%d", rows, len(table), predictors)
        names = {f"x{index}" for index in range(predictors)}
        seen = set()

        def validated(formulas):
            candidates = {}
            for expression in formulas:
                _check_cancelled(stop)
                try:
                    candidate = _candidate(expression, names, options)
                except (ValueError, SyntaxError, OverflowError, RecursionError):
                    continue
                candidates[candidate.expression] = candidate
            return tuple(candidates.values())

        def publish(candidates):
            batch = [candidate for candidate in candidates if candidate.expression not in seen]
            if batch:
                _check_cancelled(stop)
                seen.update(candidate.expression for candidate in batch)
                on_candidates(batch)

        formulas = _run_worker(
            worker, settings, table, options, stop, on_progress,
            (lambda formulas: publish(validated(formulas))) if on_candidates is not None else None,
        )
        candidates = validated(formulas)
        if on_candidates is not None:
            publish(candidates)
        _check_cancelled(stop)
        log.info("PySR 公式搜索完成 candidates=%d rejected_or_duplicate=%d elapsed=%.3fs",
                 len(candidates), len(formulas) - len(candidates), perf_counter() - started)
        return candidates
    except PySRBackendError as error:
        if error.code == "cancelled":
            log.info("PySR 公式搜索取消 elapsed=%.3fs", perf_counter() - started)
        else:
            log.exception("PySR 公式搜索失败 code=%s type=%s elapsed=%.3fs",
                          error.code, error.detail, perf_counter() - started)
        raise
    except OSError:
        log.exception("PySR worker 系统调用失败 elapsed=%.3fs", perf_counter() - started)
        raise PySRBackendError("worker_failed") from None
