"""Opt-in affine and large finite discrete strategies. No legacy text or code.

The MILP backend is SciPy 1.18.1 ``milp``/HiGHS [Huangfu & Hall 2018,
doi:10.1007/s12532-017-0130-5]; enumeration and random-key search call SciPy
``brute`` and ``differential_evolution``. Affine compilation, permutation
linearization, cycle connectivity, layered-path formulations and verification
are project-local logic. See ``resources/ALGORITHM-SOURCES.md``.
"""
from dataclasses import dataclass, replace
from itertools import combinations, islice, permutations
import math
from time import perf_counter

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, NonlinearConstraint, brute, differential_evolution, milp
from scipy.sparse import csc_array

from ..logging_api import get_logger
from ..model import Diagnostic, Evaluation, Expr, InvalidTrial, Model, RunStopped
from .mixed_extrema import _Batch
from .planning import MAX_GRID, Method, _dimension, bounds

MILP = "scipy.milp"
LATTICE = "scipy.lattice"
_MIP_SECONDS = 10.
_MIP_NODES = 100_000
_ORDER_LIMIT = 64
log = get_logger(__name__)


def _sum(terms):
    out = {}
    for coefficients, multiplier in terms:
        for index, coefficient in coefficients.items():
            value = out.get(index, 0.) + coefficient*multiplier
            if not math.isfinite(value):
                raise Diagnostic("E056", detail="linear_expression")
            if value:
                out[index] = value
            else:
                out.pop(index, None)
    return out


def _elements(expr):
    if expr.op != "array":
        raise Diagnostic("E050", expr.span, "linear_expression")
    for item in expr.args:
        if item.op == "array":
            yield from _elements(item)
        else:
            yield item


def _linear(expr, symbols):
    """Return a sparse affine row. Key -1 holds its constant term."""
    op = expr.op
    if op == "number":
        return {-1: float(expr.value)}
    if op == "name" and expr.value in symbols:
        return symbols[expr.value]
    if op in ("total", "mean"):
        parts = list(_elements(expr.args[0]))
        scale = 1./len(parts) if op == "mean" else 1.
        return _sum((_linear(arg, symbols), scale) for arg in parts)
    if op in ("dot", "sumproduct"):
        # Shape checking has already enforced matching axes. Traverse both
        # operands in declaration order and apply the ordinary affine product
        # rule to each pair, rejecting products of two decision variables.
        pairs = zip(*map(_elements, expr.args), strict=True)
        return _sum((_linear(replace(expr, op="*", args=pair), symbols), 1.) for pair in pairs)
    if op not in ("+", "-", "*", "/", "^", "sqrt", "abs"):
        raise Diagnostic("E050", expr.span, "linear_expression")
    parts = [_linear(arg, symbols) for arg in expr.args]
    if op in ("+", "-"):
        return _sum((part, -1 if op == "-" and i == len(parts)-1 else 1) for i, part in enumerate(parts))
    constants = [part.keys() <= {-1} for part in parts]
    if op == "*" and any(constants):
        i = constants.index(True)
        return _sum([(parts[1-i], parts[i].get(-1, 0.))])
    if op == "/" and constants[1] and parts[1].get(-1):
        return _sum([(parts[0], 1./parts[1][-1])])
    if op in ("^", "sqrt", "abs") and all(constants):
        try:
            fn = {"^": math.pow, "sqrt": math.sqrt, "abs": abs}[op]
            return {-1: fn(*(part.get(-1, 0.) for part in parts))}
        except (ValueError, ArithmeticError) as exc:
            raise Diagnostic("E051", expr.span) from exc
    raise Diagnostic("E050", expr.span, "linear_expression")


def _rows(model):
    symbols = {p.name: {i: 1.} for i, p in enumerate(model.parameters)}
    size = 0
    for name, expr in model.definitions:
        symbols[name] = _linear(expr, symbols)
        size += len(symbols[name])
        if size > 500_000:
            raise Diagnostic("E053", detail="linear_matrix")
    cost = _linear(model.objective, symbols) if model.objective else {}
    equations = []
    for relation in model.equations + model.constraints:
        if relation.op not in ("<=", ">=", "="):
            raise Diagnostic("E050", detail="open_constraint_unsupported")
        row = _sum([(_linear(relation.left, symbols), 1), (_linear(relation.right, symbols), -1)])
        size += len(row)
        if size > 500_000:
            raise Diagnostic("E053", detail="linear_matrix")
        if any(abs(value) <= 1e-9 or abs(value) >= 1e15 for i, value in row.items() if i != -1):
            raise Diagnostic("E050", detail="linear_expression")
        equations.append((relation.op, -row.pop(-1, 0.), row))
    return cost, equations


