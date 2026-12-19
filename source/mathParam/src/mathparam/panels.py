"""Shared event and translation plumbing for designer-owned forms."""
from functools import partial
from itertools import count
from time import perf_counter
from tkinter import font

from .i18n import tr, choose_font
from .hover import HoverHelp
from .logging_api import get_logger
from .model import Diagnostic
from .panel_find import PanelFind
from .report import describe_issue

log = get_logger(__name__)


class FormStyle:
    """Namespace the image elements created by one transient PY880 form.

    Tk keeps registered elements for the lifetime of a theme. A closed form's
    Python widget IDs can be reused while those elements are still registered.
    Delegate the designer's layouts and settings intact, translating only the
    app-local element names on the way into ttk. No changes to the shared Style.
    """
    _serial = count(1)

    def __init__(self, style):
        self._style = style
        self._prefix = f"MathParamWindow{next(self._serial)}."
        self._aliases = {}
        log.debug("starting child style scope %s", self._prefix)

    def __getattr__(self, name):
        return getattr(self._style, name)

    def element_create(self, elementname, etype, *args, **kw):
        if etype == "image" and elementname.startswith("Py880Round") and ".surface" in elementname:
            self._aliases[elementname] = self._prefix + elementname
            elementname = self._aliases[elementname]
        return self._style.element_create(elementname, etype, *args, **kw)

    def layout(self, style, layoutspec=None):
        if isinstance(layoutspec, (list, tuple)) and self._aliases:
            # PY880 emits one top-level surface per rounded dropdown.
            layoutspec = [(self._aliases.get(element, element), options) for element, options in layoutspec]
        return self._style.layout(style, layoutspec)


class Panel:
    def __init__(self, form, status_name, title_key):
        self.form = form
        self.ui = form.ui
        self.data = form._输入数据 or {}
        self.access = self.data.get("access")
        self.lang = self.data.get("language", "zh_CN")
        self.status = self.ui[status_name]
        self.family = choose_font(self.lang, font.families(root=form.root))
        form.root.title("mathParam    ·    " + self.t(title_key))
        self.status.configure(font=(self.family, 10))
        self.hints = HoverHelp(form)
        self._captions = {}

    def t(self, key):
        return tr(self.lang, key)

    def permitted(self, action):
        if self.access is not None:
            return self.access.allow(action)
        self.status.configure(text=self.t("license_unavailable"))
        log.warning("child without main authorization action=%s",action)
        return False

    def labels(self, keys):
        self._captions.update(keys)
        for name, key in keys.items():
            title = name.endswith("标题") and name not in ("表格标题", "差异标题")
            value = self.t(key)
            self.ui[name].configure(text=value, font=(self.family, 14 if title else (9 if len(value)>10 else 10),
                                                      "bold" if title else "normal"))

    def help_controls(self, keys):
        self.hints.set({name: self.t(key) for name, key in {**self._captions, **keys}.items()}, self.family)

    def enable_find(self, widget):
        """Attach read-only panel find shortcuts once to one help or preview text."""
        controller = getattr(self, "_panel_find", None)
        if controller is not None and controller.widget is widget:
            return controller
        if controller is not None:
            controller.close()
        self._panel_find = PanelFind(self, widget)
        return self._panel_find

    def dropdown(self, name, values, selected=0):
        menu = self.ui[name]
        menu.configure(font=(self.family, 10))
        menu.set_items(list(values) or ["—"], silent=True)
        menu.set_selected_indices([selected], silent=True)

    def bind(self, actions):
        for name, action in actions.items():
            self.ui[name].configure(command=partial(self.call, action))

    def call(self, action, *args):
        started = perf_counter()
        log.debug("panel start %s", self.__class__.__name__)
        try:
            return action(*args)
        except Diagnostic as issue:
            self.status.configure(text=issue.code + "    " + self.t(issue.code))
            self.show_error(issue.as_dict())
            log.info("panel rejected code=%s", issue.code)
        except Exception:
            log.exception("panel failed")
            self.status.configure(text=self.t("E057"))
        finally:
            log.debug("panel end elapsed=%.6f", perf_counter()-started)

    def show_error(self, issue):
        self.write(self.output, describe_issue(issue, self.lang))

    @staticmethod
    def write(widget, text, editable=False):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        widget.configure(state="normal" if editable else "disabled")
        widget.yview_moveto(0)

    def enable(self, keys, on):
        for name in keys:
            self.ui[name].configure(state="normal" if on else "disabled")
