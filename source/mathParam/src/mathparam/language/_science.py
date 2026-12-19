"""P7 lexical scoping, bounded array expansion and shape checks. No numerical execution."""
from dataclasses import dataclass, replace
from math import prod

from ..logging_api import get_logger
from ..model import Diagnostic, Expr
from ._expression import MAX_EXPR_NODES, MAX_INDEX, MAX_TOTAL_NODES, each_range, indexed
from ._lex import (ARRAY_REDUCTIONS, CALCULUS, LOGICAL_OPS, LOGIC_REDUCTIONS, MAX_DEPTH,
                   PAIRED_REDUCTIONS, PREDICATES, REDUCTIONS)

MAX_ELEMENTS = MAX_EXPR_NODES
log = get_logger(__name__)


class _Expansion:
    """Resolve forward-declared arrays and bind each indexes before regular name binding."""

    def __init__(self, block=None):
        self.calculator = block is None or block.task == "calculate"
        self.declared = {} if block is None else block.declarations
        self.arrays = {} if block is None else block.arrays
        self.param_names = (() if block is None else
                            tuple(name for name, _ in block.param_data.get("names", ())))
        # Resolve named loop endpoints before parameter inference. Neither fitted
        # parameters nor sweeps may change the shape of a compiled model.
        self.definitions = {} if block is None else block.definitions
        self.sweeps = () if block is None else block.sweeps
        self.loops = {}
        self.relation_index = None
        self.loop_names = {}
        self.free_names = {}
        self.local = None
        self.integrating = False
        self.left = MAX_TOTAL_NODES

    def _charge(self, node, count=1):
        self.left -= count
        if self.left < 0:
            raise Diagnostic("E013", node.span)

    def _bound(self, node):
        if node.op == "number":
            return int(node.value)
        expr = self.definitions.get(node.value)
        if (expr is None or expr.op != "number" or node.value in self.sweeps
                or abs(expr.value) > MAX_INDEX or int(expr.value) != expr.value):
            raise Diagnostic("E028", node.span, node.value, related=self.declared.get(node.value))
        return int(expr.value)

    def _axis(self, sub, declared, origin):
        if sub.op == "_slice":
            lo, hi = (int(v.value) for v in sub.args)
            if lo not in declared:
                raise Diagnostic("E028", sub.args[0].span, related=origin)
            if lo > hi or hi not in declared:
                raise Diagnostic("E028", sub.args[1].span, related=origin)
            return range(lo, hi+1)
        value = self.loops.get(sub.value) if sub.op == "name" else int(sub.value)
        if value is None or value not in declared:
            raise Diagnostic("E028", sub.span, str(sub.value), related=origin)
        return value

    def _selection(self, ref):
        name = ref.value
        axes = self.arrays.get(name)
        origin = self.declared.get(name)
        if axes is None or (ref.args and len(axes) != len(ref.args)):
            raise Diagnostic("E028", ref.span, name, related=origin)
        if name == "paramNames":
            if len(axes) != 1:
                raise Diagnostic("E028", ref.span, name, related=origin)
            axis = self._axis(ref.args[0], axes[0], origin) if ref.args else axes[0]
            if isinstance(axis, int):
                if not 1 <= axis <= len(self.param_names):
                    raise Diagnostic("E028", ref.span, name, related=origin)
                return Expr("name", self.param_names[axis-1], span=ref.span)
            self._charge(ref, len(axis))
            return Expr("array", args=tuple(
                Expr("name", self.param_names[i-1], span=ref.span) for i in axis), span=ref.span)
        if ref.args:
            axes = tuple(self._axis(s, axis, origin) for s, axis in zip(ref.args, axes))
        lengths = [len(axis) for axis in axes if isinstance(axis, range)]
        if len(lengths) > 2:
            raise Diagnostic("E028", ref.span, name, related=origin)
        self._charge(ref, prod(lengths))

        def build(path):
            if len(path) == len(axes):
                return Expr("name", indexed(name, path), span=ref.span)
            axis = axes[len(path)]
            if isinstance(axis, int):
                return build((*path, axis))
            return Expr("array", args=tuple(build((*path, i)) for i in axis), span=ref.span)

        return build(())

    def visit(self, node, *, predicate=False):
        self._charge(node)
        key = node.value
        if node.op == "_each":
            if key in self.loops or key == self.local or key in self.declared:
                origin = self.loop_names.get(key) if key in self.loops else self.declared.get(key)
                raise Diagnostic("E020", node.span, key, related=origin)
            if key in self.free_names:
                raise Diagnostic("E021", self.free_names[key], key, related=node.span)
            self.loop_names[key] = node.span
            body, lo, hi = node.args
            members = []
            for value in each_range(self._bound(lo), self._bound(hi), node.span):
                self.loops[key] = value
                members.append(self.visit(body))
            del self.loops[key]
            return Expr("array", args=tuple(members), span=node.span)
        if node.op == "_index":
            if self.local is not None and self.calculator:
                raise Diagnostic("E021", node.span, key)
            return self._selection(node)
        if node.op == "name":
            if key in self.loops:
                value = self.loops[key]
                if value < 0 and key == self.relation_index:
                    # A handwritten negative scalar is a unary minus. Subscripts
                    # still use the signed coordinate, as do existing reductions.
                    self._charge(node)
                    positive = Expr("number", float(-value), span=node.span)
                    return Expr("-", args=(positive,), span=node.span)
                return Expr("number", float(value), span=node.span)
            if key == self.local:
                return Expr("local", key, span=node.span)
            if (self.local is not None and self.calculator
                    and not (self.integrating and key in self.declared)):
                raise Diagnostic("E021", node.span, key)
            if self.calculator and key == "i" and key not in self.declared:
                return Expr("imag", span=node.span)
            if key in self.loop_names:
                raise Diagnostic("E021", node.span, key, related=self.loop_names[key])
            self.free_names.setdefault(key, node.span)
            if key in self.arrays:
                return self._selection(node)
        if node.op in CALCULUS:
            if (not self.calculator and node.op not in ("integral", "rootof")) or self.local is not None:
                raise Diagnostic("E013", node.span, node.op)
            if key in self.loops or key in self.declared:
                raise Diagnostic("E020", node.span, key, related=self.declared.get(key))
            self.local = key
            self.integrating = node.op in ("integral", "rootof")
            body = self.visit(node.args[0])
            self.local = None
            self.integrating = False
            self.loop_names.setdefault(key, node.span)
            return replace(node, args=(body, *(self.visit(v) for v in node.args[1:])))
        if node.op in PREDICATES and not predicate:
            raise Diagnostic("E013", node.span, node.op)
        if not node.args:
            return node
        return replace(node, args=tuple(self.visit(arg) for arg in node.args))

    def relations(self, relation):
        """Only a trailing each wraps both roots. Nested totals stay reductions."""
        left = relation.left
        if left.op == "_each":
            self.relation_index = left.value
            try:
                lhs = self.visit(left)
                rhs = self.visit(relation.right)
            finally:
                self.relation_index = None
            log.debug("constraint loop expanded line=%d count=%d", left.span.line, len(lhs.args))
            for a, b in zip(lhs.args, rhs.args, strict=True):
                yield replace(relation, left=a, right=b)
            return
        if left.op == "_predicate":
            left = self.visit(left.args[0], predicate=True)
        else:
            left = self.visit(left)
        yield replace(relation, left=left, right=self.visit(relation.right))