def _complete_order(model):
    """A single all-different relation over a shared consecutive alphabet."""
    n = len(model.parameters)
    if not 2 <= n <= _ORDER_LIMIT:
        return None
    names = {p.name for p in model.parameters}
    for relation in model.constraints:
        if (relation.op != "=" or relation.right.op != "number" or relation.right.value != 1
                or relation.left.op != "distinct" or len(relation.left.args) != 1):
            continue
        terms = relation.left.args[0]
        if (terms.op == "array" and len(terms.args) == n
                and {arg.value for arg in terms.args if arg.op == "name"} == names):
            break
    else:
        return None
    alphabet = None
    for parameter in model.parameters:
        if parameter.kind == "choice" and len(parameter.choices) == n:
            choices = tuple(sorted(parameter.choices))
            if (not all(math.isfinite(v) and abs(v) < 2**53 and float(v).is_integer() for v in choices)
                    or any(b-a != 1 for a, b in zip(choices, choices[1:]))):
                return None
        elif parameter.kind in ("whole", "integer") and parameter.lower is not None and parameter.upper is not None:
            if max(abs(parameter.lower), abs(parameter.upper)) >= 2**53:
                return None
            lo, hi = math.ceil(parameter.lower), math.floor(parameter.upper)
            if hi-lo+1 != n:
                return None
            choices = tuple(range(lo, hi+1))
        else:
            return None
        if alphabet is not None and choices != alphabet:
            return None
        alphabet = choices
    ordinary = tuple(c for c in model.constraints if c is not relation)
    return alphabet, replace(model, constraints=ordinary)


@dataclass(frozen=True)
class _Cycle:
    order: tuple[int, ...]
    levels: tuple[float, ...]
    coefficient: Expr


class _NotTable(Exception):
    """The expression cannot be represented by a fixed graph cost table."""


class _Tables:
    """Bound expansion through aliases, including repeated or nested references."""

    def __init__(self, model):
        self.aliases = dict(model.definitions)
        self.columns = {p.name: i for i, p in enumerate(model.parameters)}
        self.remaining = 16_384

    def resolve(self, node):
        while True:
            self.remaining -= 1
            if self.remaining < 0:
                raise _NotTable
            if node.op != "name" or node.value not in self.aliases:
                return node
            node = self.aliases[node.value]

    def constants(self, node):
        if node.op != "array" or not node.args or len(node.args) > 4096:
            raise _NotTable
        result = []
        for arg in node.args:
            value = self.resolve(arg)
            sign = 1
            if value.op in ("+", "-") and len(value.args) == 1:
                sign = -1 if value.op == "-" else 1
                value = self.resolve(value.args[0])
            if value.op != "number":
                raise _NotTable
            result.append(sign*value.value)
        return tuple(result)


def _cycle(model, levels):
    """Lift a sum of uniform adjacent costs to its symbolic two-index coefficient.

    Both endpoint vectors must list every position once. Their correspondence
    must be a single cycle. A position-dependent weight, a third ordering, a
    reduction inside an edge, or additional constraints prevent this encoding.
    """
    if (model.task not in ("minimize", "maximize") or model.equations or model.constraints
            or model.objective is None or model.objective.op != "total" or len(levels) < 3):
        return None
    tables = _Tables(model)
    columns = tables.columns
    orders = []

    def endpoint(node, indices=None):
        if (node.op != "array" or len(node.args) != len(columns)
                or any(a.op != "name" or a.value not in columns for a in node.args)):
            raise _NotTable
        order = tuple(columns[a.value] for a in node.args)
        if len(set(order)) != len(columns):
            raise _NotTable
        if indices is not None:
            positions = tables.constants(tables.resolve(indices))
            if sorted(positions) != list(range(1, len(columns)+1)):
                raise _NotTable
            order = tuple(order[int(i)-1] for i in positions)
        if order not in orders:
            if len(orders) == 2:
                raise _NotTable
            orders.append(order)
        return Expr("name", "@from" if order == orders[0] else "@to", span=node.span)

    def lift(node, depth=0):
        if depth > 64:
            raise _NotTable
        node = tables.resolve(node)
        if node.op == "number":
            return node
        if node.op == "array":
            return endpoint(node)
        if node.op == "pick":
            vector, indices = node.args
            vector = tables.resolve(vector)
            if vector.op == "array" and any(a.op == "name" and a.value in columns for a in vector.args):
                return endpoint(vector, indices)
            data = replace(vector, args=tuple(Expr("number", v) for v in tables.constants(vector)))
            return replace(node, args=(data, lift(indices, depth+1)))
        if node.op not in ("+", "-", "*", "/", "^", "sqrt", "abs"):
            raise _NotTable
        return replace(node, args=tuple(lift(arg, depth+1) for arg in node.args))

    try:
        coefficient = lift(model.objective.args[0])
    except _NotTable:
        return None
    if len(orders) != 2:
        return None
    successor = dict(zip(*orders, strict=True))
    order = [0]
    while successor[order[-1]] != 0:
        order.append(successor[order[-1]])
    if len(order) != len(levels):
        return None
    return _Cycle(tuple(order), levels, coefficient)


