"""Immutable syntax-independent values shared by the desktop, CLI and model SDK."""
from dataclasses import dataclass, fields, is_dataclass, replace
from functools import cached_property
import hashlib
import json


@dataclass(frozen=True, slots=True)
class Span:
    line: int = 1
    column: int = 1
    end_line: int = 1
    end_column: int = 1


class Diagnostic(Exception):
    """A stable message ID and location. Human text is resolved at display time."""

    def __init__(self, code: str, span: Span = Span(), detail: str = "", *, related: Span | None = None):
        super().__init__(code, span, detail)
        self.code = code
        self.span = span
        self.detail = detail
        self.related = related

    def as_dict(self, offset=0):
        def location(span):
            return dict(line=span.line + offset, column=span.column,
                        end_line=span.end_line + offset, end_column=span.end_column)
        issue = dict(code=self.code, detail=self.detail, **location(self.span))
        if self.related:
            issue["related"] = location(self.related)
        return issue


class InvalidTrial(Diagnostic):
    """A counted candidate outside the numerical domain, never a model value."""


# Compatibility for integrations which already catch the original fit signal.
InvalidFitTrial = InvalidTrial


class RunStopped(Exception):
    """Control flow from a callback. No further work may be submitted."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code
        self.roots = ()


@dataclass(frozen=True, slots=True)
class Expr:
    op: str
    value: float | str | None = None
    args: tuple["Expr", ...] = ()
    span: Span = Span()


@dataclass(frozen=True, slots=True)
class Parameter:
    name: str
    kind: str = "real"
    lower: float | None = None
    upper: float | None = None
    start: float | None = None
    choices: tuple[float, ...] = ()
    search: tuple[float, float] | None = None
    inferred: bool = False
    binding: str = "global"
    group: str | None = None
    span: Span = Span()
    decimals: int | None = None

    @property
    def fixed(self) -> bool:
        return self.lower is not None and self.upper is not None and self.lower == self.upper


@dataclass(frozen=True, slots=True)
class Fit:
    column: str
    expr: Expr
    weight: str | None = None


@dataclass(frozen=True, slots=True)
class PlotSpec:
    """One-based source column positions, independent of the response mask."""
    kind: str
    columns: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class DataBlock:
    """A native table and its own response formulas, before masking or grouping."""
    index: int
    columns: tuple[str, ...]
    rows: tuple[tuple[float | None, ...], ...]
    fits: tuple[Fit, ...]
    name: str = ""
    source: str = ""
    start_line: int = 1
    row_numbers: tuple[int, ...] = ()
    source_lines: tuple[int, ...] = ()
    from_columns: bool = False
    explicit_rows: bool = False
    fit_masks: tuple[tuple[bool, ...], ...] = ()
    selection: str = ""


@dataclass(frozen=True, slots=True)
class Relation:
    left: Expr
    op: str
    right: Expr


@dataclass(frozen=True, slots=True)
class Strategy:
    method: str | None = None
    seed: int | None = None
    max_fe: int | None = None
    stages: tuple[tuple[str, int, int | None], ...] = ()
    max_rhs: int | None = None
    max_analysis: int | None = None
    patience: int | None = None
    min_delta: float | None = None
    eq_atol: float | None = None
    eq_rtol: float | None = None
    target: float | None = None
    rounding: str | None = None
    fast_fit: int | None = None
    fast_refine: str | None = None
    polish: bool | None = None


def fingerprint(data) -> str:
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _semantic(value):
    if isinstance(value, DataBlock):
        # Physical locations and display labels do not change the numeric problem.
        return {key: _semantic(getattr(value, key)) for key in ("columns", "rows", "fits")}
    if is_dataclass(value):
        result = {f.name: _semantic(getattr(value, f.name)) for f in fields(value)
                  if f.name not in {"span", "first_line", "title", "strategy", "plot_spec", "warnings", "presentation"}
                  and not (f.name in {"dynamics", "toolbox", "prediction"} and getattr(value, f.name) is None)
                  and not (f.name in {"strings", "loss_entry", "use_mp", "context_params",
                                      "context_constants", "context_derived", "context_title"}
                           and not getattr(value, f.name))
                  and not (f.name == "loss" and value.loss == "sse")
                  and not (isinstance(value, Model) and f.name == "tables" and len(value.tables) <= 1)
                  and not (f.name in ("sweeps", "samples", "readouts") and not getattr(value, f.name))}
        if isinstance(value, Model):
            for key in ("eq_atol", "eq_rtol"):
                tolerance = getattr(value.strategy, key)
                if tolerance is not None:
                    result[key] = tolerance
        if isinstance(value, Model) and value.strategy.rounding is not None:
            result["rounding"] = value.strategy.rounding
        if isinstance(value, Model) and any(t.fit_masks for t in value.tables):
            result["fit_masks"] = [t.fit_masks for t in value.tables]
        if isinstance(value, Model) and value.prediction is not None:
            if value.prediction.use_mp:
                result["prediction_title"] = value.title
            result["prediction_table_identity"] = [
                {"id": table.index, "name": table.name, "source": table.source,
                 "row_numbers": list(table.row_numbers)}
                for table in value.tables
            ]
        return result
    if isinstance(value, tuple):
        return [_semantic(x) for x in value]
    return value


@dataclass(frozen=True)
class Model:
    task: str
    parameters: tuple[Parameter, ...]
    title: str = ""
    columns: tuple[str, ...] = ()
    rows: tuple[tuple[float | None, ...], ...] = ()
    definitions: tuple[tuple[str, Expr], ...] = ()
    fits: tuple[Fit, ...] = ()
    objective: Expr | None = None
    equations: tuple[Relation, ...] = ()
    constraints: tuple[Relation, ...] = ()
    missing: str = "error"
    dynamics: object = None
    strategy: Strategy = Strategy()
    toolbox: str | None = None
    sweeps: tuple[tuple[str, tuple[float, ...]], ...] = ()
    readouts: tuple[tuple[str, Expr], ...] = ()
    tables: tuple[DataBlock, ...] = ()
    loss: str = "sse"
    plot_spec: PlotSpec | None = None
    parameter_constraints: tuple[Relation, ...] = ()
    warnings: tuple[tuple[str, Span, str], ...] = ()
    prediction: object = None
    presentation: tuple = ()

    @cached_property
    def fingerprint(self):
        return fingerprint({"semantics": 1, "model": _semantic(self)})

    @cached_property
    def data_blocks(self) -> tuple[DataBlock, ...]:
        """Legacy programmatic Models remain valid, including replace(model, rows=...)."""
        if len(self.tables) > 1:
            return self.tables
        if not self.rows:
            return ()
        block = self.tables[0] if self.tables else DataBlock(1, self.columns, self.rows, self.fits)
        same = len(block.row_numbers) == len(self.rows)
        return (replace(block, rows=self.rows, columns=self.columns, fits=self.fits,
                        row_numbers=block.row_numbers if same else tuple(range(1, len(self.rows)+1)),
                        source_lines=block.source_lines if same else (),
                        explicit_rows=block.explicit_rows and same),)

    @cached_property
    def response_cells(self) -> int:
        return sum(len(t.rows)*len(t.fits) for t in self.data_blocks)

    @cached_property
    def layout(self):
        """Keep source row identity intact even when a response is excluded from scoring."""
        if len(self.rows) * sum(p.binding != "global" for p in self.parameters) > 1_000_000:
            raise Diagnostic("E053", detail="bindings")
        expanded = []
        bindings = []
        for p in self.parameters:
            offset = len(expanded)
            if p.binding == "global":
                expanded.append(p)
                bindings.append(offset)
            elif p.binding == "row":
                if self.task != "fit" or not self.rows:
                    raise Diagnostic("E021", p.span, p.name)
                if offset + len(self.rows) > 4096:
                    raise Diagnostic("E013", p.span, p.name)
                bindings.append(tuple(range(offset, offset + len(self.rows))))
                expanded.extend(replace(p, name=f"{p.name}@{i+1}", binding="global")
                                for i in range(len(self.rows)))
            elif p.binding == "group" and p.group in self.columns and self.rows:
                column = self.columns.index(p.group)
                indices, seen = [], {}
                for row in self.rows:
                    key = row[column]
                    if key is None:
                        raise Diagnostic("E031", p.span, p.group)
                    if key not in seen:
                        if len(expanded) >= 4096:
                            raise Diagnostic("E013", p.span, p.name)
                        seen[key] = len(expanded)
                        expanded.append(replace(p, name=f"{p.name}@{key}", binding="global", group=None))
                    indices.append(seen[key])
                bindings.append(tuple(indices))
            else:
                raise Diagnostic("E021", p.span, p.name)
            if len(expanded) > 4096:
                raise Diagnostic("E013", p.span, p.name)
        return tuple(expanded), tuple(bindings)

    @property
    def expanded_parameters(self):
        return self.layout[0]

    @property
    def parameter_names(self):
        return tuple(p.name for p in self.expanded_parameters)

    @property
    def inferred(self):
        return tuple(p.name for p in self.expanded_parameters if p.inferred)


@dataclass(frozen=True, slots=True)
class Evaluation:
    parameters: tuple[float, ...]
    objective: float | None
    residuals: tuple[float, ...] = ()
    weighted: tuple[float, ...] = ()
    margins: tuple[float, ...] = ()
    feasible: bool = True
    is_root: bool = False
    predictions: tuple[float, ...] = ()
    observed: tuple[float, ...] = ()
    weights: tuple[float, ...] = ()
    violations: tuple[float, ...] = ()
    equation_sides: tuple[tuple[float, float], ...] = ()
    value: object = None
    trajectory: object = None
    # Optional values measured at the same coordinates as the original objective.
    components: tuple[float, ...] = ()
