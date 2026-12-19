"""Bounded symbolic feature construction for mathParam formula search."""
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property, reduce
from itertools import combinations, product

import numpy as np


ALGEBRA_OPERATORS = ("+", "-", "*", "power")
DEFAULT_OPERATORS = (
    *ALGEBRA_OPERATORS, "/", "abs", "sqrt", "log", "exp", "sin", "cos",
    "tanh", "reciprocal", "logistic",
)

UNARY_FUNCTIONS = {
    "abs": ("abs", np.abs),
    "sqrt": ("sqrt", np.sqrt),
    "log": ("log", np.log),
    "exp": ("exp", np.exp),
    "sin": ("sin", np.sin),
    "cos": ("cos", np.cos),
    "tanh": ("tanh", np.tanh),
}
_BINARY = {"*": np.multiply, "/": np.divide, "+": np.add, "-": np.subtract}
_COMMUTATIVE = {"+", "*"}


@dataclass(frozen=True)
class Term:
    """One expression in the original independent variables."""

    operator: str
    children: tuple["Term", ...] = ()
    argument: int = 0

    @cached_property
    def _hash(self):
        return hash((self.operator, self.children, self.argument))

    def __hash__(self):
        return self._hash

    @cached_property
    def complexity(self):
        return max(1, len(self.children) - 1) + sum(child.complexity for child in self.children)

    @cached_property
    def key(self):
        return self.operator, self.argument, tuple(child.key for child in self.children)

    @cached_property
    def operators(self):
        if self.operator == "variable":
            return frozenset()
        operator = {"integer_power": "power", "inverse": "reciprocal"}.get(self.operator, self.operator)
        return frozenset({operator}).union(*(child.operators for child in self.children))

    @cached_property
    def variables(self):
        if self.operator == "variable":
            return frozenset({self.argument})
        return frozenset().union(*(child.variables for child in self.children))

    def render(self, names):
        if self.operator == "variable":
            return names[self.argument]
        children = tuple(child.render(names) for child in self.children)
        if self.operator == "integer_power":
            return f"({children[0]})^{self.argument}"
        if self.operator == "inverse":
            return f"(1/{children[0]})"
        if self.operator in _BINARY:
            return "(" + self.operator.join(children) + ")"
        return f"{UNARY_FUNCTIONS[self.operator][0]}({children[0]})"

    def apply(self, columns):
        if self.operator == "integer_power":
            return np.power(columns[0], self.argument)
        if self.operator == "inverse":
            return np.reciprocal(columns[0])
        if self.operator in _BINARY:
            return reduce(_BINARY[self.operator], columns)
        return UNARY_FUNCTIONS[self.operator][1](columns[0])

    def evaluate(self, inputs):
        if self.operator == "variable":
            return inputs[:, self.argument]
        return self.apply(tuple(child.evaluate(inputs) for child in self.children))


def _binary(operator, left, right):
    if operator in _COMMUTATIVE:
        children = (*(left.children if left.operator == operator else (left,)),
                    *(right.children if right.operator == operator else (right,)))
        return Term(operator, tuple(sorted(children, key=lambda term: term.key)))
    return Term(operator, (left, right))


def standardize(values):
    """Center and scale without first squaring raw, potentially large values."""
    if not np.isfinite(values).all():
        return None
    magnitude = float(np.max(np.abs(values)))
    if not magnitude:
        return None
    scaled = values / magnitude
    center = float(np.mean(scaled))
    delta = scaled - center
    spread = float(np.linalg.norm(delta) / np.sqrt(len(delta)))
    if spread <= 8 * np.finfo(float).eps:
        return None
    return delta / spread, magnitude, center, spread