@dataclass(frozen=True)
class _Lookup:
    data: tuple[float, ...]
    sign: int
    offset: int
    terms: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class _Walk:
    steps: int
    levels: range
    lookups: tuple[_Lookup, ...]


def _walk(model):
    """Recognize sums of fixed lookup costs on individual or adjacent states."""
    n = len(model.parameters)
    if (model.task not in ("minimize", "maximize") or model.equations or model.constraints
            or not 2 <= n <= _ORDER_LIMIT or model.objective is None):
        return None
    first = model.parameters[0]
    if (first.lower is None or first.upper is None or
            any(p.kind not in ("whole", "integer") or (p.lower, p.upper) != (first.lower, first.upper)
                for p in model.parameters)):
        return None
    lo, hi = math.ceil(first.lower), math.floor(first.upper)
    width = hi-lo+1
    if not 2 <= width <= _ORDER_LIMIT or max(abs(lo), abs(hi)) >= 2**53:
        return None
    tables = _Tables(model)
    symbols = {key: {i: 1.} for key, i in tables.columns.items()}
    lookups, edges = [], set()
    terms_left = 500_000

    def scalar_indices(node, depth):
        """Broadcast scalar coefficients over a bounded vector of state names."""
        if depth > 64:
            raise _NotTable
        node = tables.resolve(node)
        if node.op == "array":
            if len(node.args) > n or any(a.op != "name" or a.value not in symbols for a in node.args):
                raise _NotTable
            return node.args
        if node.op == "name" and node.value in symbols:
            return (node,)
        if node.op == "number" and float(node.value).is_integer():
            return (node,)
        if node.op not in ("+", "-", "*"):
            raise _NotTable
        args = tuple(scalar_indices(arg, depth+1) for arg in node.args)
        size = max(map(len, args))
        if any(len(arg) not in (1, size) for arg in args):
            raise _NotTable
        tables.remaining -= size
        if tables.remaining < 0:
            raise _NotTable
        return tuple(replace(node, args=tuple(arg[0 if len(arg) == 1 else i] for arg in args))
                     for i in range(size))

    def visit(node, sign=1, depth=0):
        nonlocal terms_left
        if depth > 64:
            raise _NotTable
        node = tables.resolve(node)
        if node.op in ("+", "-"):
            for i, arg in enumerate(node.args):
                visit(arg, -sign if node.op == "-" and i == len(node.args)-1 else sign, depth+1)
            return
        summed = node.op == "total"
        if summed:
            node = tables.resolve(node.args[0])
        if node.op != "pick":
            raise _NotTable
        data, index = node.args
        values = tables.constants(tables.resolve(data))
        entries = scalar_indices(index, depth+1)
        if len(entries) != 1 and not summed:
            raise _NotTable
        for expr in entries:
            row = _linear(expr, symbols)
            if any(abs(c) >= 2**53 or not float(c).is_integer() for c in row.values()):
                raise _NotTable
            offset = int(row.pop(-1, 0.))-1
            terms = tuple((i, int(c)) for i, c in sorted(row.items()))
            if not 1 <= len(terms) <= 2:
                raise _NotTable
            minimum = offset+sum(min(c*lo, c*hi) for _, c in terms)
            maximum = offset+sum(max(c*lo, c*hi) for _, c in terms)
            if minimum < 0 or maximum >= len(values):
                raise _NotTable
            if len(terms) == 2:
                if terms[1][0] != terms[0][0]+1:
                    raise _NotTable
                edges.add(terms[0][0])
            terms_left -= width**len(terms)
            if terms_left < 0:
                raise _NotTable
            lookups.append(_Lookup(values, sign, offset, terms))

    try:
        visit(model.objective)
    except _NotTable:
        return None
    if len(edges) != n-1 or width*n+width*width*(n-1) > 65_536:
        return None
    return _Walk(n, range(lo, hi+1), tuple(lookups))


