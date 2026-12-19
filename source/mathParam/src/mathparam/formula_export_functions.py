"""Target-specific spellings for numeric predicates and array reductions.

Only the DSL reader supplies operations. Operands are already rendered by
the target's identifier and expression checks. No snippet is evaluated.
"""
from dataclasses import replace

from .language._expression import MAX_TOTAL_NODES
from .language._lex import (ARRAY_REDUCTIONS, COMPARISON_OPS, LOGICAL_OPS,
                            LOGIC_REDUCTIONS, PAIRED_REDUCTIONS, REDUCTIONS)
from .model import Diagnostic, Expr

_COMPARE = {op: sign for sign, op in COMPARISON_OPS.items()}
_SCALAR = ARRAY_REDUCTIONS | PAIRED_REDUCTIONS | REDUCTIONS | LOGIC_REDUCTIONS | {
    "pi", "number", "dot", "same_bag", "distinct", "integral", "derivative",
}


def _reject(node):
    raise Diagnostic("E035", node.span, "formula_target")


def _shape(node):
    """Identify definite shape errors without inventing declarations for names."""
    if node.op in _SCALAR:
        return ()
    if node.op == "array":
        return (len(node.args),) + (_shape(node.args[0]) or ())
    if node.op == "_each":
        if any(bound.op != "number" for bound in node.args[1:]):
            return None
        return (int(node.args[2].value - node.args[1].value) + 1,)
    if node.op == "_index":
        return tuple(int(a.args[1].value - a.args[0].value) + 1
                     for a in node.args if a.op == "_slice")
    if node.op in {"name", "@", "pick", "transpose", "prime"}:
        return None
    shapes = {_shape(a) for a in node.args}
    shapes.discard(())
    if not shapes:
        return ()
    if len(shapes) == 1:
        return shapes.pop()
    return None


def literal_condition(node):
    """Move a scalar conditional into each explicit array cell.

    Creating both arrays before selection would evaluate invalid expressions
    in unselected cells. Preserve reductions as whole scalar expressions and
    reject ambiguous axes instead of guessing the shape of external data.
    """
    pending = [node]
    shapes = set()
    ambiguous = False
    repeated = 0
    while pending:
        item = pending.pop()
        if item.op == "array":
            dimensions = _shape(item)
            shapes.add(dimensions)
            matrix = [row for row in item.args if row.op == "array"]
            if len(dimensions) > 1 and (len(matrix) != len(item.args)
                                        or len({len(row.args) for row in matrix}) != 1):
                _reject(item)
            continue
        repeated += 1
        if item.op in _SCALAR:
            # Account for any subexpressions duplicated in every cell.
            whole = list(item.args)
            while whole:
                repeated += 1
                child = whole.pop()
                whole.extend(child.args)
        elif item.op in {"name", "_index", "pick", "transpose", "@", "prime"}:
            ambiguous |= _shape(item) != ()
        else:
            pending.extend(item.args)
    if not shapes:
        return None
    if ambiguous or len(shapes) != 1:
        _reject(node)
    shape = shapes.pop()
    if len(shape) > 2:
        _reject(node)
    cells = shape[0] * (shape[1] if len(shape) == 2 else 1)
    if cells * repeated > MAX_TOTAL_NODES:
        raise Diagnostic("E053", node.span, "formula_output")

    def project(item, index):
        if item.op == "array":
            for i in index:
                item = item.args[i]
            return item
        if item.op in _SCALAR or item.op == "_index":
            return item
        return replace(item, args=tuple(project(child, index) for child in item.args))

    def build(index):
        if len(index) == len(shape):
            return project(node, index)
        return Expr("array", span=node.span,
                    args=tuple(build((*index, i)) for i in range(shape[len(index)])))

    return build(())


