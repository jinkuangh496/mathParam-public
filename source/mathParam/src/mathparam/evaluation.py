"""Typed numeric operations. No source execution, filesystem or GUI dependencies."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_EVEN, localcontext
from math import ceil, floor, isfinite, trunc
from time import perf_counter

import numpy as np
from scipy import special

from .calculus import AnalysisWork, compile_calculus
from .dynamics import prepare_system, validate_times, RhsBudget
from .fit_metrics import FitScorer
from .logging_api import get_logger
from .model import Diagnostic, Evaluation, Expr, Model
from .numeric_selection import (AGGREGATES, REDUCERS, BranchScope, choose, elements,
                                guard_product, matrix_product, selected, transposed)

log = get_logger(__name__)
_ROUNDING = {
    "round": ROUND_HALF_EVEN,
    "trunc": ROUND_DOWN,
    "floor": ROUND_FLOOR,
}
_UNARY = {"+": np.positive, "-": np.negative, "abs": np.abs, "sin": np.sin, "cos": np.cos,
          "exp": np.exp, "sqrt": np.sqrt, "log": np.log}
_UNARY.update(total=np.sum, product=np.prod, mean=np.mean, norm=np.linalg.norm,
              transpose=np.transpose, distinct=lambda a: np.float64(np.unique(a).size == len(a)))
_UNARY.update(tan=np.tan, asin=np.arcsin, acos=np.arccos, atan=np.arctan, sinh=np.sinh,
              cosh=np.cosh, tanh=np.tanh, log10=np.log10, erf=special.erf, gamma=special.gamma,
              expi=special.expi, lambertw=special.lambertw, floor=np.floor, ceil=np.ceil, round=np.rint, trunc=np.trunc,
              sign=np.sign, repart=np.real, impart=np.imag, conj=np.conjugate)
_BINARY = {"+": np.add, "-": np.subtract, "*": np.multiply, "/": np.divide, "^": np.power,
           "@": np.matmul, "dot": np.dot,
           "_power_factor": lambda a, b: np.float64(0) if b == 0 else b*np.power(a, b-1),
           "same_bag": lambda a, b: np.float64(np.array_equal(np.sort(a), np.sort(b)))}
_BINARY.update(min=np.minimum, max=np.maximum, mod=np.remainder, atan2=np.arctan2,
               gammaincc=special.gammaincc, pair=lambda a, b: a + 1j*b)

_PREDICATES = {"eq": np.equal, "lt": np.less, "le": np.less_equal,
               "gt": np.greater, "ge": np.greater_equal,
               "and": np.logical_and, "or": np.logical_or, "not": np.logical_not}
_QUANTIFIERS = {"any", "all"}
_CHECK_FINITE = {"gamma", "expi", "lambertw", "gammaincc", "norm"}


def _real_operand(value, span, valid):
    """Never turn a NaN into a successful comparison or a true condition."""
    if np.iscomplexobj(value):
        raise Diagnostic("E028", span, "condition")
    finite = np.isfinite(value)
    if valid is not None:
        valid &= finite
    elif not np.all(finite):
        raise Diagnostic("E051", span, "condition")
    return value


def _truth(value, span, valid=None):
    return np.not_equal(_real_operand(value, span, valid), 0.)


def _predicate(op, values, span, valid):
    result = op(*(_real_operand(value, span, valid) for value in values))
    # Boolean arithmetic has different addition and subtraction semantics.
    return result.astype(np.float64)


def _aggregate(op, values, exact, span):
    first = np.asarray(values[0])
    if not first.ndim or any(np.shape(v) != first.shape for v in values):
        raise Diagnostic("E028", span, op)
    if not all(np.isfinite(v).all() for v in values):
        raise Diagnostic("E051", span, op)
    if op == "count":
        return np.float64(first.size)
    if op in ("min_all", "max_all"):
        return np.min(first) if op == "min_all" else np.max(first)
    if op == "sumproduct":
        terms = np.multiply(first, values[1])
    else:
        mask = first != 0
        if op == "countif":
            return np.float64(np.count_nonzero(mask))
        terms = np.asarray(values[1])[mask]
        if op == "averageif":
            if not terms.size:
                raise Diagnostic("E051", span, op)
            return np.mean(terms)
    if not exact:
        return np.sum(terms)
    # Check each product and each partial sum before cancellation can hide an
    # inexact integer, as for total and product in the ordinary stack program.
    total = 0
    for value in terms.flat:
        if abs(value) >= 2**53:
            raise Diagnostic("E026", span, "integer_precision")
        total += int(value)
        if abs(total) >= 2**53:
            raise Diagnostic("E026", span, "integer_precision")
    return np.float64(total)


def _quantize_decimal(value: float, decimals: int, mode: str) -> float:
    """Quantize a finite binary64 value without overflowing large decimal counts."""
    if decimals <= 15:
        factor = 10.0 ** decimals
        scaled = value * factor
        if isfinite(scaled):
            if mode == "trunc":
                scaled = trunc(scaled)
            elif mode == "floor":
                scaled = floor(scaled)
            else:
                scaled = round(scaled)
            result = scaled / factor
            return 0.0 if result == 0 else result
    if decimals == 0:
        quantum = Decimal(1)
    elif decimals > 1074:
        # Every finite binary64 value is an exact multiple of 2^-1074 and therefore
        # already lies on every decimal grid with more than 1074 fractional places.
        return value
    else:
        quantum = Decimal(1).scaleb(-decimals)
    rounding = _ROUNDING[mode]
    with localcontext() as context:
        context.prec = min(2000, max(50, decimals + 340))
        result = float(Decimal(str(value)).quantize(quantum, rounding=rounding))
    return 0.0 if result == 0 else result


def _pick(values, index):
    index = np.asarray(index)
    if (np.ndim(values) != 1 or np.iscomplexobj(index) or not np.isfinite(index).all()
            or (index < 1).any() or (index > len(values)).any() or (index != np.trunc(index)).any()):
        raise Diagnostic("E028", detail="pick")
    return values[index.astype(np.intp)-1]


_BINARY["pick"] = _pick
_ROW_NAMES = object()


def _value(value):
    if isinstance(value, np.ndarray) and value.ndim:
        return tuple(_value(v) for v in value)
    if np.iscomplexobj(value):
        real, imag = _finite(value.real), _finite(value.imag)
        return real if imag == 0 else {"real": real, "imaginary": imag}
    return _finite(value)


def _compile(expr: Expr, integer_names=None, *, selectable=False):
    """Build a closed stack program using only the registered arithmetic operations."""
    program = []
    names = set()
    conditional = False
    quantified = False

    def subprogram(node, *, masked=True):
        nonlocal conditional, quantified
        fn, dependencies = _compile(node, integer_names, selectable=masked)
        names.update(dependencies)
        conditional |= fn.conditional
        quantified |= fn.quantified
        return fn

    def visit(node):
        nonlocal conditional, quantified
        if node.op == "array" and node.args and all(v.op == "number" for v in node.args):
            fixed = np.array([child.value for child in node.args], dtype=np.float64)
            if fixed.size > 4096:
                raise Diagnostic("E053", node.span)
            fixed.flags.writeable = False
            program.append(("const", fixed, node.span))
            if integer_names and _integer(node, integer_names):
                program.append(("check_int", None, node.span))
            return
        if node.op in {"derivative", "integral", "rootof"}:
            calculate, external = compile_calculus(node, lambda part: _compile(part, integer_names))
            program.append(("calculus", (calculate, external), node.span))
            names.update(external)
            return
        if node.op in ("if", "iflt"):
            if len(node.args) != (3 if node.op == "if" else 4):
                raise Diagnostic("E022", node.span, node.op)
            conditional |= node.op == "if"
            for arg in node.args[:-2]:
                visit(arg)
            branches = tuple(subprogram(case) for case in node.args[-2:])
            program.append((node.op, branches, node.span))
            if integer_names and _integer(node, integer_names):
                program.append(("check_int", None, node.span))
            return
        if node.op in _QUANTIFIERS:
            quantified = True
            child = subprogram(node.args[0], masked=selectable)
            program.append(("quantifier", (node.op, child), node.span))
            return
        if node.op in ("and", "or"):
            # Combine columns as they arrive instead of retaining every
            # intermediate array for a variadic condition on a large table.
            visit(node.args[0])
            for arg in node.args[1:]:
                visit(arg)
                program.append(("predicate", (_PREDICATES[node.op], 2), node.span))
            return
        if selectable and node.op == "@":
            exact = bool(integer_names) and _integer(node, integer_names)
            program.append(("matrix", (*map(subprogram, node.args), exact), node.span))
            if exact:
                program.append(("check_int", None, node.span))
            return
        if selectable and node.op in REDUCERS:
            # A reduction consumes the entire operand, even if a different
            # vector happens to have the same length as the outer condition.
            program.append(("whole", subprogram(node, masked=False), node.span))
            return
        if selectable and node.op == "array" and node.args:
            program.append(("elements", tuple(map(subprogram, node.args)), node.span))
            return
        if selectable and node.op == "transpose":
            program.append(("transpose", subprogram(node.args[0]), node.span))
            return
        if selectable and node.op == "pick":
            # The lookup vector is not a column of observations. Only its
            # indices participate in the enclosing per-observation selection.
            program.append(("whole", subprogram(node.args[0], masked=False), node.span))
            visit(node.args[1])
            program.append(("two", _pick, node.span))
            return
        for arg in node.args:
            visit(arg)
        exact = bool(integer_names) and _integer(node, integer_names)
        if node.op == "number":
            program.append(("const", np.float64(node.value), node.span))
        elif node.op == "imag":
            program.append(("const", np.complex128(1j), node.span))
        elif node.op == "array" and node.args:
            program.append(("array", len(node.args), node.span))
        elif node.op == "local":
            program.append(("load", node.value, node.span))
        elif node.op == "name":
            names.add(node.value)
            program.append(("load", node.value, node.span))
        elif node.op in _PREDICATES:
            program.append(("predicate", (_PREDICATES[node.op], len(node.args)), node.span))
        elif node.op in AGGREGATES:
            program.append(("aggregate", (node.op, len(node.args), exact), node.span))
        elif len(node.args) == 1 and node.op in _UNARY:
            kind = "reduce_int" if exact and node.op in ("total", "product") else "one"
            program.append((kind, _UNARY[node.op], node.span))
        elif len(node.args) == 2 and node.op in _BINARY:
            kind = "multiply_int" if exact and node.op in ("dot", "@") else "two"
            program.append((kind, _BINARY[node.op], node.span))
        else:
            raise Diagnostic("E022", node.span, node.op)
        if node.op in _CHECK_FINITE:
            # Special functions can report a pole as infinity even when the
            # surrounding NumPy error mode is set to raise.
            program.append(("finite", None, node.span))
        if exact:
            program.append(("check_int", None, node.span))

    visit(expr)

    def run(scope, work=None, *, valid=None, mask=None):
        stack = []
        for kind, op, span in program:
            try:
                if kind == "const":
                    stack.append(op if mask is None else selected(op, mask))
                elif kind == "load":
                    if mask is None:
                        stack.append(scope[op])
                    elif isinstance(scope, BranchScope):
                        stack.append(scope.load(op, mask, valid))
                    else:
                        stack.append(selected(scope[op], mask))
                elif kind == "check_int":
                    # Reject on the first unsafe integer, before a later subtraction can hide it.
                    v = stack[-1]
                    if np.ndim(v):
                        if np.any(np.abs(v) >= 2**53) or np.any(v != np.trunc(v)):
                            raise Diagnostic("E026", span, "integer_precision")
                    elif abs(v) >= 2**53 or not float(v).is_integer():
                        raise Diagnostic("E026", span, "integer_precision")
                elif kind == "reduce_int":
                    acc = 0 if op is np.sum else 1
                    for item in stack[-1].flat:
                        acc = acc + int(item) if op is np.sum else acc * int(item)
                        if abs(acc) >= 2**53:
                            raise Diagnostic("E026", span, "integer_precision")
                    stack[-1] = np.float64(acc)
                elif kind == "multiply_int":
                    right = stack.pop()
                    left = stack[-1]
                    guard_product(left, right, span)
                    stack[-1] = op(left, right)
                elif kind == "finite":
                    if valid is None and not np.isfinite(stack[-1]).all():
                        raise Diagnostic("E051", span)
                elif kind == "array":
                    values = np.asarray(stack[-op:])
                    if values.size > 4096:
                        raise Diagnostic("E053", span)
                    stack[-op:] = [values]
                elif kind == "elements":
                    stack.append(elements(op, scope, work, mask, span))
                elif kind == "transpose":
                    stack.append(transposed(op, scope, work, mask))
                elif kind == "matrix":
                    stack.append(matrix_product(*op, scope, work, mask, span))
                elif kind == "whole":
                    stack.append(op(scope, work))
                elif kind == "calculus":
                    calculate, external = op
                    frame = scope
                    if mask is not None:
                        frame = {name: (scope.load(name, mask, valid) if isinstance(scope, BranchScope)
                                        else selected(scope[name], mask)) for name in external}
                    stack.append(calculate(frame, work if work is not None else AnalysisWork()))
                elif kind in ("if", "iflt"):
                    if kind == "iflt":
                        threshold = stack.pop()
                        condition = np.less(stack.pop(), threshold)
                    else:
                        condition = _truth(stack.pop(), span, valid)
                    stack.append(choose(condition, op, scope, work, mask, valid, broadcast=kind == "if"))
                elif kind == "predicate":
                    function, width = op
                    stack[-width:] = [_predicate(function, stack[-width:], span, valid)]
                elif kind == "aggregate":
                    key, width, exact = op
                    stack[-width:] = [_aggregate(key, stack[-width:], exact, span)]
                elif kind == "quantifier":
                    key, child = op
                    # A fitted column is one scalar per row. Only mathematical
                    # array axes participate in an any/all reduction.
                    if not child.variables.isdisjoint(scope.get(_ROW_NAMES, ())):
                        value = child(scope, work, mask=mask, valid=valid)
                        stack.append(_truth(value, span, valid).astype(np.float64))
                    else:
                        flags = _truth(child(scope, work), span)
                        stack.append(np.float64(flags.any() if key == "any" else flags.all()))
                elif kind == "one":
                    stack[-1] = op(stack[-1])
                else:
                    right = stack.pop()
                    stack[-1] = op(stack[-1], right)
                if valid is not None and kind in ("one", "two", "aggregate"):
                    # An invalid intermediate must not be hidden by a later
                    # power of zero, minimum, etc. Each column is independent.
                    valid &= np.isfinite(stack[-1])
            except KeyError:
                raise Diagnostic("E021", span, str(op)) from None
            except (ValueError, ArithmeticError, TypeError):
                raise Diagnostic("E051", span) from None
        return stack[0]

    run.instructions = program
    run.expression = expr
    run.conditional = conditional
    run.quantified = quantified
    run.variables = names.copy()
    return run, names


class _Formula:
    """Only execute definitions reachable from this expression, in dependency order."""

    def __init__(self, expr, definitions, integer_names=None, *, row_names=()):
        self.body, variables = _compile(expr, integer_names)
        self.steps = []
        self.rows = set(row_names)
        if self.rows:
            for name, (_, required) in definitions:
                if self.rows.intersection(required):
                    self.rows.add(name)
        for name, (formula, required) in reversed(definitions):
            if name in variables:
                variables.remove(name)
                variables.update(required)
                self.steps.append((name, formula))
        self.steps.reverse()
        self.variables = variables
        self.deferred = None
        if self.steps and (self.body.conditional or any(fn.conditional for _, fn in self.steps)):
            self.deferred = {name: _compile(fn.expression, integer_names, selectable=True)[0]
                             for name, fn in self.steps}
            log.debug("compiled guarded definitions count=%d", len(self.steps))

    def __call__(self, scope, work=None, *, valid=None):
        if self.deferred is not None:
            scope = BranchScope(scope, self.deferred, work, valid, self.rows)
            if self.rows:
                scope[_ROW_NAMES] = self.rows
        elif self.steps or (self.rows and self.body.quantified):
            scope = scope.copy()
            if self.rows:
                scope[_ROW_NAMES] = self.rows
            for name, formula in self.steps:
                scope[name] = formula(scope, work, valid=valid)
        return self.body(scope, work, valid=valid)


@dataclass(frozen=True)
class _Response:
    formula: _Formula | None
    columns: dict
    bindings: dict
    destinations: np.ndarray
    local_rows: np.ndarray


def _tuple(values):
    return tuple(values.tolist())


def _finite(value):
    if not np.isfinite(value):
        raise Diagnostic("E056")
    return float(value)


def _integer(expr, symbols):
    if expr.op == "number":
        return float(expr.value).is_integer()
    if expr.op == "name":
        return expr.value in symbols
    if (expr.op in {"distinct", "same_bag", "count", "countif"}
            or expr.op in _QUANTIFIERS or expr.op in _PREDICATES):
        return True
    if expr.op == "if":
        return all(_integer(arg, symbols) for arg in expr.args[1:])
    if expr.op == "sumif":
        return _integer(expr.args[1], symbols)
    if expr.op in {"+", "-", "*", "abs", "array", "total", "product", "transpose", "dot", "@",
                   "sumproduct", "min", "max", "min_all", "max_all"}:
        return all(_integer(arg, symbols) for arg in expr.args)
    return (expr.op == "^" and expr.args[1].op == "number" and expr.args[1].value >= 0
            and all(_integer(arg, symbols) for arg in expr.args))


def _literal(expr):
    return (expr.op == "number" or
            (expr.op in {"+", "-"} and len(expr.args) == 1 and _literal(expr.args[0])))


def _test_relation(left, op, right, exact, atol=1e-12, rtol=1e-10):
    delta = _finite(np.subtract(left, right))
    tolerance = 0.0 if exact else atol + rtol * max(abs(left), abs(right))
    if op == "=":
        return delta, abs(delta) <= tolerance, abs(delta)
    margin = -delta if op in {"<", "<="} else delta
    passed = margin > 0 if op in {"<", ">"} else margin >= -tolerance
    return margin, passed, max(0.0, -margin)


_POINTWISE = frozenset("""
    name number + - * / ^ abs sin cos tan asin acos atan sinh cosh tanh exp log log10
    sqrt floor ceil round sign trunc min max mod atan2 erf
