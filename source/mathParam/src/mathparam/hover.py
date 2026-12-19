"""One transient help bubble per designer form, including composite controls."""
import tkinter as tk
from tkinter import ttk

from .logging_api import get_logger
from .hint_settings import region

log = get_logger(__name__)


class HoverHelp:
    """Bind at the toplevel so a tip never replaces a component's own mouse bindings."""

    def __init__(self, form, *, policy=None):
        self.main = policy is not None
        data = getattr(form,"_输入数据",None) or {}
        self.policy = policy or data.get("hint_policy")
        self._areas = {}
        if self.policy is not None:
            self.policy.listeners.add(self)
        self.root = form.root
        self.ui = form.ui
        self.active = self.pending = self.popup = None
        self.messages = {}
        self.family = "TkDefaultFont"
        for event in ("<Enter>", "<Motion>"):
            self.root.bind(event, self._enter, add="+")
        for event in ("<Leave>", "<ButtonPress>", "<KeyPress>", "<Unmap>", "<MouseWheel>"):
            self.root.bind(event, self.dismiss, add="+")
        self.root.bind("<Destroy>", self._destroy, add="+")

    def set(self, mapping, family):
        self.dismiss()
        self.family = family
        self.messages = {self.ui[name]: text for name, text in mapping.items() if text}
        self._areas = {self.ui[name]: region(name) if self.main else "child" for name in mapping}

    def enabled(self, control):
        return self.policy is None or self.policy.allows(self._areas.get(control,"child"))

    def _destroy(self, event):
        if event.widget is self.root or event.widget is self.active:
            self.dismiss()

    def _enter(self, event):
        control = event.widget
        while control not in self.messages:
            if control is self.root or not hasattr(control, "master"):
                control = None
                break
            control = control.master
        if control is not None and not self.enabled(control):
            control = None
        if control is self.active:
            return
        self.dismiss()
        if control is not None:
            self.active = control
            self.pending = self.root.after(480, self._show)

    def dismiss(self, event=None):
        self.active = None
        if self.pending is not None:
            self.root.after_cancel(self.pending)
            self.pending = None
        if self.popup is not None:
            tip, self.popup = self.popup, None
            tip.destroy()

    def _show(self):
        self.pending = None
        parent = self.root
        if self.active is None or not self.enabled(self.active) or not self.active.winfo_viewable():
            return
        try:
            x, y = parent.winfo_pointerxy()
            tip = self.popup = tk.Toplevel(parent, takefocus=False)
            tip.withdraw()
            tip.overrideredirect(True)
            tip.transient(parent)
            tip.attributes("-topmost", True)
            ttk.Label(tip, text=self.messages[self.active], padding=(12, 8),
                      justify="left", font=(self.family, 10), wraplength=390,
                      relief="solid", borderwidth=1).pack()
            tip.update_idletasks()
            if self.popup is not tip:
                return
            left, top = x + 14, y + 21
            if left + tip.winfo_reqwidth() > parent.winfo_screenwidth():
                left = x - tip.winfo_reqwidth() - 8
            if top + tip.winfo_reqheight() > parent.winfo_screenheight():
                top = y - tip.winfo_reqheight() - 10
            tip.geometry(f"+{left}+{top}")
            tip.deiconify()
        except tk.TclError:
            log.exception("transient help unavailable")
            self.dismiss()
