"""Translate a small, read-only subset of Python into debugger data, never code."""
import ast
from functools import lru_cache
import math


_OPS = {
    ast.And: "and", ast.Or: "or", ast.Not: "not", ast.UAdd: "pos", ast.USub: "neg",
    ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "//", ast.Mod: "%",
    ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=",
}


def _tree(node):
    if isinstance(node, ast.Name) and not node.id.startswith("__"):
        return ("name", node.id)
    if isinstance(node, ast.Constant):
        value = node.value
        if (value is None or type(value) in (bool, str)
                or type(value) is int and value.bit_length() <= 256
                or type(value) is float and math.isfinite(value)):
            return ("literal", value)
    if isinstance(node, ast.Compare):
        operands = [_tree(n) for n in (node.left, *node.comparators)]
        pairs = [(_OPS[type(op)], operands[i], operands[i+1]) for i, op in enumerate(node.ops)]
        return pairs[0] if len(pairs) == 1 else ("and", *pairs)
    if isinstance(node, ast.BoolOp):
        return (_OPS[type(node.op)], *map(_tree, node.values))
    if isinstance(node, ast.UnaryOp):
        return (_OPS[type(node.op)], _tree(node.operand))
    if isinstance(node, ast.BinOp):
        return (_OPS[type(node.op)], _tree(node.left), _tree(node.right))
    raise ValueError("unsupported breakpoint condition")


@lru_cache(maxsize=128)
def parse_condition(text: str):
    """A bare positive integer means an exact one-based visit, across all tables."""
    if not text or len(text) > 256 or "\n" in text or "\r" in text:
        raise ValueError("invalid breakpoint condition")
    text = text.strip()
    if text.isdecimal():
        count = int(text)
        if not 1 <= count <= 2**63-1:
            raise ValueError("invalid breakpoint count")
        return ("==", ("name", "hit"), ("literal", count))
    try:
        root = ast.parse(text, mode="eval").body
        nodes = list(ast.walk(root))
        if len(nodes) <= 96 and any(isinstance(n, ast.Name) for n in nodes):
            return _tree(root)
    except (SyntaxError, KeyError, RecursionError, ValueError):
        pass
    raise ValueError("invalid breakpoint condition")
