"""Per-user hover preferences and live preview for the designer-owned hint settings window."""
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter
import tkinter as tk
from weakref import WeakSet

from . import documents
from .logging_api import get_logger
from .model import Diagnostic
from .toolbox_profile import profile_root

log = get_logger(__name__)
FIELDS = {"enabled":"启用提示","editor":"代码提示","navigation":"导航提示","run":"运行提示",
          "report":"报告提示","plot":"绘图提示","points":"取点提示","child":"子窗提示"}
GROUPS = frozenset(FIELDS)-{"enabled"}
REGIONS = {
    "editor": ("模型文本","行号画布","编辑位置"),
    "navigation": ("代码块选择","上块按钮","下块按钮","代码块计数","代码块标签"),
    "report": ("报告选择","报告文本"),
    "plot": ("数据图表","图面选择","图横列","图纵列"),
}
_REGIONS = {name:area for area,names in REGIONS.items() for name in names}


def region(name):
    return _REGIONS.get(name, "run")


@dataclass(frozen=True, slots=True)
class Preferences:
    enabled: bool = True
    hidden: frozenset[str] = frozenset()
    digest: str | None = None

    def allows(self, area):
        return self.enabled and area not in self.hidden


def _pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate preference")
    return result


def load_preferences():
    """Default on, without creating a user directory or changing unrelated settings."""
    try:
        path = profile_root()/"hover.json"
        try:
            size = path.lstat().st_size
        except FileNotFoundError:
            return Preferences()
        if size > 4096:
            raise ValueError("too large")
        raw = documents._read(documents._local(path,{".json"}))
        obj = json.loads(raw.decode("utf-8"),object_pairs_hook=_pairs)
        if (not isinstance(obj,dict) or set(obj) != {"format","version","enabled","hidden"} or
                obj["format"]!="mathParam.hover" or type(obj["version"]) is not int or obj["version"]!=1 or
                type(obj["enabled"]) is not bool or not isinstance(obj["hidden"],list) or
                any(not isinstance(k,str) or k not in GROUPS for k in obj["hidden"]) or
                len(set(obj["hidden"])) != len(obj["hidden"])):
            raise ValueError("invalid hover preferences")
        return Preferences(obj["enabled"],frozenset(obj["hidden"]),sha256(raw).hexdigest())
    except (OSError, ValueError, RecursionError) as exc:
        raise Diagnostic("E035",detail="hover") from exc


def save_preferences(value):
    """Persist only the switch and hidden groups. Reject edits from a stale window."""
    if (not isinstance(value, Preferences) or type(value.enabled) is not bool or
            type(value.hidden) is not frozenset or not value.hidden <= GROUPS):
        raise Diagnostic("E052",detail="hover")
    start=perf_counter()
    try:
        data=json.dumps(dict(format="mathParam.hover",version=1,enabled=value.enabled,
                             hidden=sorted(value.hidden)),separators=(",",":")).encode("utf8")
        folder=profile_root()
        folder.mkdir(parents=True,exist_ok=True)
        path=documents._local(profile_root()/"hover.json",{".json"})
        with documents._writer_lock(path):
            before=load_preferences()
            if before.digest != value.digest:
                raise Diagnostic("E041",detail="hover")
            if before == value:
                return value
            temp=NamedTemporaryFile(mode="w+b",dir=folder,prefix=".hover-",delete=False)
            staged=Path(temp.name)
            try:
                with temp:
                    documents._verified(temp,data)
                if load_preferences().digest != value.digest:
                    raise Diagnostic("E041",detail="hover")
                if before.digest is None and os.name=="nt":
                    os.rename(staged,path)
                else:
                    os.replace(staged,path)
            finally:
                staged.unlink(missing_ok=True)
        log.info("hover preferences saved enabled=%s hidden=%d elapsed=%.4f",
                 value.enabled,len(value.hidden),perf_counter()-start)
        return Preferences(value.enabled,value.hidden,sha256(data).hexdigest())
    except OSError as exc:
        log.exception("writing hover preferences failed")
        raise Diagnostic("E054",detail="hover") from exc


class HintPolicy:
    def __init__(self):
        self.listeners = WeakSet()
        self.value = Preferences()
        self.refresh()

    def refresh(self):
        try:
            self.apply(load_preferences())
        except Diagnostic:
            log.exception("hover preferences unreadable, retaining active settings")

    def allows(self, area):
        return self.value.allows(area)

    def apply(self, value):
        self.value = value
        for listener in tuple(self.listeners):
            listener.dismiss()
        log.debug("hover preferences applied enabled=%s hidden=%s", value.enabled, sorted(value.hidden))


class HintPanel:
    def __init__(self, form):
        self.form, self.ui = form, form.ui
        data = form._输入数据 or {}
        self.work = data.get("owner")
        self.policy = data.get("hint_policy") or HintPolicy()
        self.policy.refresh()
        self.before = self.policy.value
        self.saved = False
        self.values = {}
        for name, key in FIELDS.items():
            value = self.before.enabled if name == "enabled" else name not in self.before.hidden
            var = self.values[name] = tk.BooleanVar(master=form.root, value=value)
            self.ui[key].configure(variable=var)
        self.translate(data.get("language","zh_CN"))
        self.preview()
        log.info("hover preferences window opened groups=%d",len(GROUPS))

    def translate(self, lang):
        from .i18n import choose_font, tr
        from tkinter import font
        self.lang = lang
        family=choose_font(lang,font.families(root=self.form.root))
        self.form.root.title("mathParam   ·   "+tr(lang,"hint_settings"))
        for name,key in FIELDS.items():
            self.ui[key].configure(text=tr(lang,"hint_"+name))
        self.ui["提示标题"].configure(text=tr(lang,"hint_title"),font=(family,14,"bold"))
        self.ui["提示说明"].configure(text=tr(lang,"hint_explain"),font=(family,10),
                                       wraplength=self.form.root.winfo_fpixels("4.8i"),justify="left")
        self.ui["提示状态"].configure(font=(family,10))
        self.ui["应用设置"].configure(text=tr(lang,"hint_ok"),font=(family,10))
        self.ui["取消设置"].configure(text=tr(lang,"hint_cancel"),font=(family,10))

    def bind_actions(self):
        for key in FIELDS.values():
            self.ui[key].configure(command=self.preview)
        self.ui["应用设置"].configure(command=self.accept)
        self.ui["取消设置"].configure(command=self.form.关闭窗口)
        self.form.root.bind("<Escape>",lambda e:self.form.关闭窗口(),add="+")
        self.form.root.bind("<Return>",lambda e:self.accept(),add="+")

    def preview(self):
        enabled=self.values["enabled"].get()
        hidden=frozenset(name for name in GROUPS if not self.values[name].get())
        for name in GROUPS:
            self.ui[FIELDS[name]].configure(state="normal" if enabled else "disabled")
        self._apply(Preferences(enabled,hidden,self.before.digest))

    def _apply(self,value):
        self.policy.apply(value)
        if self.work:
            self.work.plot._leave(None)
            self.work.status(*self.work._status)

    def accept(self):
        from .i18n import tr
        try:
            value = save_preferences(self.policy.value)
        except Diagnostic as exc:
            log.exception("hover preferences save rejected code=%s",exc.code)
            self.ui["提示状态"].configure(text=tr(self.lang,exc.code),bootstyle="danger")
            return
        self._apply(value)
        self.saved = True
        self.form.关闭窗口()

    def close(self):
        if not self.saved:
            self._apply(self.before)
        log.info("hover preferences window closed saved=%s",self.saved)
        return True
