"""Compare default full-data and implicit hybrid CSUH-Sand A fits via the service.

Run serially from source/mathParam with the project Python. Trust is restricted
to the pinned example and worker. Changed scripts must be reviewed separately.
"""
import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "src"))
DATA = APP / "docs/mathParam/examples/constitutive"
BOOK = "6008e90d20bea4e43c2f97080e93cf37e4287c2bb1ca6c7368c6aeb24f6976aa"
SOIL = "fd43fb4412d25a9a52e8a430d9e4481bdaa3d9e07a443a3c49ef408502beab75"
SEEDS = (23, 17, 42, 7, 101, 2026, 321, 20261217)
MODES = ("direct", "hybrid", "local", "population", "baseline")


def verify():
    for name, digest in (("CSUH-Sand.mp", BOOK), ("soil.py", SOIL)):
        if hashlib.sha256((DATA / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected benchmark file {name}")
    return (DATA / "CSUH-Sand.mp").read_text(encoding="utf8")


def case(source, seed, mode, step=5):
    lines = [f"tune seed = {seed}"]
    if mode == "baseline":
        lines.append("tune polish = off")
    elif mode in ("hybrid", "local", "population"):
        lines.append(f"tune fast_fit = {step}")
        if mode != "hybrid":
            lines.append(f"tune fast_refine = {mode}")
    elif mode != "direct":
        raise ValueError(mode)
    return source.replace("tune seed = 23", "\n".join(lines), 1)


def validate_stages(b, mode):
    """Check only work reported by the timed run, including shared full-data evaluations."""
    point = b["point"]
    stages = b.get("fast_fit")
    assert 0 < b["fe"] <= 120000
    if mode == "baseline":
        assert not stages and not b.get("polish")
        return
    if mode == "direct":
        assert not stages
        full, local = b["polish"]["global"], b["polish"]["local"]
        records = [full, local]
    else:
        assert stages["mode"] == mode and stages["step"] == int(b["plan"]["fast_fit"]["step"])
        assert stages["inherited"] and 0 < stages["sampled"]["active"] < 160
        full, local = stages["full"], stages.get("polish")
        records = [stages["sampled"], full]
        if mode == "hybrid":
            assert full["population_size"] > 1 and full["fe"] > full["population_size"]
            assert local is not None
        if local is not None:
            records.append(local)
    assert all(0 < stage["fe"] <= stage["max_fe"] for stage in records)
    assert b["fe"] == sum(stage["fe"] for stage in records)
    assert full["active"] == 160
    if local is not None:
        assert local["active"] == 160 and local["initial"] == full["parameters"]
        assert local["initial_objective"] == full["objective"] >= local["objective"]
    last = local if local is not None else full
    assert point["objective"] == last["objective"] and point["parameters"] == last["parameters"]


def measure(source, seed, mode, output=None):
    from mathparam import _service
    req = dict(version=1, source=source, block=1, base_dir=str(DATA))
    start = perf_counter()
    checked = _service.request(dict(req, action="check"))
    if not checked["ok"]:
        raise RuntimeError(checked.get("diagnostic"))
    result = _service.request(dict(req, action="run", confirm=checked["confirm"]),
                              trust_python=checked["python_digest"])
    elapsed = perf_counter()-start
    if not result["ok"]:
        raise RuntimeError((result["status"], result.get("diagnostic")))
    b, = result["blocks"]
    point = b["point"]
    if (b["plan"]["seed"] != seed or b["active"] != 160 or len(point["predictions"]) != 160
            or not point["feasible"] or b["presentation_issues"] or len(b["figures"]) != 21):
        raise AssertionError((b["plan"], b.get("presentation_issues")))
    validate_stages(b, mode)
    stats = b["prediction_stats"]
    runtime = stats["runtime"]
    backend = b.get("backend", {})
    hist = b.get("optimization_history") or []
    assert all(lo["fe"] <= hi["fe"] for lo, hi in zip(hist, hist[1:]))
    row = dict(seed=seed, mode=mode, seconds=elapsed, fe=b["fe"], loss=point["objective"],
               params=dict(zip(b["parameter_names"], point["parameters"], strict=True)),
               fast_fit=b.get("fast_fit"), polish=b.get("polish"),
               reason=b["reason"], evaluations=stats["evaluations"],
               engine=runtime.get("curve_backend"), startup_s=runtime["startup_seconds"],
               worker_s=runtime["evaluate_seconds"], align_s=stats["sampling_s"],
               loss_s=runtime["loss_seconds"], generations=backend.get("generations"),
               stale=backend.get("final_stale"), stop=backend.get("stop_reason"),
               history=[(p["fe"],p["objective"]) for p in hist])
    if output:
        output.write_text(json.dumps(row, ensure_ascii=False, allow_nan=False), encoding="utf8")
    print(seed, mode, b["fe"], f'{elapsed:.3f}', f'{point["objective"]:.9g}', flush=True)
    return row


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seeds", type=int, nargs="+", default=SEEDS)
    parser.add_argument("--modes", nargs="+", choices=MODES, default=["direct", "hybrid"])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--step", type=int, default=5)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    logging.disable(logging.WARNING)
    source = verify()
    with TemporaryDirectory() as home:
        os.environ.update(LOCALAPPDATA=home, XDG_DATA_HOME=home)
        # Exclude a single warm-up from the paired statistics.
        measure(case(source, 13, "local", args.step), 13, "local")
        for j, seed in enumerate(args.seeds):
            at = j % len(args.modes)
            for mode in args.modes[at:] + args.modes[:at]:
                measure(case(source, seed, mode, args.step), seed, mode,
                        args.out / f"{seed}-{mode}.json")


if __name__ == "__main__":
    main()
