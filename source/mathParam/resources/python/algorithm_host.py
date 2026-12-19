"""mathParam's separate Python entry. Invoked only by the explicit Python run action."""
import hashlib
import json
import math
from numbers import Integral, Real
from pathlib import Path
import runpy
import sys
import traceback


def _vector(values):
    if isinstance(values, (str, bytes, bytearray, dict, set, frozenset)):
        raise TypeError("Expected an ordered vector")
    point = []
    for value in values:
        # Never let float() silently discard a complex component, coerce a
        # truth value or turn a nonzero number into zero.
        if isinstance(value, bool) or not isinstance(value, Real):
            raise TypeError("Expected real coordinates")
        if isinstance(value, Integral) and abs(int(value)) > 2**53:
            raise ValueError("Integer outside the exact coordinate range")
        number = float(value)
        if not math.isfinite(number) or (not number and value != 0):
            raise ValueError("Expected finite coordinates within binary64 range")
        point.append(number)
    if not point:
        raise TypeError("Expected real coordinates")
    return point


def _success(value):
    if type(value) is bool:
        return value
    # Users need not import NumPy to write an ordinary optimizer.
    numpy = sys.modules.get("numpy")
    if numpy is not None and type(value) is numpy.bool_:
        return bool(value)
    raise TypeError("Expected a Boolean success flag")


def _send(stream, obj):
    stream.write((json.dumps(obj, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii"))
    stream.flush()


class Objective:
    """A minimization cost; batch returns costs in input order and charges every point."""

    def __init__(self, config, reader, writer):
        self._reader = reader
        self._writer = writer
        self.names = tuple(config["names"])
        self.task = config["task"]
        self.fe = 0
        self.best_x = None
        self.best_cost = math.inf

    def _evaluate(self, points):
        _send(self._writer, {"points": points})
        response = self._reader.readline()
        if not response:
            raise EOFError("The host ended this run")
        costs = json.loads(response)
        for i, (x, cost) in enumerate(zip(points, costs, strict=True)):
            self.fe += 1
            if cost is None:
                # Present the worst finite cost to the optimizer, never a
                # false incumbent before its first successful evaluation.
                costs[i] = sys.float_info.max
                continue
            if cost < self.best_cost:
                self.best_cost = cost
                self.best_x = tuple(x)
        return costs

    def __call__(self, point):
        return self._evaluate([_vector(point)])[0]

    def batch(self, points):
        output = []
        rows = []
        # Cap each frame independently of the total number of candidates.
        chunk = max(1, min(256, 4096 // len(self.names)))
        for point in points:
            rows.append(_vector(point))
            if len(rows) == chunk:
                output.extend(self._evaluate(rows))
                rows.clear()
        if rows:
            output.extend(self._evaluate(rows))
        return output


def main():
    script = Path(sys.argv[1])
    stream = sys.stdin.buffer
    config = json.loads(stream.readline())
    if hashlib.sha256(script.read_bytes()).hexdigest() != config["sha256"]:
        raise RuntimeError("The script has changed")
    sys.argv = [str(script)]
    if config["mode"] == "script":
        runpy.run_path(str(script), run_name="__main__")
        return
    writer = sys.stdout.buffer
    sys.stdout = sys.stderr
    objective = Objective(config, stream, writer)
    namespace = runpy.run_path(str(script), run_name="__mathparam_algorithm__")
    optimize = namespace.get("optimize")
    if not callable(optimize):
        raise TypeError("Define optimize(objective, *, x0, bounds, max_fe, seed)")
    value = optimize(objective, x0=config["x0"], bounds=[tuple(b) for b in config["bounds"]],
                     max_fe=config["max_fe"], seed=config["seed"])
    success = True
    if hasattr(value, "x") and hasattr(value, "success"):
        success = _success(value.success)
        value = value.x
    _send(writer, {"done": None if value is None else _vector(value), "success": success})


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc(file=sys.stderr)
        sys.exit(1)
