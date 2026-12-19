"""Propagate an active element mask through a compiled conditional expression."""

import numpy as np

from .model import Diagnostic


AGGREGATES = frozenset({
    "count", "countif", "any", "all", "sumproduct", "min_all", "max_all",
    "sumif", "averageif",
})
REDUCERS = AGGREGATES | {"total", "product", "mean", "norm", "dot", "same_bag", "distinct"}


def _shape(node, scope):
    """Find broadcast dimensions without evaluating the other branch, even for a let."""
    if node.op == "name":
        if isinstance(scope, BranchScope):
            return scope.shape(node.value)
        return np.shape(scope[node.value])
    if node.op in REDUCERS:
        return ()
    if node.op == "array":
        return (len(node.args), *_shape(node.args[0], scope))
    if node.op == "transpose":
        return _shape(node.args[0], scope)[::-1]
    if node.op == "@":
        left, right = (_shape(arg, scope) for arg in node.args)
        return left[:-1] + right[1:]
    if node.op == "pick":
        return _shape(node.args[1], scope)
    for arg in node.args:
        shape = _shape(arg, scope)
        if shape:
            return shape
    return ()


def selected(value, mask):
    if mask is not None and isinstance(value, np.ndarray) and value.shape == mask.shape:
        return value[mask]
    return value


class BranchScope(dict):
    """Resolve a guarded definition only for the rows that actually request it."""

    def __init__(self, scope, steps, work, valid, row_names):
        super().__init__(scope)
        self.steps = steps
        self.work = work
        self.valid = valid
        self.row_names = row_names
        self.shapes = {}
        self.partial = {}

    def shape(self, key):
        if key in self:
            return np.shape(self[key])
        if key not in self.shapes:
            self.shapes[key] = _shape(self.steps[key].expression, self)
        return self.shapes[key]

    def __missing__(self, key):
        value = self.steps[key](self, self.work, valid=self.valid)
        self[key] = value
        return value

    def load(self, key, mask, valid):
        if key in self:
            return selected(self[key], mask)
        # A row-wise any/all is a condition at each observation. In a
        # population even a failing scalar expression invalidates only the
        # candidates that entered this branch.
        if valid is None and key not in self.row_names and self.shape(key) != mask.shape:
            return self[key]
        # Repeated references in one branch share the same computed values.
        previous = self.partial.get(key)
        if previous is not None and previous[0] is mask:
            return previous[1]
        value = self.steps[key](self, self.work, mask=mask, valid=valid)
        self.partial[key] = mask, value
        return value


def choose(condition, branches, scope, work, mask, valid, *, broadcast):
    """Pass only requested positions to each branch. Nested masks retain source coordinates."""
    if not np.ndim(condition):
        branch, other = branches if condition else branches[::-1]
        value = branch(scope, work, valid=valid, mask=mask)
        if broadcast and not np.ndim(value):
            shape = _shape(other.expression, scope)
            if shape:
                if mask is not None and mask.shape == shape:
                    shape = (np.count_nonzero(mask),)
                return np.full(shape, value)
        return value

    results = []
    for keep, branch in zip((condition, ~condition), branches, strict=True):
        if not keep.any():
            continue
        active = keep
        if mask is not None:
            active = mask.copy()
            active[mask] = keep
        good = valid[keep] if valid is not None else None
        value = branch(scope, work, valid=good, mask=active)
        if valid is not None:
            valid[keep] &= good
        results.append((keep, value))
    dtype = complex if any(np.iscomplexobj(v) for _, v in results) else float
    result = np.empty(condition.shape, dtype=dtype)
    for keep, value in results:
        result[keep] = value
    return result


def elements(children, scope, work, mask, span):
    """Do not enter a skipped array literal, including a cell with a domain error."""
    if mask is None:
        result = np.asarray([child(scope, work) for child in children])
    else:
        pieces = []
        for part, child in zip(mask, children, strict=True):
            if not np.any(part):
                continue
            value = child(scope, work, mask=part if np.ndim(part) else None)
            pieces.append(np.broadcast_to(value, (np.count_nonzero(part),)))
        result = np.concatenate(pieces)
    if result.size > 4096:
        raise Diagnostic("E053", span)
    return result


def transposed(child, scope, work, mask):
    if mask is None:
        return np.transpose(child(scope, work))
    values = child(scope, work, mask=mask.T)
    # Transposing a matrix also changes the order in which selected cells appear.
    result = np.empty(mask.T.shape, dtype=np.asarray(values).dtype)
    result[mask.T] = values
    return result.T[mask]


def guard_product(left, right, span):
    bound = int(np.max(np.abs(left))) * int(np.max(np.abs(right))) * left.shape[-1]
    if bound >= 2**53:
        raise Diagnostic("E026", span, "integer_precision")


def matrix_product(first, second, exact, scope, work, mask, span):
    """Project requested output coordinates onto input rows and columns."""
    a, b = _shape(first.expression, scope), _shape(second.expression, scope)
    if mask is None or len(a) == len(b) == 1:
        left, right = first(scope, work), second(scope, work)
        if exact:
            guard_product(left, right, span)
        return left @ right
    rows = mask.any(axis=1) if mask.ndim == 2 else mask
    cols = mask.any(axis=0) if mask.ndim == 2 else mask
    if len(a) == 2:
        active = np.broadcast_to(rows[:, None], a)
        left = first(scope, work, mask=active).reshape(-1, a[1])
    else:
        left = first(scope, work)
    if len(b) == 2:
        active = np.broadcast_to(cols, b)
        right = second(scope, work, mask=active).reshape(b[0], -1)
    else:
        right = second(scope, work)
    if exact:
        guard_product(left, right, span)
    if mask.ndim == 1:
        return left @ right
    pairs = mask[np.ix_(rows, cols)]
    if pairs.all():
        return (left @ right).ravel()
    # Computing a dense rectangle could overflow on an unrequested pair.
    return np.asarray([left[i] @ right[:, j] for i, j in zip(*np.nonzero(pairs))])