def expand(block):
    for name, span in block.names.quoted.items():
        if name not in block.columns:
            raise Diagnostic("E021", span, name)
    expansion = _Expansion(block)
    expand_one = expansion.visit
    block.definitions = {name: expand_one(expr) for name, expr in block.definitions.items()}
    block.readouts = {name: expand_one(expr) for name, expr in block.readouts.items()}
    if block.objective is not None:
        block.objective = expand_one(block.objective)
    block.fits = [replace(fit, expr=expand_one(fit.expr)) for fit in block.fits]
    for relations in (block.constraints, block.equations, block.parameter_constraints):
        relations[:] = [item for relation in relations for item in expansion.relations(relation)]


@dataclass(frozen=True, slots=True)
class _Type:
    shape: tuple[int, ...] = ()
    row: bool = False
    complex: bool = False


_SCALAR = _Type()
_ROW = _Type(row=True)
_COMPLEX = _Type(complex=True)


def _infer(node, env, depth=1):
    if depth > MAX_DEPTH:
        raise Diagnostic("E013", node.span)
    if node.op == "name":
        return env.get(node.value, _SCALAR)
    if node.op == "imag":
        return _COMPLEX
    if not node.args:
        return _SCALAR
    args = tuple(_infer(arg, env, depth+1) for arg in node.args)
    shapes = [v.shape for v in args]
    row = any(v.row for v in args)
    complex_ = any(v.complex for v in args)
    op = node.op

    def require(valid):
        if not valid:
            raise Diagnostic("E028", node.span, op)

    # A table column is a scalar at each observation, never an array axis.
    if op == "pick":
        require(len(shapes[0]) == 1 and len(shapes[1]) <= 1 and not args[1].complex)
        return _Type(shapes[1], row, args[0].complex)
    if op in ("sample_at", "rateof"):
        raise Diagnostic("E050", node.span, "trajectory_required")
    if op == "iflt":
        require(not any(shapes) and not args[0].complex and not args[1].complex)
    require(not row or (not any(shapes) and op != "array"))
    if op == "array":
        require(all(s == shapes[0] for s in shapes) and len(shapes[0]) < 2)
        out = (len(shapes), *shapes[0])
    elif op == "@":
        a, b = shapes
        require(a and b and a[-1] == b[0])
        out = (*a[:-1], *b[1:])
    elif op == "dot":
        require(len(shapes[0]) == 1 and shapes[0] == shapes[1])
        out = ()
    elif op == "transpose":
        require(len(shapes[0]) == 2)
        out = shapes[0][::-1]
    elif op in REDUCTIONS:
        require(shapes[0])
        out = ()
        if op == "norm":
            complex_ = False
    elif op in ARRAY_REDUCTIONS:
        require(shapes[0] and not complex_)
        out = ()
    elif op in PAIRED_REDUCTIONS:
        require(shapes[0] and shapes[0] == shapes[1] and not complex_)
        out = ()
    elif op in LOGIC_REDUCTIONS:
        # A fitted column has one scalar per observation. Its rows are never
        # mistaken for a mathematical vector to be reduced across the table.
        require(not complex_)
        out = ()
    elif op in PREDICATES:
        require(not complex_ and len(shapes[0]) == 1 and all(s == shapes[0] for s in shapes))
        out = ()
    elif op in CALCULUS:
        require(not any(shapes) and not complex_ and (not row or op in ("integral", "rootof")))
        out = ()
    else:
        dims = {shape for shape in shapes if shape}
        require(len(dims) <= 1)
        out = next(iter(dims), ())
        if op in ("abs", "repart", "impart"):
            complex_ = False
        elif op in LOGICAL_OPS:
            require(not complex_)
        elif op == "if":
            require(not args[0].complex)
        elif op == "lambertw":
            complex_ = True
        elif op == "pair":
            require(not complex_)
            complex_ = True
        elif op in ("min", "max", "floor", "ceil", "sign", "trunc", "mod", "atan2", "gammaincc"):
            require(not complex_)
    if prod(out) > MAX_ELEMENTS:
        raise Diagnostic("E013", node.span)
    return _Type(out, row, complex_)


