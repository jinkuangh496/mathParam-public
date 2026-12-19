"""Stop messages go to Tk, commands go back to the isolated model worker."""
from queue import Empty, SimpleQueue


class DebugChannel:
    def __init__(self, cancel, saved=None):
        self._cancel = cancel
        self._stops = SimpleQueue()
        self._commands = SimpleQueue()
        self.finished = False
        self.summary = ""
        self.sources = ()
        self.breakpoints = set()
        self.conditions = {}
        self._last_conditions = {}
        self._reset = set()
        self._saved = {} if saved is None else saved
        self._sent = False

    def bind(self, sources):
        self.sources = sources
        for i, source in enumerate(sources):
            for line, condition in self._saved.get((source.filename, source.digest), {}).items():
                self.breakpoints.add((i, line))
                if condition:
                    self.conditions[i, line] = condition

    def save_breakpoints(self):
        """Keep debugger preferences in this window, keyed by exact frozen code."""
        # Removing and restoring the same condition during one pause is a
        # new counter, even when the final set looks identical on resume.
        self._reset.update(key for key, expr in self._last_conditions.items()
                           if self.conditions.get(key) != expr)
        for i, source in enumerate(self.sources):
            key = (source.filename, source.digest)
            lines = {line: self.conditions.get((index, line), "")
                     for index, line in self.breakpoints if index == i}
            self._saved.pop(key, None)
            if lines:
                self._saved[key] = lines
        while len(self._saved) > 64:
            self._saved.pop(next(iter(self._saved)))

    def __call__(self, frame):
        source = self.sources[frame["source_index"]]
        line = frame["line"]
        self._stops.put(dict(frame, code=source.code, source_line=line,
                             mp_line=source.first_line + line - 1 if source.filename == "<inline>" else None))
        while not self._cancel.is_set():
            try:
                return self._commands.get(timeout=.1)
            except Empty:
                pass
        return "stop"

    def poll(self):
        try:
            return self._stops.get_nowait()
        except Empty:
            return None

    def reply(self, command):
        if not self.finished:
            if command in ("step", "next", "continue") and (self.breakpoints or self._sent):
                self._sent = bool(self.breakpoints)
                keys = sorted(self.breakpoints)
                points = [[*key, self.conditions[key]] if key in self.conditions else list(key)
                          for key in keys]
                command = dict(action=command, breakpoints=points)
                if self._reset:
                    command["reset_hits"] = [i for i, key in enumerate(keys) if key in self._reset]
                    self._reset.clear()
                self._last_conditions = self.conditions.copy()
            self._commands.put(command)

    def cancel(self):
        self._cancel.set()

    def finish(self, summary):
        self.summary = summary
        self.finished = True
        self.sources = ()