def _conditional(renderer, node, args):
    """Use lazy branches, including the scalar kernel of elementwise calls."""
    condition, yes, no = args
    target = renderer.target
    names = set()
    complex_output = False
    if _shape(node) != ():
        # A free identifier may denote a column. Bind only scalar operands
        # of elementwise expressions. Indexing or reducing the same data
        # inside this kernel would silently change which values it sees.
        todo = list(node.args)
        while todo:
            part = todo.pop()
            if part.op == "name":
                names.add(renderer.name(part))
            elif part.op in {"array", "_index", "pick", "transpose", "@", "prime"} or (
                    part.op in _SCALAR and part.args):
                _reject(node)
            else:
                complex_output |= part.op in ("pair", "lambertw")
                todo.extend(part.args)
    inputs = ", ".join(sorted(names))
    if target == "python":
        expression = f"({yes} if {condition} else {no})"
        if not names:
            return expression
        np = renderer.module("numpy")
        dtype = "complex128" if complex_output else "float64"
        return f"{np}.vectorize(lambda {inputs}: {expression}, otypes=[{np}.{dtype}])({inputs})"
    if target == "mathematica":
        expression = f"If[({condition}) != 0, {yes}, {no}]"
        if not names:
            return expression
        return f"Function[{{{inputs}}}, {expression}, Listable][{inputs}]"
    if target == "matlab":
        expression = (f"feval(@(branches,flag) feval(branches{{1 + (flag ~= 0)}}), "
                      f"{{@() ({no}), @() ({yes})}}, {condition})")
        if not names:
            return expression
        return f"arrayfun(@({inputs}) {expression}, {inputs})"
    if target == "maple":
        expression = f"`if`(({condition}) <> 0, {yes}, {no})"
        if not names:
            return expression
        return f"(({inputs}) -> {expression})~({inputs})"
    _reject(node)


def _logical(renderer, op, args):
    """Keep predicate results numeric even when added or subtracted."""
    target = renderer.target
    symbol = _COMPARE.get(op)
    if target == "python":
        np = renderer.module("numpy")
        if symbol:
            value = f"{args[0]} {'==' if symbol == '=' else symbol} {args[1]}"
        elif op == "not":
            value = f"{np}.logical_not({args[0]})"
        else:
            # A balanced fold supports scalar/array mixtures without a
            # deeply nested call for a long argument list.
            items = args
            while len(items) > 1:
                items = [f"{np}.logical_{op}({items[i]}, {items[i+1]})"
                         if i+1 < len(items) else items[i] for i in range(0, len(items), 2)]
            value = items[0]
        return f"{np}.asarray({value}, dtype={np}.float64)"
    if target == "matlab":
        if symbol:
            value = f"{args[0]} {'==' if symbol == '=' else symbol} {args[1]}"
        elif op == "not":
            value = f"~({args[0]})"
        else:
            value = (" & " if op == "and" else " | ").join(f"({arg})" for arg in args)
        return f"double({value})"
    if target == "mathematica":
        if symbol:
            condition = f"#1 {'==' if symbol == '=' else symbol} #2"
        elif op == "not":
            condition = "#1 == 0"
        else:
            condition = (" && " if op == "and" else " || ").join(
                f"#{i+1} != 0" for i in range(len(args)))
        return f"Function[Null, Boole[{condition}], Listable][{', '.join(args)}]"
    # Maple arithmetic comparisons on a whole Vector are not elementwise.
    params = [f"v{i}" for i in range(len(args))]
    if symbol:
        condition = f"v0 {symbol} v1"
    elif op == "not":
        condition = "v0 = 0"
    else:
        condition = f" {op} ".join(f"({p} <> 0)" for p in params)
    return f"(({', '.join(params)}) -> piecewise({condition}, 1, 0))~({', '.join(args)})"


