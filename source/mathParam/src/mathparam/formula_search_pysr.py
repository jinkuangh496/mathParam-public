"""Translate the supported PySR equation subset to mathParam expressions."""

from __future__ import annotations

import ast
from math import isfinite

from .formula_search_features import UNARY_FUNCTIONS


_BINARY = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Pow: "^"}
_NAMED_BINARY = {"plus": "+", "sub": "-", "mult": "*", "div": "/", "pow": "^"}
_FUNCTIONS = {name: label for name, (label, _) in UNARY_FUNCTIONS.items()}
_FUNCTIONS.update(
    log="log", log10="log10", tan="tan", sinh="sinh", cosh="cosh",
    asin="asin", arcsin="asin",
    acos="acos", arccos="acos",
    atan="atan", arctan="atan",
)
MAX_EXTERNAL_EQUATION_LENGTH = 8192


def _binary(operator, left, right):
    if operator in {"+", "*"} and right < left:
        left, right = right, left
    return f"({left}{operator}{right})"


def _literal(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        if isfinite(node.value):
            return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _literal(node.operand)
        if value is not None:
            return -value if isinstance(node.op, ast.USub) else value
    return None


def _render(node, variables, parameters=None, *, structural=False):
    literal = _literal(node)
    if literal is not None:
        value = float(literal)
        # Keep integer powers fixed, including signed exponents and 2.0 from
        # external engines. A continuous exponent can invalidate negative bases.
        if structural and value.is_integer():
            if abs(value) <= 2 ** 53:
                literal = int(literal)
        elif literal == value:
            literal = value
            if parameters is not None:
                name = f"p{len(parameters) + 1}"
                parameters[name] = value
                return name
        text = repr(literal)
        return f"({text})" if text.startswith("-") else text
    if isinstance(node, ast.Name):
        if node.id in variables:
            return variables[node.id]
        if node.id in {"pi", "E"}:
            return {"pi": "pi", "E": "exp(1)"}[node.id]
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        operator, args = _BINARY[type(node.op)], (node.left, node.right)
        # Integer arithmetic in a fixed exponent also defines the structure.
        fixed = structural and all(
            isinstance(item, (ast.BinOp, ast.UnaryOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.unaryop))
            or isinstance(item, ast.Constant) and type(item.value) is int
            for item in ast.walk(node)
        )
        return _render_binary(operator, args, variables, parameters, structural=fixed)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _render(node.operand, variables, parameters)
        return f"(-{value})" if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
        name = node.func.id.lower()
        if len(node.args) == 1 and name in {*_FUNCTIONS, "square", "cube", "inv", "neg"}:
            if name in _FUNCTIONS:
                value = _render(node.args[0], variables, parameters)
                return f"{_FUNCTIONS[name]}({value})"
            if name in {"square", "cube"}:
                exponent = ast.Constant(value=2 if name == "square" else 3)
                return _render_binary("^", (node.args[0], exponent), variables, parameters)
            if name == "inv":
                return _render_binary("/", (ast.Constant(value=1), node.args[0]), variables, parameters)
            return _render(ast.UnaryOp(op=ast.USub(), operand=node.args[0]), variables, parameters)
        if len(node.args) == 2 and name in _NAMED_BINARY:
            return _render_binary(_NAMED_BINARY[name], node.args, variables, parameters)
    raise ValueError("unsupported PySR expression")


def _render_binary(operator, args, variables, parameters, *, structural=False):
    left = _render(args[0], variables, parameters, structural=structural)
    right = _render(args[1], variables, parameters, structural=structural or operator == "^")
    if parameters is None:
        return _binary(operator, left, right)
    return f"({left}{operator}{right})"


def _equation(record, variables, *, parameterized):
    """Read one equation row without evaluating or sympifying external text."""
    for key in ("sympy_format", "equation"):
        value = record.get(key)
        if value is None:
            continue
        source = str(value).strip()
        if not source or len(source) > MAX_EXTERNAL_EQUATION_LENGTH:
            continue
        try:
            tree = ast.parse(source.replace("^", "**"), mode="eval")
            expanded = _render(tree.body, variables)
            parameters = {}
            symbolic = _render(tree.body, variables, parameters) if parameterized else expanded
            return symbolic, expanded, parameters
        except (SyntaxError, ValueError, OverflowError, RecursionError):
            continue
    raise ValueError("unsupported PySR equation")


def pysr_expression(record, variables):
    return _equation(record, variables, parameterized=False)[1]


def pysr_parameterized_expression(record, variables):
    """Return symbolic DSL, value-expanded DSL, and ordered initial values."""
    return _equation(record, variables, parameterized=True)