def _walk_mip(walk, direction):
    levels = walk.levels
    n, width = walk.steps, len(levels)
    states = width*n
    transitions = width*width*(n-1)
    size = states+transitions
    c, rows = [0.]*size, []
    for lookup in walk.lookups:
        i, scale = lookup.terms[0]
        for u, a in enumerate(levels):
            index = lookup.offset+scale*a
            if len(lookup.terms) == 1:
                c[i*width+u] += direction*lookup.sign*lookup.data[index]
            else:
                start = states+(i*width+u)*width
                for v, b in enumerate(levels):
                    c[start+v] += direction*lookup.sign*lookup.data[index+lookup.terms[1][1]*b]
    if not all(map(math.isfinite, c)):
        raise Diagnostic("E056", detail="linear_expression")
    for i in range(n):
        rows.append(("=", 1., {i*width+j: 1. for j in range(width)}))
        if i+1 == n:
            break
        start = states+i*width*width
        for j in range(width):
            # One active state on both adjacent layers forces the continuous
            # transition matrix to have exactly one nonzero entry, equal to one.
            outgoing = {start+j*width+k: 1. for k in range(width)}
            incoming = {start+k*width+j: 1. for k in range(width)}
            outgoing[i*width+j], incoming[(i+1)*width+j] = -1., -1.
            rows.extend((("=", 0., outgoing), ("=", 0., incoming)))
    return c, [0.]*size, [1.]*size, [1]*states+[0]*transitions, rows


def _walk_point(walk, values):
    path = []
    width = len(walk.levels)
    for i in range(walk.steps):
        row = values[i*width:(i+1)*width]
        if row.count(1.) != 1 or row.count(0.) != width-1:
            raise Diagnostic("E056", detail="milp_domain")
        path.append(float(walk.levels[row.index(1.)]))
    return tuple(path)


def _compile_mip(model):
    """Verify structure without evaluating any candidate or cost table."""
    # The optimizer must see parameter-domain rows before choosing its
    # solution, including those expanded from one indexed declaration.
    if model.parameter_constraints:
        model = replace(model, constraints=model.constraints + model.parameter_constraints,
                        parameter_constraints=())
    order = _complete_order(model)
    if order is not None:
        levels, ordinary = order
        cycle = _cycle(ordinary, levels)
        if cycle is not None:
            return levels, cycle
        return levels, _rows(ordinary)
    for p in model.parameters:
        if p.kind not in ("real", "whole", "integer", "binary"):
            raise Diagnostic("E050", p.span, "milp_domain")
    walk = _walk(model)
    return None, walk if walk is not None else _rows(model)


def _arc_costs(cycle):
    """Expand a constant coefficient for each off-diagonal column of the MILP."""
    from ..evaluation import _Formula

    indices = np.asarray(cycle.levels, dtype=np.float64)
    n = len(indices)
    i, j = np.nonzero(~np.eye(n, dtype=bool))
    formula = _Formula(cycle.coefficient, (), {"@from", "@to"})
    with np.errstate(divide="raise", invalid="raise", over="raise", under="ignore"):
        values = formula({"@from": indices[i], "@to": indices[j]})
    if np.shape(values) != i.shape or not np.isfinite(values).all():
        raise Diagnostic("E056", cycle.coefficient.span, "linear_expression")
    costs = np.zeros((n, n), dtype=np.float64)
    costs[i, j] = values
    return costs


