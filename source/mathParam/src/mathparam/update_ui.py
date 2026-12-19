"""Signed Windows updates. Keep networking off Tk and installation opt-in."""
import ctypes as c
import hashlib
import os
from pathlib import Path
from queue import SimpleQueue
import subprocess
import sys
from threading import Event, Thread
from time import monotonic
from tkinter import messagebox
from uuid import UUID

from .logging_api import get_logger
from .update_identity import VERSION

log = get_logger(__name__)


class Progress:
    """Windows Shell IProgressDialog. All COM calls stay on the UI thread."""
    def __init__(self, root, title, filename):
        self.obj = c.c_void_p()
        self.ole = c.OleDLL("ole32")
        self.ole.CoInitializeEx(None, 2)
        try:
            self.ole.CoCreateInstance(UUID("f8383852-fcd3-11d1-a6b9-006097df5bd4").bytes_le,
                                      None, 1, UUID("ebbc7c04-315e-11d2-b62f-006097df5bd4").bytes_le,
                                      c.byref(self.obj))
            self.table = c.cast(self.obj, c.POINTER(c.POINTER(c.c_void_p)))[0]
            self.call(5, c.c_wchar_p(title))
            self.call(3, c.c_void_p(root.winfo_id()), c.c_void_p(), c.c_ulong(2), c.c_void_p())
            self.line(1, filename)
        except Exception:
            self.close()
            raise

    def call(self, slot, *args):
        proto = c.WINFUNCTYPE(c.c_long, c.c_void_p, *(type(x) for x in args))
        value = proto(self.table[slot])(self.obj, *args)
        if value < 0 and slot not in (2, 7):
            raise OSError("Shell progress dialog error", value)
        return value

    def line(self, n, text):
        self.call(10, c.c_ulong(n), c.c_wchar_p(text), c.c_int(0), c.c_void_p())

    def draw(self, done, total):
        self.call(9, c.c_ulonglong(done), c.c_ulonglong(total))
        self.line(2, f"{100*done/total:.1f}%    {done/1048576:.1f} / {total/1048576:.1f} MiB")

    def cancelled(self):
        return bool(self.call(7))

    def close(self):
        if self.obj:
            try:
                self.call(4)
            finally:
                self.call(2)
                self.obj = None
        self.ole.CoUninitialize()


