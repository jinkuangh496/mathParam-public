"""Headless UTF-8 requests. A document or one JSON Lines frame gives one response."""
import argparse
import json
import logging
import re
from pathlib import Path
import sys
from threading import Event
from time import perf_counter

from .logging_api import get_logger
from .model import Diagnostic
from .sdk import VERSION, rejection, request

log = get_logger(__name__)
_MAX_JSON = 12_100_000


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Diagnostic("E052", detail="arguments")


def _args(argv):
    argv = list(argv)
    if argv and not argv[0].startswith("-"):
        argv.insert(0, "--run")
    if (len(argv)>2 and argv[0] in ("--run","--check") and re.fullmatch(r"\[[0-9]+\]",argv[2])):
        argv[1:3] = [argv[1]+argv[2]]
    flags = [arg.split("=", 1)[0] for arg in argv if arg.startswith("--")]
    if len(set(flags)) != len(flags):
        raise Diagnostic("E052", detail="duplicate_option")
    if "--calculate" in argv:
        index = argv.index("--calculate")
        if index+1 < len(argv) and argv[index+1].startswith("-") and not argv[index+1].startswith("--"):
            argv[index:index+2] = ["--calculate=" + argv[index+1]]
    p = _Parser(add_help=False, allow_abbrev=False)
    command = p.add_mutually_exclusive_group(required=True)
    for name in ("--check", "--run", "--json", "--calculate", "--experiment", "--group-fit"):
        command.add_argument(name)
    p.add_argument("--confirm")
    p.add_argument("--trust-python")
    p.add_argument("--probe", choices=("once", "step"))
    p.add_argument("--trial-at", type=_decode_point)
    p.add_argument("--method")
    p.add_argument("--max-fe", type=int)
    p.add_argument("--max-rhs", type=int)
    p.add_argument("--max-analysis", type=int)
    p.add_argument("--seed", type=int)
    p.add_argument("--block", type=int)
    p.add_argument("--missing", choices=("error", "drop_row", "mask_response"))
    p.add_argument("--trace", action="store_true", default=None)
    p.add_argument("--output")
    return p.parse_args(argv)


def _decode_point(value):
    try:
        point = json.loads(value, parse_constant=_nonfinite)
        if type(point) is list:
            return point
    except (ValueError, RecursionError):
        pass
    raise Diagnostic("E052", detail="trial_at")


def _unique(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise Diagnostic("E052", detail="duplicate_key")
        data[key] = value
    return data


def _nonfinite(value):
    raise Diagnostic("E052", detail="nonfinite")


def _json_request(path):
    if path == "-":
        raw = sys.stdin.buffer.read(_MAX_JSON + 1)
    else:
        from .documents import _local, _read
        raw = _read(_local(path, {".json"}))
    return _decode(raw)


def _decode(raw):
    if len(raw) > _MAX_JSON:
        raise Diagnostic("E053")
    try:
        from .documents import _finite_decimal
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique,
                          parse_float=_finite_decimal, parse_constant=_nonfinite)
    except (ValueError, RecursionError):
        raise Diagnostic("E052", detail="json") from None


def _payload(args):
    options = {key: getattr(args, key) for key in ("max_fe", "max_rhs", "max_analysis", "confirm", "method",
                                                   "block", "seed", "missing", "trace", "probe", "trial_at")
               if getattr(args, key) is not None}
    if args.json is not None or args.experiment is not None or args.group_fit is not None:
        if options:
            raise Diagnostic("E052", detail="json_options")
        return _json_request(next(arg for arg in (args.json, args.experiment, args.group_fit) if arg is not None))
    if args.calculate is not None:
        return dict(version=VERSION, action="run", mode="expression", source=args.calculate, **options)
    from .documents import read_document
    name = args.check if args.check is not None else args.run
    match = re.fullmatch(r"(.+\.(?:mp|mparam|mpbook))\[([^\]]*)\]", name, re.I)
    if match:
        name, token = match.groups()
        if not re.fullmatch(r"[0-9]{1,5}", token) or not 1 <= int(token) <= 4096:
            raise Diagnostic("E060")
        if "block" in options and options["block"] != int(token):
            raise Diagnostic("E052", detail="block_conflict")
        options["block"] = int(token)
        log.info("file question selected index=%d", int(token))
    doc = read_document(name)
    if doc.mode == "script" and any(k in doc.source.lower() for k in ("tablefile", "文件表", "predict", "预测入口", "save", "保存")):
        options["base_dir"] = str(Path(name).absolute().parent)
    return dict(version=VERSION, action="check" if args.check is not None else "run",
                mode=doc.mode, source=doc.source, **options)