def _cycle_mip(cycle, direction):
    """One commodity certifies connectivity. No heuristic edge reduction."""
    costs = _arc_costs(cycle)
    n = len(cycle.levels)
    symmetric = np.array_equal(costs, costs.T)
    edges = tuple((combinations if symmetric else permutations)(range(n), 2))
    size = len(edges)
    lower, upper = [0.]*size, [1.]*size
    outflow, outgoing, incoming = ([{} for _ in range(n)] for _ in range(3))
    rows = []
    for i, (a, b) in enumerate(edges):
        outgoing[a][i] = 1.
        (outgoing if symmetric else incoming)[b][i] = 1.
        f = size+i
        outflow[a][f], outflow[b][f] = 1., -1.
        if symmetric:
            # In either orientation edge k can carry n-1-2*k units.
            # This realizes every cycle with two units consumed per vertex.
            cap = n-1 if a == 0 else n-3
            lower.append(-cap)
            upper.append(cap)
            if a == 0:
                rows.append(("=", 0., {f: 1., i: -cap}))
            elif cap:
                rows.extend((("<=", 0., {f: 1., i: -cap}), ("<=", 0., {f: -1., i: -cap})))
        else:
            lower.append(0.)
            upper.append(n-1)
            rows.append(("<=", 0., {f: 1., i: 1-n}))
    units = 2 if symmetric else 1
    for i in range(n):
        rows.append(("=", units, outgoing[i]))
        if not symmetric:
            rows.append(("=", 1., incoming[i]))
        rows.append(("=", units*(n-1) if i == 0 else -units, outflow[i]))

    # Valid subtour inequalities on small sets of adjacent low-cost vertices
    # tighten the LP. Every tour remains representable, regardless of geometry.
    index = {edge: i for i, edge in enumerate(edges)}
    groups = set()
    for a in range(n):
        neighbors = sorted((b for b in range(n) if b != a), key=lambda b: direction*costs[a, b])
        for width in range(2 if symmetric else 1, min(n-1, 6)):
            groups.add(tuple(sorted([a, *neighbors[:width]])))
    for group in sorted(groups):
        internal = (combinations if symmetric else permutations)(group, 2)
        rows.append(("<=", len(group)-1, {index[e]: 1. for e in internal}))
    c = [direction*float(costs[e]) for e in edges] + [0.]*size
    return c, lower, upper, [1]*size + [0]*size, rows, edges, symmetric


def _cycle_point(cycle, edges, symmetric, values):
    neighbors = [[] for _ in cycle.order]
    for (a, b), selected in zip(edges, values):
        if selected == 1:
            neighbors[a].append(b)
            if symmetric:
                neighbors[b].append(a)
        elif selected != 0:
            raise Diagnostic("E056", detail="milp_domain")
    if any(len(v) != (2 if symmetric else 1) for v in neighbors):
        raise Diagnostic("E056", detail="milp_domain")
    tour = [0]
    while len(tour) < len(neighbors):
        following = next((j for j in neighbors[tour[-1]] if j not in tour), None)
        if following is None:
            raise Diagnostic("E056", detail="milp_domain")
        tour.append(following)
    if 0 not in neighbors[tour[-1]]:
        raise Diagnostic("E056", detail="milp_domain")
    point = [0.]*len(tour)
    for position, vertex in zip(cycle.order, tour, strict=True):
        point[position] = float(cycle.levels[vertex])
    return tuple(point)


def _permutation(model, grid):
    """Detect one full distinct vector over a shared finite alphabet."""
    indices = [i for i, _ in grid]
    names = {model.parameters[i].name for i in indices}
    if not grid:
        return None
    for relation in model.constraints:
        if (relation.op != "=" or relation.left.op != "distinct" or relation.right.op != "number"
                or relation.right.value != 1):
            continue
        vector = relation.left.args[0]
        if vector.op != "array" or len(vector.args) != len(names):
            continue
        if {a.value for a in vector.args if a.op == "name"} != names:
            continue
        first = model.parameters[indices[0]]
        if not len(grid) <= grid[0][1] <= 256:
            continue
        if all((p.kind, p.lower, p.upper, p.choices) ==
               (first.kind, first.lower, first.upper, first.choices)
               for p in (model.parameters[i] for i in indices)):
            if first.kind == "choice":
                return first.choices
            lo, hi = bounds(first)
            return tuple(range(int(lo), int(hi)+1))
    return None


def prepare_discrete(model: Model, name: str) -> Method:
    if (name not in ("milp", "lattice") or model.task not in ("minimize", "maximize", "solve", "feasible")
            or model.dynamics or not model.parameters or any(p.binding != "global" for p in model.parameters)):
        raise Diagnostic("E050", detail="algorithm")
    initial, grid = [], []
    if name == "milp":
        levels, _ = _compile_mip(model)
        if levels is not None:
            return Method(MILP, tuple(float(p.start if p.start is not None else a)
                                      for p, a in zip(model.parameters, levels, strict=True)))
        for p in model.parameters:
            lo, hi = p.lower, p.upper
            if any(v is not None and abs(v) >= 2**53 for v in (lo, hi)):
                raise Diagnostic("E026", p.span, "integer_precision")
            if p.kind in ("whole", "integer") and (lo is None or hi is None):
                value = p.start if p.start is not None else 0
                if lo is not None:
                    value = max(value, math.ceil(lo))
                if hi is not None:
                    value = min(value, math.floor(hi))
            else:
                value = _dimension(p)[0]
            initial.append(float(value))
        return Method(MILP, tuple(initial))
    count = 1
    for index, p in enumerate(model.parameters):
        value, size = _dimension(p)
        if size is None or size > MAX_GRID:
            raise Diagnostic("E050", p.span, "lattice_domain")
        initial.append(value)
        if size > 1:
            grid.append((index, size))
            count = min(2**53, count*size)
    if not grid or len(grid) > 256:
        raise Diagnostic("E050", detail="lattice_domain")
    alphabet = _permutation(model, grid)
    if alphabet:
        count = math.perm(len(alphabet), len(grid))
        if all(model.parameters[i].start is None for i, _ in grid):
            for value, (index, _) in zip(alphabet, grid):
                initial[index] = float(value)
        if len({initial[i] for i, _ in grid}) != len(grid):
            raise Diagnostic("E026", detail="permutation")
    width = len(alphabet) if alphabet else len(grid)
    if count > MAX_GRID and 2 * (1 << (5*width-1).bit_length()) * (width+len(model.constraints)+1) > 1_000_000:
        raise Diagnostic("E053", detail="population")
    return Method(LATTICE, tuple(initial), grid=tuple(grid), candidates=count if count < 2**53 else None)