""".split() + [*_PREDICATES, "if"])


def _permutation_levels(model):
    """Only one distinctness constraint, a common alphabet and scalar costs."""
    if (model.task not in {"minimize", "maximize"} or len(model.constraints) != 1
            or model.dynamics or len(model.parameters) < 6):
        return ()
    rel = model.constraints[0]
    if (rel.op != "=" or rel.left.op != "distinct" or rel.right.op != "number"
            or rel.right.value != 1 or rel.left.args[0].op != "array"):
        return ()
    elements = rel.left.args[0].args
    levels = model.parameters[0].choices
    if (len(levels) < len(elements) or len(elements) != len(model.parameters)
            or {v.value for v in elements if v.op == "name"} != set(model.parameter_names)
            or any(p.kind != "choice" or p.choices != levels or p.binding != "global"
                   for p in model.parameters)):
        return ()
    arrays = set()
    constants = {name for name, expr in model.definitions if _literal(expr)}

    def table(node):
        if node.op == "name":
            return node.value in arrays
        return (node.op == "array" and
                all(_literal(arg) or (arg.op == "name" and arg.value in constants) for arg in node.args))

    def is_scalar(node):
        if node.op == "name":
            return node.value not in arrays
        if node.op in ("pick", "total", "mean"):
            return table(node.args[0]) and all(is_scalar(arg) for arg in node.args[1:])
        return node.op in _POINTWISE and all(is_scalar(arg) for arg in node.args)

    for name, expr in model.definitions:
        if table(expr):
            arrays.add(name)
        elif not is_scalar(expr):
            return ()
    return levels if is_scalar(model.objective) else ()


class _RelationCache:
    """One run's last complete, deterministic constraint vector; never shared by requests."""
    def __init__(self, relations, bindings, width):
        self.dependencies = [[] for _ in range(width)]
        for i, (left, _, right, *_) in enumerate(relations):
            for name in left.variables | right.variables:
                self.dependencies[bindings[name]].append(i)
        self.previous = None
        self.values = [None] * len(relations)
        self.hits = 0

    def constraints(self, vector, relations, scope):
        bits = vector.view(np.uint64)
        if self.previous is None:
            changed = range(len(relations))
        else:
            changed = sorted({j for i in np.flatnonzero(bits != self.previous) for j in self.dependencies[i]})
        records = self.values.copy()
        for j in changed:
            _, _, records[j] = _relation(relations[j], scope, None)
        # Commit only after every changed relation has succeeded.
        self.hits += len(relations) - len(changed)
        self.previous = bits.copy()
        self.values = records
        return zip(*records, strict=True)