def launch(path, payload, components=None):
    # Lock the verified file against replacement through CreateProcess.
    import msvcrt
    from ctypes import wintypes as win
    kernel = c.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.restype = win.HANDLE
    create.argtypes = (win.LPCWSTR, win.DWORD, win.DWORD, win.LPVOID, win.DWORD, win.DWORD, win.HANDLE)
    handle = create(str(path), 0x80000000, 1, None, 3, 0, None)
    if handle == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    with os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb") as stream:
        if (path.name != payload["filename"] or os.fstat(stream.fileno()).st_size != payload["size"]
                or hashlib.file_digest(stream, "sha256").hexdigest() != payload["sha256"]):
            raise ValueError("Update changed before launch")
        args = [str(path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-",
                "/NORESTARTAPPLICATIONS", "/NOCLOSEAPPLICATIONS", "/MATHPARAMUPDATE=1",
                f"/MATHPARAMWAITPID={os.getpid()}"]
        if components is not None:
            from .update_parts import IDS
            if not set(components) <= set(IDS):
                raise ValueError("Unknown component")
            args.append("/COMPONENTS=" + ",".join(("core", *components)))
        if getattr(sys, "frozen", False) or "__compiled__" in globals():
            args.append("/DIR=" + str(Path(sys.executable).resolve().parent))
        subprocess.Popen(args, cwd=str(path.parent), close_fds=True)


class UpdateController:
    def __init__(self, work):
        self.w = work
        self.root = work.form.root
        self.messages = SimpleQueue()
        self.cancel = Event()
        self.dialog = self.path = self.pending = self.install = None
        self.active = self.manual = self.closed = False
        self.catalog = self.selected = None

    def start(self):
        if (getattr(sys, "frozen", False) or "__compiled__" in globals()) and not sys.argv[1:]:
            self.root.after(3500, lambda: self.check(False))

    def check(self, manual=True):
        if self.closed:
            return
        if self.active:
            if manual:
                self.manual = True
            return
        self.active, self.manual = True, manual
        self.catalog = self.selected = None
        self.cancel.clear()
        if manual:
            self.w.status("update_checking")
        self._start_job(None)

    def _start_job(self, payload):
        def run():
            start = monotonic()
            try:
                from . import updates, update_parts
                if payload is None:
                    result = updates.check()
                    event = "checked"
                    if result:
                        plan = update_parts.prepare(result, Path(sys.executable).resolve().parent, self.cancel)
                        if plan:
                            event, result = "components", (result, *plan)
                else:
                    def report(done, total):
                        self.progress = (done, total)
                    if self.catalog is None:
                        result = updates.download(payload, report, self.cancel)
                    else:
                        result = update_parts.download(payload, self.catalog, self.selected, report, self.cancel)
                    event = "downloaded"
                self.messages.put((event, result))
                log.info("update %s elapsed=%.2f", event, monotonic()-start)
            except InterruptedError:
                self.messages.put(("cancelled", None))
            except Exception:
                log.exception("update failed elapsed=%.2f", monotonic()-start)
                self.messages.put(("failed", None))
        Thread(target=run, name="mathParam-update", daemon=True).start()
        self.root.after(100, self._poll)

    def _poll(self):
        if self.closed:
            return
        try:
            if self.dialog is not None:
                if self.dialog.cancelled():
                    self.cancel.set()
                else:
                    self.dialog.draw(*self.progress)
            if self.messages.empty() or self.w.busy:
                self.root.after(120, self._poll)
                return
            event, result = self.messages.get()
            self._end_progress()
            if self.cancel.is_set() or event == "cancelled":
                self._finish("update_cancelled")
            elif event == "failed":
                self._finish("update_failed")
            elif event == "checked" and result is None:
                self._finish("update_latest")
            elif event == "components":
                from F_组件下载.组件下载 import 组件下载
                self.pending, self.catalog, rows = result
                self.manual = True
                window = 组件下载.显示(父窗口=self.root, 模态=True, 输入数据=dict(
                    release=self.pending, choices=rows, language=self.w.language))
                self.root.wait_window(window.root)
                if self.closed:
                    return
                self.selected = window.selection
                if self.selected is None:
                    self._finish("update_cancelled")
                    return
                self.progress = (0, window.total)
                self.dialog = Progress(self.root, self.w.t("update_downloading"), self.pending["filename"])
                self._start_job(self.pending)
            elif event == "checked":
                self.pending = result
                self.manual = True
                title = f'mathParam   {VERSION}  →  {result["version"]}'
                info = result["notes"] + "\n\n" + self.w.t("update_ask")
                if not messagebox.askyesno(title, info, parent=self.root, default="no"):
                    self._finish("update_cancelled")
                    return
                self.progress = (0, result["size"])
                self.dialog = Progress(self.root, self.w.t("update_downloading"), result["filename"])
                self._start_job(result)
            else:
                self.path = result
                self._ready()
        except Exception:
            self.cancel.set()
            log.exception("update presentation failed")
            self._finish("update_failed")

    def _ready(self):
        if self.closed:
            return
        if self.w.busy:
            self.root.after(500, self._ready)
            return
        if self.w.children or self.w.files.dirty() or self.w.access.dialog is not None:
            self.w.status("update_wait")
            messagebox.showinfo("mathParam", self.w.t("update_wait"), parent=self.root)
            if self.w.files.dirty():
                self.w._call(self.w.files.save)
            if self.w.files.dirty() or self.w.children or self.w.access.dialog is not None:
                self._finish("update_cancelled")
                return
        self.install = self.path
        if not self.w.form.关闭窗口():
            self.install = None
            self._finish("update_cancelled")

    def _end_progress(self):
        if self.dialog is not None:
            dlg, self.dialog = self.dialog, None
            dlg.close()

    def _finish(self, key):
        self._end_progress()
        self.active = False
        if self.manual:
            self.w.status(key, "   " + VERSION if key == "update_latest" else "")
            if key in ("update_latest", "update_failed"):
                fn = messagebox.showerror if key == "update_failed" else messagebox.showinfo
                fn("mathParam " + VERSION, self.w.t(key), parent=self.root)

    def close(self):
        if self.install:
            try:
                if self.selected is None:
                    launch(self.install, self.pending)
                else:
                    launch(self.install, self.pending, self.selected)
                log.info("update installer started for %s", self.pending["version"])
            except Exception:
                self.install = None
                log.exception("installer launch failed")
                self._finish("update_failed")
                return False
        self.closed = True
        self.cancel.set()
        self._end_progress()
        return True