def _numpy(np, op, args):
    a = args[0]
    if op in LOGIC_REDUCTIONS:
        return f"{np}.float64({np}.{op}({a}))"
    if op in PAIRED_REDUCTIONS:
        # stack checks the complete shapes before arithmetic or masking.
        pair = f"{np}.stack(({a}, {args[1]}))"
        if op == "sumproduct":
            return f"{np}.sum({np}.prod({pair}, axis=0, dtype={np}.float64))"
        if op == "averageif":
            # average rejects an empty selection instead of inventing zero.
            return f"(lambda z: {np}.average(z[1], weights=(z[0] != 0)))({pair})"
        return f"(lambda z: {np}.sum(z[1][z[0] != 0]))({pair})"
    fn = {"count": "size", "countif": "count_nonzero", "min_all": "min", "max_all": "max"}[op]
    return f"{np}.{fn}({a})"


def _matlab(op, args):
    a = args[0]
    if op in LOGIC_REDUCTIONS:
        return f"double({op}({a}, 'all'))"
    if op in ("min_all", "max_all"):
        return f"{op[:-4]}({a}, [], 'all')"
    if op in ("count", "countif"):
        return f"{'numel' if op == 'count' else 'nnz'}({a})"
    if op == "sumproduct":
        return f"sum(({a}) .* ({args[1]}), 'all')"
    if op == "sumif":
        return f"sum((({a}) ~= 0) .* ({args[1]}), 'all')"
    return f"feval(@(m,v) sum((m ~= 0) .* v, 'all') / nnz(m), {a}, {args[1]})"


def _wolfram(op, args):
    a = args[0]
    flat = f"Flatten[{{{a}}}]"
    if op in LOGIC_REDUCTIONS:
        return f"Boole[{op.capitalize()}True[{flat}, # != 0 &]]"
    if op == "sumproduct":
        return f"Total[Flatten[({a}) * ({args[1]})]]"
    if op in ("sumif", "averageif"):
        fn = "Total" if op == "sumif" else "Mean"
        return f"{fn}[Pick[Flatten[{args[1]}], Unitize[{flat}], 1]]"
    if op == "countif":
        return f"Total[Unitize[{flat}]]"
    fn = {"min_all": "Min", "max_all": "Max", "count": "Length"}[op]
    return f"{fn}[{flat}]"


def _maple(op, args):
    def flatten(value):
        return f"ListTools:-Flatten(convert({value}, list))"

    values = flatten(args[0])
    if op in LOGIC_REDUCTIONS:
        fn = "andmap" if op == "all" else "ormap"
        return f"piecewise({fn}(v -> evalb(v <> 0), {values}), 1, 0)"
    if op == "count":
        return f"numelems({values})"
    if op == "countif":
        return f"numelems(select(v -> evalb(v <> 0), {values}))"
    if op in ("min_all", "max_all"):
        return f"{op[:-4]}(op({values}))"
    if op == "mean":
        return f"Statistics:-Mean({values})"
    if op == "sumproduct":
        values = f"zip((u,v) -> u*v, {values}, {flatten(args[1])})"
    if op in ("sumif", "averageif"):
        values = (f"map(p -> p[2], select(p -> evalb(p[1] <> 0), "
                  f"zip((u,v) -> [u,v], {values}, {flatten(args[1])})))")
        if op == "averageif":
            return f"Statistics:-Mean({values})"
    return f"add(v, v in {values})"


def modeling_call(renderer, node, args):
    op = node.op
    if op == "if":
        return _conditional(renderer, node, args)
    if op in LOGICAL_OPS:
        return _logical(renderer, op, args)
    if op in ARRAY_REDUCTIONS | PAIRED_REDUCTIONS:
        shapes = {_shape(part) for part in node.args}
        shapes.discard(None)
        if () in shapes or len(shapes) > 1:
            _reject(node)
    if renderer.target == "python":
        return _numpy(renderer.module("numpy"), op, args)
    if renderer.target == "matlab":
        return _matlab(op, args)
    if renderer.target == "mathematica":
        return _wolfram(op, args)
    return _maple(op, args)