def _relation(parts, scope, work):
    left, op, right, exact, atol, rtol = parts
    left_value, right_value = left(scope, work), right(scope, work)
    if np.ndim(left_value) == 0 and np.ndim(right_value) == 0:
        a, b = _finite(left_value), _finite(right_value)
        if exact and max(abs(a), abs(b)) > 2**53:
            raise Diagnostic("E026", detail="integer_precision")
        return a, b, _test_relation(a, op, b, exact, atol, rtol)
    a, b = np.broadcast_arrays(np.asarray(left_value), np.asarray(right_value))
    if np.iscomplexobj(a) or np.iscomplexobj(b) or not np.isfinite(a).all() or not np.isfinite(b).all():
        raise Diagnostic("E056")
    if exact and max(float(np.max(np.abs(a))), float(np.max(np.abs(b)))) > 2**53:
        raise Diagnostic("E026", detail="integer_precision")
    delta = np.subtract(a, b)
    tolerance = 0.0 if exact else atol + rtol * np.maximum(np.abs(a), np.abs(b))
    if op == "=":
        margin = -np.abs(delta)
        passed = bool(np.all(np.abs(delta) <= tolerance))
        violation = float(np.max(np.abs(delta)))
    elif op in {"<", "<="}:
        margin = -delta
        passed = bool(np.all(margin > 0 if op == "<" else margin >= -tolerance))
        violation = float(np.max(np.maximum(0.0, -margin)))
    else:
        margin = delta
        passed = bool(np.all(margin > 0 if op == ">" else margin >= -tolerance))
        violation = float(np.max(np.maximum(0.0, -margin)))
    worst = float(np.min(margin))
    return float(np.mean(a)), float(np.mean(b)), (worst, passed, violation)