def validate_shapes(block, definitions):
    env = {name: _ROW for name in block.columns}
    env.update((p.name, _ROW) for p in block.parameters if p.binding != "global")
    for key, expression in definitions:
        env[key] = _infer(expression, env)

    def scalar(expr):
        kind = _infer(expr, env)
        if kind.shape or kind.complex:
            raise Diagnostic("E028", expr.span)

    for fit in block.fits:
        scalar(fit.expr)
    for rel in block.constraints + block.equations:
        scalar(rel.left)
        scalar(rel.right)
    for rel in block.parameter_constraints:
        left, right = _infer(rel.left, env), _infer(rel.right, env)
        if (left.complex or right.complex or left.row or right.row
                or (left.shape and right.shape and left.shape != right.shape)):
            raise Diagnostic("E028", rel.left.span)
    if block.objective is not None:
        if block.task == "calculate":
            result = _infer(block.objective, env)
            if prod(result.shape)*prod(map(len, block.sweeps.values())) > 2_000_000:
                raise Diagnostic("E053", block.objective.span, "sweep_storage")
        else:
            scalar(block.objective)


def bind_readouts(model, times=(), outputs=(), mask=()):
    """Bind reported coordinates and previously sampled values, without requesting a new point."""
    from ._expression import identifiers
    locations = {}
    offsets = {time: i for i, time in enumerate(times)}

    def recorded(node):
        if node.op == "sample_at":
            state, time = node.args
            sign = 1.
            if time.op in ("+", "-") and len(time.args) == 1:
                sign = 1. if time.op == "+" else -1.
                time = time.args[0]
            if (state.op != "name" or state.value not in outputs or time.op != "number"
                    or sign*time.value not in offsets):
                raise Diagnostic("E026", node.span, "readout_sample")
            i, j = offsets[sign*time.value], outputs.index(state.value)
            if mask and not mask[i*len(outputs)+j]:
                raise Diagnostic("E031", node.span)
            key = f"@output{i}_{j}"
            locations[key] = (i, j)
            return Expr("name", key, span=node.span)
        return replace(node, args=tuple(map(recorded, node.args))) if node.args else node

    fields = tuple((name, recorded(expr)) for name, expr in model.readouts)
    used = {item.value for _, expr in fields for item in identifiers(expr)}
    for name, expr in reversed(model.definitions):
        if name in used:
            used.update(item.value for item in identifiers(expr))
    permitted = {p.name for p in model.parameters if p.binding == "global"} | set(locations)
    env = {}
    groups = {}
    group_key = None
    for p, positions in zip(model.parameters, model.layout[1], strict=True):
        if p.name in used and p.binding == "group":
            if group_key is not None and p.group != group_key:
                raise Diagnostic("E028", p.span, "readout_groups")
            group_key = p.group
            groups[p.name] = tuple(dict.fromkeys(positions))
            env[p.name] = _Type(shape=(len(groups[p.name]),))
            permitted.add(p.name)

    def field(expr):
        pending = [expr]
        while pending:
            item = pending.pop()
            if item.op in ("integral", "derivative", "rateof", "sample_at", "_each", "_index"):
                raise Diagnostic("E050", item.span, "readout")
            if item.op == "name" and item.value not in permitted:
                raise Diagnostic("E021", item.span, item.value)
            pending.extend(item.args)
        return _infer(expr, env)

    for name, expr in model.definitions:
        if name in used:
            env[name] = field(expr)
            permitted.add(name)
    count = 0
    for _, expr in fields:
        kind = field(expr)
        if kind.complex or kind.row or len(kind.shape) > 1:
            raise Diagnostic("E028", expr.span, "readout")
        count += prod(kind.shape)
        if count > MAX_ELEMENTS:
            raise Diagnostic("E053", expr.span, "readout")
    return fields, count, groups, locations


def expand_calculator(expression):
    result = _Expansion().visit(expression)
    _infer(result, {})
    return result