def discover_features(inputs, target, operators, limit, max_term_complexity, stop):
    """Grow bounded unary/binary trees and rank their distinct columns."""
    variables = tuple(Term("variable", argument=index) for index in range(inputs.shape[1]))
    centered = target - target.mean()
    raw, columns, scores, seen = {}, {}, {}, set()

    def add(term):
        if term in seen or term.complexity > max_term_complexity:
            return
        seen.add(term)
        if term.operator == "variable":
            values = inputs[:, term.argument]
        else:
            values = term.apply(tuple(raw[child] for child in term.children))
        transformed = standardize(values)
        if transformed is not None:
            raw[term] = values
            columns[term] = column = transformed[0]
            scores[term] = abs(float(centered @ column))

    unary = tuple(op for op in UNARY_FUNCTIONS if op in operators)
    arithmetic = tuple(op for op in ("*", "+", "-") if op in operators)
    if "/" in operators:
        arithmetic += ("/",)

    def transforms(term, degrees):
        for op in unary:
            if term.operator == op and op == "abs":
                continue
            add(Term(op, (term,)))
        if "power" in operators and term.operator != "integer_power":
            for degree in degrees:
                add(Term("integer_power", (term,), degree))
        if "reciprocal" in operators and term.operator != "inverse":
            add(Term("inverse", (term,)))

    def cross(left, right):
        for op in arithmetic:
            if left != right or op == "*" and "power" not in operators:
                add(_binary(op, left, right))
                if op in {"/", "-"}:
                    add(_binary(op, right, left))

    def rank(terms):
        return sorted(terms, key=lambda term: (-scores[term], term.complexity))

    for variable in variables:
        if stop():
            return variables, (), {}
        add(variable)
        if variable in raw:
            transforms(variable, (2, 3, 4, 5, 6))
    primitive = tuple(raw)
    per_column = defaultdict(float)
    for term in primitive:
        index, = term.variables
        per_column[index] = max(per_column[index], scores[term])
    active = tuple(sorted((term for term in variables if term in raw),
                          key=lambda term: -per_column[term.argument])[:20])

    for left, right in combinations(sorted(active, key=lambda term: term.argument), 2):
        if stop():
            return variables, (), {}
        cross(left, right)
    pairs = tuple(term for term in raw if len(term.variables) == 2)
    for term in rank(pairs)[:min(80, limit // 3)]:
        if stop():
            return variables, (), {}
        transforms(term, (2, 3))
    simple = set(raw)
    anchors = tuple(dict.fromkeys((*active, *rank(primitive)[:min(32, limit // 6)])))
    for left, right in combinations(anchors, 2):
        if stop():
            return variables, (), {}
        cross(left, right)
    if "*" in arithmetic and "power" not in operators:
        for term in anchors:
            cross(term, term)

    for term in primitive:
        if stop():
            return variables, (), {}
        if term.operator != "variable":
            transforms(term, (2, 3))
    anchor_set = set(anchors)
    compounds = rank(term for term in raw if term not in anchor_set)
    for term, anchor in product(compounds[:min(64, limit // 5)], anchors[:16]):
        if stop():
            return variables, (), {}
        cross(term, anchor)
    for left, right in combinations(rank(pairs)[:min(18, limit // 8)], 2):
        if stop():
            return variables, (), {}
        cross(left, right)
    for term in rank(term for term in raw if 3 <= term.complexity < max_term_complexity)[:96]:
        if stop():
            return variables, (), {}
        transforms(term, (2,))

    indexes = np.linspace(0, len(target) - 1, min(24, len(target)), dtype=np.intp)
    signatures = defaultdict(list)
    distinct = []
    for term in sorted(columns, key=lambda item: item.complexity):
        if stop():
            return variables, (), {}
        column = columns[term]
        sample = column[indexes]
        informative = sample[np.abs(sample) > 1e-7]
        sign = np.copysign(1., informative[0]) if len(informative) else 1.
        rounded = (sign * sample).round(8)
        rounded[rounded == 0.] = 0.
        signature = rounded.tobytes()
        if any(abs(columns[item] @ column) >= len(target) * (1 - 1e-12)
               for item in signatures[signature]):
            continue
        signatures[signature].append(term)
        distinct.append(term)
    primitive = set(primitive)
    retained = dict.fromkeys((
        *rank(distinct)[:limit],
        *rank(term for term in distinct if term in simple)[:max(256, limit // 2)],
        *(term for term in distinct if term in primitive),
    ))
    shape_inputs = tuple(dict.fromkeys((*active, *rank(pairs)[:16], *rank(distinct)[:16])))
    return variables, shape_inputs, {term: columns[term] for term in retained}