class Evaluator:
    """Static setup partitions rows and columns, without making a numerical probe."""

    def __init__(self, model: Model, *, oscillation=None):
        started = perf_counter()
        log.debug("prepare evaluator task=%s rows=%d", model.task, len(model.rows))
        self.model = model
        pending = [e for _, e in model.definitions] + [f.expr for f in model.fits]
        all_constraints = model.constraints + model.parameter_constraints
        pending.extend(e for r in all_constraints + model.equations for e in (r.left,r.right))
        if model.objective is not None:
            pending.append(model.objective)
        self.uses_integral = False
        self.permutation_levels = _permutation_levels(model)
        self.batch_objective = (model.task in {"minimize", "maximize"}
                                and not model.constraints and not model.parameter_constraints
                                and not model.dynamics and not model.sweeps
                                and all(p.kind == "real" and p.binding == "global" for p in model.parameters))
        while pending:
            expr = pending.pop()
            if expr.op not in _POINTWISE:
                self.batch_objective = False
            if expr.op in ("integral", "rootof"):
                self.uses_integral = True
                break
            pending.extend(expr.args)
        integral = {p.name for p in model.parameters if p.kind in {"whole", "integer", "binary"}
                    or (p.kind == "choice" and all(float(v).is_integer() for v in p.choices))}
        self._integer_names = integral if integral else None
        definitions = []
        for name, expr in model.definitions:
            definitions.append((name, _compile(expr, self._integer_names)))
            if _integer(expr, integral):
                integral.add(name)
        self._bindings = dict(zip((p.name for p in model.parameters), model.layout[1], strict=True))
        globals_ = {k for k, index in self._bindings.items() if isinstance(index, int)}
        if model.dynamics is not None:
            globals_.update(k for k,_,_ in model.dynamics.samples)

        def scalar(expr):
            formula = _Formula(expr, definitions, self._integer_names)
            if not formula.variables <= globals_:
                raise Diagnostic("E050", expr.span, "scalar")
            return formula

        self._relations = []
        policy = model.strategy
        self.eq_atol = 1e-12 if policy.eq_atol is None else policy.eq_atol
        self.eq_rtol = 1e-10 if policy.eq_rtol is None else policy.eq_rtol
        if not (0 <= self.eq_atol < float("inf") and 0 <= self.eq_rtol < 1):
            raise Diagnostic("E052", detail="eq_atol/eq_rtol")
        for r in model.equations + model.constraints + model.parameter_constraints:
            a, b = _integer(r.left, integral), _integer(r.right, integral)
            exact = (a and b) or (a and _literal(r.right)) or (b and _literal(r.left))
            tolerances = (self.eq_atol, self.eq_rtol) if r.op == "=" else (1e-12, 1e-10)
            self._relations.append((scalar(r.left), r.op, scalar(r.right), exact, *tolerances))
        self._problem_constraint_count = len(model.constraints)
        self._parameter_relation_start = len(model.equations) + len(model.constraints)
        self._parameter_constraint_count = len(model.parameter_constraints)
        self.rounding = model.strategy.rounding or "round"
        self.needs_quantization = any(
            parameter.decimals is not None
            or parameter.fixed
            or parameter.kind in {"whole", "integer", "binary"}
            for parameter in model.expanded_parameters
        )
        self._objective = scalar(model.objective) if model.objective else None
        self.readout_width = 0
        self._readouts = ()
        self._groups, self._locations = {}, {}
        self._components = () if oscillation is None else tuple(
            scalar(expr) for expr in (oscillation.base, oscillation.amplitude, oscillation.phase))
        self._scalar_objective = None
        if self.batch_objective and self._objective and not self._relations and not model.fits:
            from .scalar_rates import scalar_formulas
            self._scalar_objective = scalar_formulas((self._objective, *self._components))
            log.debug("scalar objective specialized=%s", self._scalar_objective is not None)
        self.mask = ()
        self.observations = ()
        self._responses = []
        self.observed = self.weights = ()
        self.zero_weight = 0
        self.system = None
        self.predictor = None
        self._system_mask = ()
        self._system_positions = None
        if model.dynamics is not None:
            from .scalar_rates import scalar_rates
            self.system = prepare_system(model.dynamics, lambda e: _Formula(e, definitions), scalar_rates=scalar_rates)
            sampled = set()
            for table in model.data_blocks:
                column = table.columns.index(model.dynamics.time)
                local = validate_times(model.dynamics, tuple(row[column] for row in table.rows))
                sampled.update(local)
            forward = model.dynamics.start < model.dynamics.stop
            self.times = validate_times(model.dynamics, sorted(sampled, reverse=not forward))
        if model.fits:
            self._prepare_table(definitions)
            if model.prediction:
                from .prediction_binding import PredictionBinding
                self.predictor = PredictionBinding(self, definitions)
        if model.readouts:
            from .language._science import bind_readouts
            fields, self.readout_width, self._groups, self._locations = bind_readouts(
                model, self.times if self.system else (), self.system.names if self.system else (), self._system_mask)
            self._readouts = tuple((key, _Formula(expr, definitions, self._integer_names)) for key, expr in fields)
        log.debug("evaluator ready parameters=%d observations=%d elapsed=%.6f",
                  len(model.expanded_parameters), len(self.observed), perf_counter() - started)

    def _prepare_table(self, definitions):
        m = self.model
        size = m.response_cells
        if not size:
            raise Diagnostic("E031")
        if size > 1_000_000:
            raise Diagnostic("E053", detail="responses")
        bindings = {k: np.asarray(v) for k, v in self._bindings.items() if not isinstance(v, int)}
        binding_cells = offset = visited = 0
        masks, observations, measured, cached = [], [], [], {}
        weights = np.ones(size)
        if self.system:
            width = len(self.system.names)
            time_positions = {time: i*width for i, time in enumerate(self.times)}
            output_positions = {name: i for i, name in enumerate(self.system.names)}
            source_positions = np.empty(size, dtype=np.intp)
            requested = np.zeros(len(self.times)*width, dtype=bool)
        for part in m.data_blocks:
            columns = {name: i for i, name in enumerate(part.columns)}
            table = np.asarray(part.rows, dtype=np.float64)
            if table.ndim != 2 or table.shape[1] != len(columns) or np.any(np.isinf(table)):
                raise Diagnostic("E030")
            y_columns = [columns[fit.column] for fit in part.fits]
            missing = np.isnan(table)
            if m.missing == "error" and missing.any():
                raise Diagnostic("E031")
            if m.missing == "mask_response":
                inputs = sorted(set(range(len(columns))) - set(y_columns))
                if missing[:, inputs].any():
                    raise Diagnostic("E031")
            mask = ~missing[:, y_columns]
            if m.missing == "drop_row":
                mask[missing.any(axis=1)] = False
            if part.fit_masks:
                included = np.asarray(part.fit_masks, dtype=bool).T
                if included.shape != mask.shape:
                    raise Diagnostic("E030", detail="fitRows")
                if self.system:
                    # Keep output cells for validation at existing integration times.
                    for i, fit in enumerate(part.fits):
                        times = table[mask[:, i], columns[m.dynamics.time]]
                        pos = output_positions[fit.column]
                        requested[[time_positions[t]+pos for t in times]] = True
                mask &= included
            rows, responses = np.nonzero(mask)
            if not len(rows):
                raise Diagnostic("E031")
            masks.extend(mask.ravel().tolist())
            observations.extend(zip((rows+offset+1).tolist(),
                                    (responses+len(self._responses)).tolist(), strict=True))
            measured.extend(table[:, y_columns][mask].tolist())
            mapping = np.empty(mask.shape, dtype=np.intp)
            mapping[mask] = np.arange(visited, visited+len(rows))
            for i, fit in enumerate(part.fits):
                if id(fit) not in cached:
                    cached[id(fit)] = (None if fit.expr.op == "prediction" else
                                       _Formula(fit.expr, definitions, self._integer_names,
                                                row_names=set(m.columns) | bindings.keys()))
                f = cached[id(fit)]
                selected = np.flatnonzero(mask[:, i])
                if not len(selected):
                    raise Diagnostic("E031", fit.expr.span, fit.column)
                dest = mapping[selected, i]
                if fit.weight:
                    weights[dest] = table[selected, columns[fit.weight]]
                if not np.any(weights[dest] > 0):
                    raise Diagnostic("E032", fit.expr.span, fit.column)
                variables = f.variables if f is not None else set()
                binding_cells += len(dest)*(len(variables & columns.keys()) + len(variables & bindings.keys()))
                if binding_cells > 2_000_000:
                    raise Diagnostic("E053", fit.expr.span, "response_bindings")
                data = {name: table[selected, columns[name]] for name in variables & columns.keys()}
                local = {name: bindings[name][selected+offset] for name in variables & bindings.keys()}
                self._responses.append(_Response(f, data, local, dest, selected))
                if self.system:
                    times = table[selected, columns[m.dynamics.time]]
                    pos = output_positions[fit.column]
                    source_positions[dest] = [time_positions[t]+pos for t in times]
            visited += len(rows)
            offset += len(table)
        self.observations = tuple(observations)
        self.mask = tuple(masks)
        self.observed = tuple(measured)
        self._target = np.asarray(self.observed)
        weights = weights[:visited]
        if (weights < 0).any() or not np.isfinite(weights).all():
            raise Diagnostic("E032")
        self.zero_weight = int(np.count_nonzero(weights == 0))
        self.weights = _tuple(weights)
        self.scorer = FitScorer(m.loss, self._target, weights, self._responses)
        if self.system:
            self._system_positions = source_positions[:visited]
            requested[self._system_positions] = True
            self._system_mask = _tuple(requested)

    def screen(self, values, *, waves=False):
        """Evaluate columns together in the same stack program, preserving invalid trials."""
        if (not (self.batch_objective or self.permutation_levels)
                or values.ndim != 2 or values.shape[1] != len(self._bindings)
                or len(values) > 128 or not np.isfinite(values).all()):
            raise Diagnostic("E026", detail="batch")
        if self.permutation_levels:
            ordered = np.sort(values, axis=1)
            if (not np.isin(values, self.permutation_levels).all()
                    or np.any(ordered[:, 1:] == ordered[:, :-1])):
                raise Diagnostic("E026", detail="permutation")
        scope = {name: values[:, index] for name, index in self._bindings.items()}
        for parameter in self.model.parameters:
            column = scope[parameter.name]
            if ((parameter.lower is not None and np.any(column < parameter.lower))
                    or (parameter.upper is not None and np.any(column > parameter.upper))):
                raise Diagnostic("E026", parameter.span)
        valid = np.ones(len(values), dtype=bool)
        with np.errstate(over="ignore", divide="ignore", invalid="ignore", under="ignore"):
            result = self._objective(scope, valid=valid)
            if waves:
                if len(self._components) != 3:
                    raise Diagnostic("E050", detail="oscillatory_structure")
                parts = [expr(scope, valid=valid) for expr in self._components]
                return tuple(np.where(valid, v, np.nan) for v in (result, *parts))
        return np.where(valid, result, np.nan)

    def quantize(self, parameters):
        """Return the candidate the objective is allowed to observe."""
        vector = np.asarray(parameters, dtype=np.float64).copy()
        if vector.shape != (len(self.model.expanded_parameters),) or not np.isfinite(vector).all():
            raise Diagnostic("E026")
        for index, parameter in enumerate(self.model.expanded_parameters):
            value = float(vector[index])
            if parameter.decimals is not None:
                value = _quantize_decimal(value, parameter.decimals, self.rounding)
            if parameter.lower is not None and value < parameter.lower:
                value = parameter.lower
            if parameter.upper is not None and value > parameter.upper:
                value = parameter.upper
            if parameter.fixed:
                value = float(parameter.lower)
            if parameter.kind in {"whole", "integer"}:
                low = parameter.lower
                high = parameter.upper
                if low is not None:
                    low = ceil(low)
                if high is not None:
                    high = floor(high)
                value = float(round(value))
                if low is not None and value < low:
                    value = float(low)
                if high is not None and value > high:
                    value = float(high)
            elif parameter.kind == "binary":
                value = float(min(1.0, max(0.0, round(value))))
            vector[index] = value
        return vector

    def parameter_check(self, parameters):
        """Check the declared domain and parameter-only hard constraints."""
        vector = np.asarray(parameters, dtype=np.float64)
        if vector.shape != (len(self.model.expanded_parameters),) or not np.isfinite(vector).all():
            return False, (), (), 0.0
        feasible = True
        for value, parameter in zip(vector, self.model.expanded_parameters, strict=True):
            if ((parameter.lower is not None and value < parameter.lower)
                    or (parameter.upper is not None and value > parameter.upper)
                    or (parameter.kind in {"binary", "whole", "integer"} and not value.is_integer())
                    or (parameter.kind == "binary" and value not in (0.0, 1.0))
                    or (parameter.kind == "choice" and value not in parameter.choices)):
                feasible = False
        margins, violations = [], []
        total = 0.0
        if self._parameter_constraint_count:
            scope = {name: vector[index] for name, index in self._bindings.items()
                     if isinstance(index, int)}
            # This preflight runs outside __call__ and needs the same domain
            # checks. A later comparison must not conceal a division by zero.
            try:
                with np.errstate(over="raise", divide="raise", invalid="raise"):
                    for relation in self._relations[self._parameter_relation_start:]:
                        _, _, (margin, passed, violation) = _relation(relation, scope, None)
                        margins.append(margin)
                        violations.append(violation)
                        feasible = feasible and passed
                        total += violation
            except FloatingPointError:
                raise Diagnostic("E056") from None
        return feasible, tuple(margins), tuple(violations), total

    def synthetic_parameter_failure(self, vector, margins, violations, total):
        """An infeasible parameter-domain point without touching the user objective."""
        penalty = 1.0e12 + float(total)
        objective = penalty if self.model.task != "maximize" else -penalty
        if self.model.task == "solve":
            width = len(self.model.equations)
        elif self.model.fits:
            width = len(self.observed)
        else:
            width = 0
        residuals = (penalty ** 0.5,) * width
        padded = (0.0,) * self._problem_constraint_count + tuple(margins)
        return Evaluation(
            parameters=tuple(map(float, vector)),
            objective=objective,
            residuals=residuals,
            weighted=residuals,
            margins=padded,
            violations=(0.0,) * self._problem_constraint_count + tuple(violations),
            feasible=False,
        )

    def readouts(self, point):
        """Project an accepted solution without calling the objective or integrator."""
        frame = {name: np.float64(point.parameters[index]) for name, index in self._bindings.items()
                 if isinstance(index, int)}
        for name, indices in self._groups.items():
            frame[name] = np.array([point.parameters[i] for i in indices])
        for key, (i, j) in self._locations.items():
            value = point.trajectory.values[i][j]
            if value is None:
                raise Diagnostic("E031")
            frame[key] = np.float64(value)
        with np.errstate(over="raise", divide="raise", invalid="raise"):
            return {key: _value(formula(frame)) for key, formula in self._readouts}

    def relation_cache(self):
        model = self.model
        if (len(model.constraints) < 64 or model.dynamics or model.equations or self.uses_integral
                or model.fits or model.sweeps or len(model.parameters) < 4):
            return None
        return _RelationCache(self._relations, self._bindings, len(model.parameters))

    def __call__(self, parameters, *, work=None, relation_cache=None, screen_prediction=False):
        """One evaluation shared by objectives, residuals, constraints and reporting."""
        vector = np.asarray(parameters, dtype=np.float64)
        if screen_prediction:
            # The solver has quantized the vector. Keep this gate BEFORE the
            # prediction and pass its exact margins through this call only.
            if (self.predictor is None or self._parameter_relation_start or self.system
                    or self.uses_integral or relation_cache is not None):
                raise Diagnostic("E050", detail="prediction_screen")
            ok, margins, violations, total = self.parameter_check(vector)
            if not ok:
                return self.synthetic_parameter_failure(vector, margins, violations, total)
            try:
                with np.errstate(over="raise", divide="raise", invalid="raise"):
                    return self._at(vector, True, work, checked=(margins, violations))
            except (FloatingPointError, OverflowError):
                raise Diagnostic("E056") from None
        if vector.shape != (len(self.model.expanded_parameters),) or not np.isfinite(vector).all():
            raise Diagnostic("E026")
        feasible = True
        for value, parameter in zip(vector, self.model.expanded_parameters, strict=True):
            if ((parameter.lower is not None and value < parameter.lower)
                    or (parameter.upper is not None and value > parameter.upper)
                    or (parameter.kind in {"binary", "whole", "integer"} and not value.is_integer())
                    or (parameter.kind == "choice" and value not in parameter.choices)):
                feasible = False
        try:
            with np.errstate(over="raise", divide="raise", invalid="raise"):
                if self._scalar_objective is not None:
                    coordinates = _tuple(vector)
                    scope = {name: coordinates[i] for name, i in self._bindings.items()}
                    score, *components = self._scalar_objective(scope)
                    return Evaluation(coordinates, _finite(score), feasible=bool(feasible),
                                      components=tuple(map(_finite,components)))
                return self._at(vector, feasible, work, relation_cache)
        except (FloatingPointError, OverflowError):
            raise Diagnostic("E056") from None

    def _at(self, vector, feasible, work, relation_cache=None, *, checked=None):
        scope = {name: vector[idx] for name, idx in self._bindings.items() if isinstance(idx, int)}
        if self.model.task == "calculate":
            value = _value(self._objective(scope, work or AnalysisWork()))
            return Evaluation(_tuple(vector), value if isinstance(value, float) else None, value=value)
        margins, violations, equations, sides = [], [], [], []
        trajectory = None
        if self.system:
            counter = work.rhs if work and work.rhs else RhsBudget()
            captured = {}
            trajectory = self.system.run(scope, self.times, counter, mask=self._system_mask or None, samples=captured)
            scope.update(captured)
            if self.model.task == "simulation":
                return Evaluation(_tuple(vector), None, trajectory=trajectory)
        root = bool(self.model.equations)
        pending = self._relations
        if checked is not None:
            margins, violations = checked
            pending = ()
        elif relation_cache is not None:
            margins, passes, violations = relation_cache.constraints(vector, self._relations, scope)
            feasible = feasible and all(passes)
            pending = ()
        for i, parts in enumerate(pending):
            a, b, (margin, passed, violation) = _relation(parts, scope, work)
            if i < len(self.model.equations):
                sides.append((a, b))
                equations.append(margin)
                root = root and passed
            else:
                margins.append(margin)
                violations.append(violation)
                feasible = feasible and passed
        predictions, residuals, weighted = (), tuple(equations), tuple(equations)
        if self.system and self._responses:
            values = np.asarray(trajectory.values, dtype=np.float64).ravel()[self._system_positions]
        elif self._responses:
            values = np.empty(len(self.observed), dtype=np.float64)
            if self.predictor is not None:
                self.predictor.fill(values, scope, vector, work)
            for r in self._responses:
                if r.formula is None:
                    continue
                frame = {**scope, **r.columns}
                frame.update({name: vector[idx] for name, idx in r.bindings.items()})
                values[r.destinations] = r.formula(frame, work)
        if self._responses:
            if not np.isfinite(values).all():
                raise Diagnostic("E056")
            predictions = _tuple(values)
            errors = values - self._target
            residuals = _tuple(errors)
            if self.model.loss == "python":
                objective = self.predictor.loss(self._target, values, self.scorer.weights)
                weighted = ()
            else:
                transformed, objective = self.scorer.transform(errors)
                weighted = _tuple(transformed)
        elif self._objective:
            objective = _finite(self._objective(scope, work))
        elif equations:
            objective = _finite(np.dot(equations, equations))
        else:
            objective = 0.0  # feasibility only, not an optimization objective
        make_point = self.predictor.measured if self.predictor is not None else Evaluation
        return make_point(parameters=_tuple(vector), objective=objective, residuals=residuals,
                          weighted=weighted, margins=tuple(margins), violations=tuple(violations),
                          feasible=bool(feasible), is_root=bool(root), predictions=predictions,
                          observed=self.observed, weights=self.weights, equation_sides=tuple(sides),
                          trajectory=trajectory, components=tuple(_finite(f(scope, work)) for f in self._components))