def _milp(model, evaluate):
    from .scipy_adapter import Outcome
    levels, problem = _compile_mip(model)
    n = len(model.parameters)
    direction = -1 if model.task == "maximize" else 1
    if isinstance(problem, _Cycle):
        c, lower, upper, integer, rows, edges, symmetric = _cycle_mip(problem, direction)
        offset = 0.
        formulation = "symmetric_cycle" if symmetric else "directed_cycle"
    elif isinstance(problem, _Walk):
        c, lower, upper, integer, rows = _walk_mip(problem, direction)
        offset, formulation = 0., "layered_path"
    else:
        cost, rows = problem
        offset = cost.get(-1, 0.)
        c = [direction * cost.get(i, 0.) for i in range(n)]
        if levels is None:
            formulation = "affine"
            lower = [0. if p.kind == "binary" else -math.inf if p.lower is None else p.lower for p in model.parameters]
            upper = [1. if p.kind == "binary" else math.inf if p.upper is None else p.upper for p in model.parameters]
            integer = [int(p.kind != "real") for p in model.parameters]
        else:
            formulation = "permutation"
            lower, upper = [levels[0]]*n, [levels[-1]]*n
            # For n consecutive integers, delta lies in [1-n,n-1]. A binary
            # order flag places it in exactly one of [1-n,-1] or [1,n-1].
            for i, j in combinations(range(n), 2):
                line = {i: 1., j: -1., len(c): -n}
                rows.extend(((">=", 1-n, line), ("<=", -1., line)))
                c.append(0.)
                lower.append(0.)
                upper.append(1.)
            integer = [1]*len(c)
    constraints = None
    if rows:
        if sum(len(row) for _, _, row in rows) > 500_000:
            raise Diagnostic("E053", detail="linear_matrix")
        r, j, value = [], [], []
        for k, (_, _, row) in enumerate(rows):
            for index, item in row.items():
                r.append(k)
                j.append(index)
                value.append(item)
        matrix = csc_array((value, (r, j)), shape=(len(rows), len(c)))
        constraints = LinearConstraint(matrix, [b if op != "<=" else -math.inf for op, b, _ in rows],
                                        [b if op != ">=" else math.inf for op, b, _ in rows])
    result = milp(c, integrality=integer, bounds=Bounds(lower, upper), constraints=constraints,
                  options={"time_limit": _MIP_SECONDS, "node_limit": _MIP_NODES, "mip_rel_gap": 0.})

    def number(value):
        return float(value) if value is not None and math.isfinite(value) else None

    bound = number(result.mip_dual_bound) if model.objective is not None else None
    nodes = number(result.mip_node_count)
    backend = dict(formulation=formulation, variables=len(c), integer_variables=sum(integer),
                   constraints=len(rows), mip_node_count=int(nodes) if nodes is not None else None,
                   mip_dual_bound=number(direction*bound+offset) if bound is not None else None,
                   mip_gap=number(result.mip_gap) if model.objective is not None else None,
                   time_limit_s=_MIP_SECONDS, node_limit=_MIP_NODES)
    log.info("HiGHS status=%d backend=%s", result.status, backend)
    point = None
    if result.x is not None:
        values = []
        for value, integral in zip(result.x, integer, strict=True):
            if not math.isfinite(value) or (integral and abs(value-round(value)) > 1e-8):
                raise Diagnostic("E056", detail="milp_domain")
            values.append(float(round(value) if integral else value))
        if isinstance(problem, _Cycle):
            vector = _cycle_point(problem, edges, symmetric, values)
        elif isinstance(problem, _Walk):
            vector = _walk_point(problem, values)
        else:
            vector = tuple(values[:n])
        point = evaluate(vector)
    root = model.task == "solve" and point is not None and point.is_root and point.feasible
    ok = bool(result.success and point is not None and point.feasible and (model.task != "solve" or root))
    if ok and model.objective is not None:
        reported = direction*result.fun + offset
        ok = (math.isfinite(reported) and
              abs(point.objective-reported) <= 1e-12 + 1e-10 * max(abs(reported), abs(point.objective)))
    reason = "converged" if ok else "no_feasible" if result.status == 2 else "not_converged"
    return Outcome(point, ok, reason, roots=(point,) if root else (),
                   scipy_status=int(result.status), backend=backend)


