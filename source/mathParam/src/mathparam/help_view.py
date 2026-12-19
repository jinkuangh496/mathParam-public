"""Navigation for the existing, read-only workbench report and help pane."""
from bisect import bisect_right
from functools import partial

from .context_help import line_context_help
from .help_index import context_help, all_index_rows
from .keyword_help import explain_selection
from .logging_api import get_logger

log = get_logger(__name__)
_GROUPS = (("keywords","index_keywords"), ("functions","index_functions"),
           ("methods","algorithm"), ("operators","index_operators"))


class HelpView:
    def __init__(self, work):
        self.work = work
        self.out = out = work.out
        self.cursor = out.cget("cursor")
        self.links = {}
        self.location = None
        # A selection in help should not erase the source selection that opened F1.
        out.configure(exportselection=False)
        out.tag_configure("help_link", foreground=work.colors.primary, underline=True)
        out.tag_bind("help_link", "<Enter>", lambda e: out.configure(cursor="hand2"))
        out.tag_bind("help_link", "<Leave>", lambda e: out.configure(cursor=self.cursor))
        out.tag_bind("help_link", "<Button-1>", self._click)

    def current_block(self, position="insert"):
        nav = self.work.navigator
        nav.flush()
        if not nav.valid or not nav.items:
            return ""
        line = int(self.work.editor.text.index(position).split(".")[0])
        index = max(0, bisect_right(nav.lines, line)-1)
        left, right = nav.offsets[index:index+2]
        return nav.source[left:right]

    def current_line(self, position="insert"):
        """Return the editor line containing ``position`` without its newline."""
        try:
            text = self.work.editor.text
            line = int(text.index(position).split(".")[0])
            return text.get(f"{line}.0", f"{line}.end")
        except Exception:
            log.debug("current line unavailable position=%r", position, exc_info=True)
            return ""

    def explanation(self, term, block, *, line="", column=None, selection="", in_python=None):
        language = self.work.language
        if line:
            return line_context_help(
                line, term, language, column=column, block=block, selection=selection, in_python=in_python,
            )
        return context_help(term, block, language) if block else explain_selection(term, language)

    def cursor_help(self, term="", *, position="insert", selection=""):
        """Explain the current line and focused term at a Tk text position."""
        language = self.work.language
        try:
            index = self.work.editor.text.index(position)
            line_number, column = (int(part) for part in index.split("."))
        except Exception:
            log.debug("cursor help position fallback position=%r", position, exc_info=True)
            line_number, column = 1, 0
            index = "1.0"
        line = self.current_line(index)
        block = self.current_block(index)
        log.debug("cursor help language=%s line=%d column=%d selection=%s",
                  language, line_number, column, bool(selection.strip() if isinstance(selection, str) else False))
        return line_context_help(
            line, term, language, column=column, block=block, selection=selection,
        )

    def _click(self, event):
        for tag in self.out.tag_names(f"@{event.x},{event.y}"):
            if tag in self.links:
                self.work._call(self.links[tag])
                return "break"

    def _link(self, label, action):
        # Reuse tags across renders. Only one event binding serves the whole index.
        tag = "help_item_" + str(len(self.links))
        self.links[tag] = action
        self.out.insert("end",label,("body", "help_link", tag))

    def _jump(self, group):
        w = self.work
        if w._help_content or w._topic != "guide":
            w._topic_source = w._help_block = ""
            w.display_help("", "guide")
        self.out.yview("help_" + group)

    def _term(self, name):
        w = self.work
        log.debug("opening indexed help term=%s",name)
        self.location = self.out.yview()[0]
        w._line_help = None
        w._topic_source = name
        w._help_block = self.current_block()
        w.display_help(self.explanation(name,w._help_block), "help_topic")

    def _back(self):
        if self.location is not None and self.work._help_content:
            fraction, self.location = self.location, None
            self._jump("keywords")
            self.out.yview_moveto(fraction)
        else:
            self.work.helping = False
            self.work.render()

    def header(self):
        w = self.work
        self.links.clear()
        self.out.configure(cursor=self.cursor)
        if not w._help_content:
            self.location = None
        self._link(w.t("search_find")+"  Ctrl+F", w.search.open)
        self.out.insert("end","     ")
        self._link(w.t("manual"), w.open_manual)
        self.out.tag_raise("help_link", "body")
        for group, title in _GROUPS:
            self.out.insert("end","     ")
            self._link(w.t(title), partial(self._jump, group))
        self.out.insert("end","     ")
        self._link(w.t("index_back") if self.location is not None else w.t("search_close"), self._back)
        self.out.insert("end","\n\n")

    def index(self):
        w = self.work
        self.out.insert("end", w.t("index_hint")+"\n", "muted")
        for (group,title), entries in zip(_GROUPS, all_index_rows(w.language), strict=True):
            mark = "help_"+group
            self.out.mark_set(mark, "end-1c")
            self.out.mark_gravity(mark,"left")
            order = "" if group == "operators" else "    A–Z"
            self.out.insert("end",f'{w.t(title)}{order}    ·    {len(entries)}\n',"heading")
            for name, syntax, description in entries:
                self._link(name, partial(self._term, name))
                self.out.insert("end","    "+description+"\n","body")
                example = syntax
                if group == "keywords" and name.casefold() not in syntax.casefold():
                    example = f"{name} {syntax}"
                self.out.insert("end","    "+example+"\n","muted")
            self.out.insert("end","\n")
