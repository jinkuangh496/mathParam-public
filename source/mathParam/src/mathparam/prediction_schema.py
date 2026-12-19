"""Immutable, non-executing prediction declarations shared by all three clients."""
from dataclasses import dataclass
from .model import Span


@dataclass(frozen=True)
class PredictionSource:
    name: str
    code: str  # frozen source text (never included in previews)
    filename: str  # display path, or <inline>
    digest: str  # SHA-256 over original bytes
    span: Span = Span()
    first_line: int = 1  # first source line within question, 1 for file
    role: str = "entry"  # entry or dependency
    module: str = ""  # explicit top-level import name for frozen sibling modules


@dataclass(frozen=True)
class PredictionArg:
    kind: str  # "column", "parameter", "constant", "tables", "table", "slice"
    name: str = ""  # column/parameter name or column of slice
    value: object = None  # numeric constant, or constant vector
    table_id: int = 0  # original one-based id for table/slice
    start: int = 1  # inclusive before masking
    stop: int | None = None
    span: Span = Span()


@dataclass(frozen=True)
class PredictionCall:
    name: str
    args: tuple[PredictionArg, ...]
    outputs: tuple[str, ...]
    table_ids: tuple[int, ...]  # original one-based ids
    axis: str = ""  # observed coordinate column, "" for direct
    method: str = ""  # linear, pchip, nearest, previous, exact
    span: Span = Span()


@dataclass(frozen=True)
class PredictionTable:
    id: int  # original one-based id, same order as model.data_blocks
    meta: tuple[tuple[str, float | str | tuple[float, ...]], ...] = ()
    start: int = 1  # original selected range before missing mask
    stop: int | None = None
    total: int = 0  # unselected source table length


@dataclass(frozen=True)
class PredictionSpec:
    sources: tuple[PredictionSource, ...]
    calls: tuple[PredictionCall, ...]
    tables: tuple[PredictionTable, ...]
    auxiliary: tuple = ()  # non-scoring tables explicitly referenced by a predictor
    strings: tuple[tuple[str, str], ...] = ()
    loss_entry: str = ""
    use_mp: bool = False
    context_params: tuple[str, ...] = ()
    context_constants: tuple[tuple[str, object], ...] = ()
    context_derived: tuple[str, ...] = ()
    context_title: str = ""