def _unrank(alphabet, size, rank):
    remaining = list(alphabet)
    values = []
    for i in range(size):
        stride = math.perm(len(remaining)-1, size-i-1)
        place, rank = divmod(rank, stride)
        values.append(remaining.pop(place))
    return values


def _packed_permutations(model, method, evaluate, alphabet, max_fe):
    """Enumerate consecutive groups in SciPy brute, charging every original point."""
    from .scipy_adapter import Outcome
    size = 128
    count = method.candidates
    direction = -1 if model.task == "maximize" else 1
    stream = permutations(alphabet, len(method.grid))
    seen = 0
    invalid = 0
    valid_count = 0
    best = None

    def batch(group):
        nonlocal seen, invalid, valid_count, best
        if int(group[0])*size != seen:
            raise RuntimeError("unexpected permutation order")
        take = min(size, count-seen, max_fe-seen)
        if take <= 0:
            raise RunStopped("limit")
        values = np.asarray(list(islice(stream, take)), dtype=float)
        if len(values) != take:
            raise RuntimeError("incomplete permutation group")
        try:
            raw = evaluate.permutations(values)
        except InvalidTrial:
            seen += take
            invalid += take
            if seen < count and seen >= max_fe:
                raise RunStopped("limit")
            return math.inf
        costs = np.asarray(raw, dtype=float)
        if costs.shape != (take,):
            raise RuntimeError("incomplete permutation batch")
        seen += take
        valid = np.isfinite(costs)
        valid_count += int(valid.sum())
        invalid += int((~valid).sum())
        if valid.any():
            signed = np.where(valid, direction*costs, math.inf)
            index = int(np.argmin(signed))
            candidate = float(costs[index])
            if best is None or float(signed[index]) < direction*best.objective:
                best = Evaluation(tuple(values[index].tolist()), candidate, margins=(0.,), violations=(0.,))
            cost = float(signed[index])
        else:
            cost = math.inf
        if seen < count and seen >= max_fe:
            raise RunStopped("limit")
        return cost

    brute(batch, (slice(0, math.ceil(count/size)),), workers=1, finish=None)
    if seen != count:
        raise RuntimeError("incomplete permutation search")
    log.info("permutation batches end width=%d points=%d invalid=%d", size, seen, invalid)
    if best is None:
        return Outcome(None, False, "no_feasible", proven=False, feasible_count=valid_count, nfev=seen)
    return Outcome(best, True, "exhaustive", proven=not invalid,
                   feasible_count=valid_count, nfev=seen)


def _exact_permutations(model, method, evaluate, alphabet):
    from .scipy_adapter import Outcome
    best = None
    roots = []
    feasible = 0
    invalid = 0
    direction = -1 if model.task == "maximize" else 1

    def score(rank):
        nonlocal best, feasible, invalid
        values = list(method.initial)
        for (i, _), value in zip(method.grid, _unrank(alphabet, len(method.grid), int(rank[0])), strict=True):
            values[i] = float(value)
        try:
            point = evaluate(tuple(values))
        except InvalidTrial:
            invalid += 1
            return math.inf
        if not point.feasible:
            return math.inf
        if point.objective is None or not math.isfinite(point.objective):
            invalid += 1
            return math.inf
        feasible += 1
        if point.is_root:
            if (len(roots)+1)*(len(values)+4*len(model.equations)+2*len(model.constraints)) > 500_000:
                raise Diagnostic("E053", detail="root_storage")
            roots.append(point)
        if best is None or direction*point.objective < direction*best.objective:
            best = point
        return direction*point.objective

    try:
        brute(score, (slice(0, method.candidates),), workers=1, finish=None)
    except RunStopped as stop:
        stop.roots = tuple(roots)
        raise
    ok = best is not None and (model.task != "solve" or bool(roots))
    reason = "exhaustive" if ok else "no_feasible" if best is None else "no_root"
    return Outcome(roots[0] if roots else best, ok, reason, tuple(roots),
                   proven=not invalid, feasible_count=feasible)


