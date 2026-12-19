"""Evaluate bounded arithmetic and A1 references without running spreadsheet text as Python."""
import ast
import math
import operator
import re

from .logging_api import get_logger
from .worksheet import letters

log = get_logger(__name__)
_REF = r"(\$?)([A-Za-z]{1,3})(\$?)([1-9][0-9]{0,6})"
_ADDRESS = re.compile(r"(?<![\w.])"+_REF+r"(?!\w)")
_PY = re.compile(r'=\s*PY\s*\(\s*"([a-zA-Z]\w*)"\s*\)', re.I)
_BINARY = {ast.Add:operator.add, ast.Sub:operator.sub, ast.Mult:operator.mul, ast.Div:operator.truediv,
           ast.Mod:operator.mod, ast.Pow:math.pow, ast.Gt:operator.gt, ast.Lt:operator.lt, ast.GtE:operator.ge,
           ast.LtE:operator.le, ast.Eq:operator.eq, ast.NotEq:operator.ne}
_MATH = {fn.upper():getattr(math,fn) for fn in ("sin","cos","tan","sqrt","exp","log","log10","floor","ceil")}
_MATH.update(ABS=abs, LN=math.log, POWER=math.pow)


def column(name):
    result = 0
    for ch in name.upper():
        result = 26 * result + ord(ch) - 64
    return result-1


def shift(text, rows=0, insert=None):
    """Move unanchored rows on fill. Structural column insertion also moves absolute references."""
    def adjust(m):
        anchor, name, fixed, num = m.groups()
        j = column(name)
        if insert is not None and j >= insert:
            j += 1
        return anchor+letters(j)+fixed+str(int(num)+(0 if fixed else rows))
    if not str(text).startswith("="):
        return text
    return re.sub(r'"[^"]*"|'+_ADDRESS.pattern, lambda m: m[0] if m[0][0]=='"' else adjust(m),text)


def python_cells(rows):
    for i,row in enumerate(rows[4:],4):
        for j,value in enumerate(row):
            m = _PY.fullmatch(str(value).strip())
            if m:
                yield i,j,m[1]


def number(value):
    if value in ("",None):
        return 0.
    x = float(value)
    if not math.isfinite(x):
        raise ValueError("nonfinite")
    return x


def calculate(rows, params, name, python=None):
    """Resolve cell dependencies once. A cycle aborts this calculation without committing partial values."""
    memo, path = {}, set()
    dimensions = len(rows),len(rows[0])
    def value(i,j):
        if not (0 <= i < dimensions[0] and 0 <= j < dimensions[1]):
            raise ValueError("#REF!")
        if (i,j) in memo:
            return memo[i,j]
        if (i,j) in path or len(path) > 100:
            raise ValueError("#CYCLE!")
        raw = str(rows[i][j]).strip()
        if i<4 or not raw.startswith("="):
            try:
                return number(raw)
            except ValueError:
                return raw
        path.add((i,j))
        try:
            code = _PY.fullmatch(raw)
            if code:
                v = python[code[1]][i-4]
            else:
                if len(raw)>2048:
                    raise ValueError("#SIZE!")
                src = raw[1:].strip().replace("$","").replace("^","**").replace("<>","!=")
                src = re.sub(r"(?<![=<>!])=(?!=)", "==", src)
                src = re.sub(r"(?<!\w)([A-Za-z]{1,3}\d+):([A-Za-z]{1,3}\d+)(?!\w)", r"RANGE(\1,\2)",src)
                tree = ast.parse(src,mode="eval")
                if sum(1 for _ in ast.walk(tree))>320:
                    raise ValueError("#SIZE!")
                v = expr(tree.body)
            memo[i,j] = number(v)
            return memo[i,j]
        except (ArithmeticError, ValueError, TypeError, SyntaxError, LookupError, RecursionError) as exc:
            raise ValueError(f"{letters(j)}{i+1} {str(exc)[:70]}") from None
        finally:
            path.remove((i,j))

    def addr(node):
        a = _ADDRESS.fullmatch(node.id) if isinstance(node,ast.Name) else None
        if not a:
            raise ValueError("#REF!")
        return int(a[4])-1,column(a[2])

    def expr(node):
        if isinstance(node,ast.Constant) and type(node.value) in (int,float,str):
            return node.value if isinstance(node.value,str) else number(node.value)
        if isinstance(node,ast.Name):
            if node.id.upper()=="TABLE_NAME":
                return name
            if _ADDRESS.fullmatch(node.id):
                return value(*addr(node))
            if node.id.lower()=="pi":
                return math.pi
            return params[node.id]
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.USub,ast.UAdd)):
            return number(expr(node.operand))*(-1 if isinstance(node.op,ast.USub) else 1)
        if isinstance(node,ast.BinOp) and type(node.op) in _BINARY:
            return _BINARY[type(node.op)](number(expr(node.left)),number(expr(node.right)))
        if isinstance(node,ast.Compare) and len(node.ops)==1 and type(node.ops[0]) in _BINARY:
            return _BINARY[type(node.ops[0])](expr(node.left),expr(node.comparators[0]))
        if not isinstance(node,ast.Call) or not isinstance(node.func,ast.Name) or node.keywords:
            raise ValueError("#NAME?")
        fn, args = node.func.id.upper(), node.args
        if fn=="IF" and len(args)==3:
            return expr(args[1 if expr(args[0]) else 2])
        if fn=="PARAM" and len(args)==1:
            return params[expr(args[0])]
        if fn=="CONTAINS" and len(args)==2:
            return str(expr(args[1])).casefold() in str(expr(args[0])).casefold()
        if fn=="RANGE" and len(args)==2:
            i,j = addr(args[0])
            k,l = addr(args[1])
            if i>k or j>l or (k-i+1)*(l-j+1)>1000000 or k>=dimensions[0] or l>=dimensions[1]:
                raise ValueError("#REF!")
            return [value(r,c) for r in range(i,k+1) for c in range(j,l+1) if rows[r][c] not in ("",None)]
        nums = []
        for arg in args:
            x = expr(arg)
            nums.extend(map(number,x if isinstance(x,list) else [x]))
        if fn in ("SUM","COUNT","AVERAGE","MEAN","MIN","MAX"):
            return {"SUM":math.fsum,"COUNT":len,"MEAN":lambda v:math.fsum(v)/len(v),
                    "AVERAGE":lambda v:math.fsum(v)/len(v),"MIN":min,"MAX":max}[fn](nums)
        if fn=="ROUND" and len(nums) in (1,2):
            return round(nums[0],int(nums[1]) if len(nums)>1 else 0)
        return _MATH[fn](*nums)

    result = [list(row) for row in rows]
    for i,row in enumerate(rows[4:],4):
        for j,raw in enumerate(row):
            if str(raw).strip().startswith("="):
                result[i][j]=str(value(i,j))
    log.debug("workbook formulas calculated cells=%d",len(memo))
    return result