def encode_result(result):
    return (json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode("utf-8")


def _exit_code(result):
    if result["ok"]:
        return 0
    if result["status"] == "cancelled":
        return 130
    if result["status"] == "rejected" or result.get("action") == "check":
        return 2
    return 1


def _stream(incoming, outgoing, cancel):
    """Bound each frame independently. A bad request cannot consume the next line."""
    from .toolbox_profile import disabled_toolboxes
    count = 0
    rc = 0
    log.info("jsonl opened protocol=%s", VERSION)
    try:
        while not cancel.is_set():
            raw = incoming.readline(_MAX_JSON + 3)
            if not raw:
                break
            count += 1
            started = perf_counter()
            try:
                if len(raw) >= _MAX_JSON + 3:
                    while raw and not raw.endswith(b"\n"):
                        raw = incoming.readline(65536)
                    raise Diagnostic("E053")
                payload = _decode(raw.removesuffix(b"\n").removesuffix(b"\r"))
                result = request(payload, cancel=cancel, disabled_toolboxes=disabled_toolboxes())
            except Diagnostic as exc:
                result = rejection(exc)
            except Exception:
                log.exception("jsonl request failed frame=%d", count)
                result = rejection(Diagnostic("E057"))
                result["status"] = "failed"
            outgoing.write(encode_result(result))
            outgoing.flush()
            code = _exit_code(result)
            log.info("jsonl frame=%d status=%s fe=%d elapsed=%.6f",count,result["status"],
                     result["fe"],perf_counter()-started)
            if code == 130:
                return 130
            rc = max(rc, code)
        return 130 if cancel.is_set() else rc
    except OSError:
        log.exception("jsonl pipe disconnected")
        return 1
    finally:
        log.info("jsonl closed requests=%d", count)


def main(argv=None):
    import signal
    started = perf_counter()
    if not (getattr(sys, "frozen", False) or "__compiled__" in globals()):
        logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                            format="%(asctime)s %(levelname)s %(name)s %(message)s")
    argv = sys.argv[1:] if argv is None else argv
    from .sdk import _denied
    issue = _denied()
    if issue:
        log.warning("command denied: VIP required")
        sys.stdout.buffer.write(encode_result(rejection(issue)))
        return 2
    if argv in (["--help"], ["-h"]):
        from .strategy import METHODS
        sys.stdout.buffer.write(encode_result(dict(methods=["auto",*sorted(METHODS)],
            version=VERSION, commands=["--check FILE.mp", "--run FILE.mp", "FILE.mp[3]",
                                       "--run FILE.mp[3]", "--calculate EXPR",
                                       "--json FILE.json", "--json -", "--jsonl -", "--experiment FILE.json", "--experiment -",
                                       "--group-fit FILE.json", "--group-fit -"],
            options=["--confirm", "--method", "--max-fe", "--max-rhs", "--max-analysis",
                     "--block", "--seed", "--missing", "--trace", "--output",
                     "--trust-python", "--probe", "--trial-at"])))
        return 0
    cancel = Event()
    previous = signal.signal(signal.SIGINT, lambda *_: cancel.set())
    log.info("cli start protocol=%s", VERSION)
    result = None
    try:
        if argv == ["--jsonl", "-"]:
            return _stream(sys.stdin.buffer,sys.stdout.buffer,cancel)
        args = _args(argv)
        if args.output and (Path(args.output).suffix.lower() != ".json" or Path(args.output).exists()):
            raise Diagnostic("E054", detail="output")
        from .toolbox_profile import disabled_toolboxes
        handler = request
        if args.experiment is not None:
            from .sdk import experiment
            handler = experiment
        elif args.group_fit is not None:
            from .sdk import group_fit
            handler = group_fit
        host = {}
        if args.trust_python is not None:
            if handler is not request:
                raise Diagnostic("E052", detail="trust_python")
            host["trust_python"] = args.trust_python
        payload = _payload(args)
        if args.run is not None and "base_dir" in payload:
            host["output_dir"] = payload["base_dir"]
            host["allow_absolute_output"] = True
        result = handler(payload, cancel=cancel, disabled_toolboxes=disabled_toolboxes(), **host)
        if args.output:
            from .documents import atomic_write
            atomic_write(args.output, encode_result(result))
    except (Diagnostic, OSError, ValueError) as exc:
        issue = exc if isinstance(exc, Diagnostic) else Diagnostic("E054")
        log.warning("cli rejected code=%s", issue.code, exc_info=not isinstance(exc, Diagnostic))
        if result is None:
            result = rejection(issue)
        else:
            # A failed write doesn't undo a completed numerical run.
            result.update(ok=False, status="rejected", diagnostic=issue.as_dict())
    except Exception:
        log.exception("command processing failure")
        result = rejection(Diagnostic("E057"))
        result["status"] = "failed"
    finally:
        signal.signal(signal.SIGINT, previous)
    sys.stdout.buffer.write(encode_result(result))
    code = _exit_code(result)
    log.info("cli end exit=%d fe=%d elapsed=%.6f", code, result["fe"], perf_counter() - started)
    return code