class _Witness(Exception):
    """Terminate on a verified root or feasibility witness, without claiming coverage."""


class _LatticeBatch(_Batch):
    def __init__(self, model, method, evaluate, limit, alphabet):
        self.actual_best = None
        self.alphabet = alphabet

        def checked(values):
            point = evaluate(values)
            if point.feasible:
                if point.is_root or model.task == "feasible":
                    raise _Witness(point)
                if self.actual_best is None or self.direction*point.objective < self.direction*self.actual_best.objective:
                    self.actual_best = point
            # A zero violation means this original relation passed. A strict
            # boundary at equality is rejected by the model even at zero distance.
            margins = tuple(0. for _ in point.violations) if point.feasible else tuple(
                -v if v else -1. if c.op in ("<", ">") and m == 0 else 0.
                for c, m, v in zip(model.constraints, point.margins, point.violations, strict=True))
            return replace(point, margins=margins)

        super().__init__(model, method, checked, limit)
        if alphabet:
            order = [alphabet.index(method.initial[i]) for i, _ in method.grid]
            order.extend(i for i in range(len(alphabet)) if i not in order)
            self.x0 = [order.index(i)/len(alphabet) for i in range(len(alphabet))]
            self.limits = [(0., 1.)] * len(alphabet)
            self.integral = [False] * len(alphabet)

    def decode(self, vector):
        if not self.alphabet:
            return super().decode(vector)
        order = np.argsort(vector, kind="stable")
        return tuple(float(self.alphabet[i]) for i in order[:len(self.axes)])


def _search(model, method, evaluate, max_fe, seed, alphabet):
    from .scipy_adapter import Outcome
    batch = _LatticeBatch(model, method, evaluate, max_fe, alphabet)
    try:
        batch.measure(tuple(method.initial[i] for i, _ in batch.axes))
        constraints = (NonlinearConstraint(batch.margins, 0., np.inf),) if model.constraints else ()
        result = differential_evolution(batch.objective, batch.limits, integrality=batch.integral,
                                        x0=batch.x0, constraints=constraints, init="sobol", popsize=5,
                                        rng=np.random.Generator(np.random.PCG64(seed)), workers=1, polish=False,
                                        updating="deferred", vectorized=True, callback=batch.finish_generation,
                                        atol=0., tol=0., maxiter=min(max_fe, 1000))
    except _Witness as found:
        point = found.args[0]
        return Outcome(point, True, "converged", roots=(point,) if point.is_root else (), cache_hits=batch.hits)
    except Exception:
        if batch.fault is not None:
            raise batch.fault
        raise
    if batch.fault is not None:
        raise batch.fault
    if not result.success and batch.requests >= max_fe:
        raise RunStopped("limit")
    best = batch.actual_best
    ok = bool(best is not None and result.success and model.task != "solve")
    reason = "converged" if ok else "no_root" if model.task == "solve" else "not_converged"
    return Outcome(best, ok, reason, nfev=int(result.nfev), cache_hits=batch.hits)


def solve_discrete(model, method, evaluate, *, max_fe, seed):
    from .scipy_adapter import _discrete
    started = perf_counter()
    log.info("discrete solve start algorithm=%s budget=%d", method.algorithm, max_fe)
    try:
        if max_fe <= 0:
            raise RunStopped("limit")
        if method.algorithm == MILP:
            result = _milp(model, evaluate)
        elif method.algorithm == LATTICE:
            alphabet = _permutation(model, method.grid)
            if method.candidates is not None and method.candidates <= MAX_GRID:
                if alphabet and hasattr(evaluate, "permutations"):
                    result = _packed_permutations(model, method, evaluate, alphabet, max_fe)
                elif alphabet:
                    result = _exact_permutations(model, method, evaluate, alphabet)
                else:
                    result = _discrete(model, method, evaluate, max_fe, seed)
            else:
                result = _search(model, method, evaluate, max_fe, seed, alphabet)
        else:
            raise Diagnostic("E050", detail="algorithm")
    except (RunStopped, Diagnostic) as exc:
        log.info("discrete solve stopped code=%s elapsed=%.6f", exc.code, perf_counter()-started)
        raise
    except Exception:
        log.exception("discrete solve failed elapsed=%.6f", perf_counter()-started)
        raise
    log.info("discrete end status=%s elapsed=%.6f", result.reason, perf_counter()-started)
    return result
