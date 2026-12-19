"""Run a trusted, explicitly selected user program outside the application interpreter.

A Windows job manages lifetime, not permissions. Scripts run as the current user.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic

from app_paths import resource_path
from .documents import _local, _read, _commit
from .logging_api import get_logger
from .model import Diagnostic, RunStopped
from .python_env import prepare_environment

log = get_logger(__name__)
_HOST_DIGEST = "605edb1d0005f3dda558382311d479b638e89a5001f39f6c3e9ef1094f9c78f1"
MAX_OUTPUT = 512 * 1024
MAX_SCRIPT = 2_000_000
MAX_FRAME = 256 * 1024


def _script_path(name):
    path = _local(name, {".py"})
    if "__compiled__" not in globals() and path.is_relative_to(Path(__file__).resolve().parents[3] / "review"):
        raise Diagnostic("E035", detail="restricted")
    return path


def open_script(path):
    """Read text and a revision only. No module import or execution on file open."""
    log.info("read Python source")
    data = _read(_script_path(path))
    if len(data) > MAX_SCRIPT:
        raise Diagnostic("E053")
    try:
        return data.decode("utf-8-sig"), sha256(data).hexdigest()
    except UnicodeDecodeError:
        raise Diagnostic("E001") from None


def save_script(path, source, *, expected_digest=None, overwrite=False):
    data = _source_bytes(source)
    value = _commit(_script_path(path), data, expected_digest, overwrite)
    log.info("saved Python source bytes=%d", len(data))
    return value


def _source_bytes(source):
    if type(source) is not str or not source.strip() or "\0" in source:
        raise Diagnostic("E052", detail="python_source")
    try:
        data = source.encode("utf-8")
    except UnicodeEncodeError:
        raise Diagnostic("E001") from None
    if len(data) > MAX_SCRIPT:
        raise Diagnostic("E053", detail="python_source")
    return data


def script_digest(source):
    return sha256(_source_bytes(source)).hexdigest()


class _Job:
    """Only the process tree created for this run belongs to this anonymous Windows job."""

    def __init__(self, process):
        import ctypes as ct
        from ctypes import wintypes as wt

        class Basic(ct.Structure):
            _fields_ = [("process_time", ct.c_longlong), ("job_time", ct.c_longlong),
                        ("flags", wt.DWORD), ("min_ws", ct.c_size_t), ("max_ws", ct.c_size_t),
                        ("processes", wt.DWORD), ("affinity", ct.c_size_t), ("priority", wt.DWORD),
                        ("scheduling", wt.DWORD)]

        class Limits(ct.Structure):
            _fields_ = [("basic", Basic), ("io", ct.c_ulonglong * 6),
                        ("memory", ct.c_size_t * 4)]

        api = self.api = ct.WinDLL("kernel32", use_last_error=True)
        api.CreateJobObjectW.argtypes = (ct.c_void_p, wt.LPCWSTR)
        api.CreateJobObjectW.restype = wt.HANDLE
        api.SetInformationJobObject.argtypes = (wt.HANDLE, ct.c_int, ct.c_void_p, wt.DWORD)
        api.AssignProcessToJobObject.argtypes = (wt.HANDLE, wt.HANDLE)
        api.TerminateJobObject.argtypes = (wt.HANDLE, wt.UINT)
        api.CloseHandle.argtypes = (wt.HANDLE,)
        self.handle = api.CreateJobObjectW(None, None)
        if not self.handle:
            raise ct.WinError(ct.get_last_error())
        limits = Limits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if (not api.SetInformationJobObject(self.handle, 9, ct.byref(limits), ct.sizeof(limits))
                or not api.AssignProcessToJobObject(self.handle, int(process._handle))):
            error = ct.WinError(ct.get_last_error())
            self.close()
            raise error

    def stop(self):
        if self.handle:
            self.api.TerminateJobObject(self.handle, 1)

    def close(self):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


@dataclass
class ProgramResult:
    status: str = "failed"
    output: str = ""
    returncode: int | None = None
    elapsed: float = 0.0
    sha256: str = ""
    model_result: dict | None = None
    frames: int = 0


class _Run:
    def __init__(self, env, source, trusted, timeout, cancel, progress):
        self.data = _source_bytes(source)
        digest = sha256(self.data).hexdigest()
        if type(trusted) is not str or trusted != digest:
            raise Diagnostic("E041", detail="python_consent")
        if type(timeout) not in (int,float) or not 0 < timeout <= 3600:
            raise Diagnostic("E052", detail="python_timeout")
        self.env = env
        self.result = ProgramResult(sha256=digest)
        self.timeout, self.cancel, self.progress = timeout, cancel, progress
        self.stop_code = None
        self.done = Event()
        self.output = bytearray()

    def _read(self, stream):
        while True:
            chunk = stream.read1(8192)
            if not chunk:
                break
            available = MAX_OUTPUT - len(self.output)
            self.output.extend(chunk[:available])
            if len(chunk) > available:
                self.stop_code = "output_limit"
                break

    def _watch(self, job, proc, deadline):
        while not self.done.wait(.025):
            if self.cancel is not None and self.cancel.is_set():
                self.stop_code = self.stop_code or "cancelled"
            if monotonic() >= deadline:
                self.stop_code = self.stop_code or "timed_out"
            if self.stop_code or proc.poll() is not None:
                # Close lingering subprocesses as well, including inherited output handles.
                job.stop()
                return

    def poll(self):
        if self.cancel is not None and self.cancel.is_set():
            raise RunStopped("cancelled")
        if self.stop_code:
            raise RunStopped(self.stop_code)

    @contextmanager
    def process(self, config):
        """Send the start frame only after assigning the interpreter to the job."""
        self.poll()
        env = prepare_environment(self.env.home, runtime_dir=self.env.runtime)
        bridge = resource_path("resources/python/algorithm_host.py")
        if os.name != "nt" or sha256(_read(_local(bridge, {".py"}))).hexdigest() != _HOST_DIGEST:
            raise Diagnostic("E055", detail="python_host")
        self.poll()
        started = monotonic()
        ordinary = config["mode"] == "script"
        log.info("start user Python mode=%s timeout=%s", config["mode"], self.timeout)
        with TemporaryDirectory(prefix="run-", dir=env.home / "temp") as temp:
            script = Path(temp) / "user.py"
            script.write_bytes(self.data)
            command = env.argv(bridge, str(script))
            with subprocess.Popen(command, cwd=env.cwd, env=env.environment(), shell=False,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT if ordinary else subprocess.PIPE,
                                  creationflags=subprocess.CREATE_NO_WINDOW) as proc:
                job = reader = watcher = None
                try:
                    job = _Job(proc)
                    stream = proc.stdout if ordinary else proc.stderr
                    reader = Thread(target=self._read, args=(stream,), daemon=True)
                    watcher = Thread(target=self._watch, args=(job, proc, started+self.timeout), daemon=True)
                    reader.start()
                    watcher.start()
                    self.poll()
                    proc.stdin.write((json.dumps({**config, "sha256": self.result.sha256},
                                                 allow_nan=False) + "\n").encode("ascii"))
                    proc.stdin.flush()
                    if ordinary:
                        proc.stdin.close()
                    yield proc
                    proc.wait()
                    self.poll()
                finally:
                    self.done.set()
                    if watcher and watcher.ident is not None:
                        watcher.join()
                    if job:
                        job.close()
                    if proc.poll() is None:
                        proc.kill()
                    self.result.returncode = proc.wait()
                    if reader and reader.ident is not None:
                        reader.join()
                    self.result.output = self.output.decode("utf-8", errors="replace")
                    self.result.elapsed = monotonic() - started
                    log.info("user Python exit=%s output_bytes=%d elapsed=%.4f",
                             self.result.returncode, len(self.output), self.result.elapsed)

    def run_plain(self):
        try:
            with self.process({"mode":"script"}):
                pass
            self.result.status = self.stop_code or ("completed" if self.result.returncode == 0 else "failed")
        except RunStopped as stop:
            self.result.status = stop.code
        except OSError:
            log.exception("user Python launch or pipe failed")
            self.result.status = self.stop_code or "failed"
        return self.result


def run_script(env, source, *, trusted, timeout=60, cancel=None):
    """Explicit trusted run. Never called by the modeling language, CLI or JSON request."""
    return _Run(env, source, trusted, timeout, cancel, None).run_plain()
