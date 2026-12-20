"""EXP-003: measured lossless state transformations using the real CSM runtime.

File-backed measurements include fsync but immediately read newly written files.
They are warm-page-cache observations, not a physical SSD benchmark.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from functools import partial
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import statistics
import struct
import sys
import tempfile
import time
import zlib

# Permit both `python experiments/exp003.py` and module import from the repository.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from csm.registry import StateKey
from csm.tiered import TieredStore

MODES = ("ram", "file_raw", "file_zlib", "recipe")
SHAPES = ("periodic", "entropy")
SIZES = (256 * 1024, 1024 * 1024)
REPEATS = 12
ORDER_SEED = 20261220


@dataclass(frozen=True)
class RecipeSpec:
    size: int
    shape: str
    work_items: int
    seed: int


def materialize(spec: RecipeSpec) -> bytes:
    """A deterministic sort/reduction followed by output materialization.

    The recipe retains only four scalar parameters, never the original payload.
    Larger work_items models a costlier upstream computation, not a sleep delay.
    """
    if spec.shape not in SHAPES or spec.size <= 0 or spec.work_items <= 0:
        raise ValueError("invalid recipe specification")
    rng = random.Random(spec.seed)
    signals = sorted(rng.getrandbits(24) for _ in range(spec.work_items))
    reduced = sum((index + 1) * value for index, value in enumerate(signals)) % (1 << 64)
    if spec.shape == "periodic":
        word = struct.pack("<Q", reduced)
        return (word * ((spec.size + len(word) - 1) // len(word)))[:spec.size]
    return random.Random(reduced).randbytes(spec.size)


def filesystem_type(path: Path) -> str:
    """Best-effort Linux mount type; never infer a physical storage device."""
    source = Path("/proc/self/mountinfo")
    if not source.exists():
        return "unknown"
    chosen = (0, "unknown")
    for line in source.read_text().splitlines():
        left, separator, right = line.partition(" - ")
        fields = left.split()
        if not separator or len(fields) < 5:
            continue
        mount = fields[4].replace("\\040", " ")
        if (str(path) == mount or str(path).startswith(mount.rstrip("/") + "/")) and len(mount) > chosen[0]:
            chosen = (len(mount), right.split()[0])
    return chosen[1]


def percentile(values, fraction):
    """Nearest-rank descriptive quantile (12 observations make p95 coarse)."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)]


def one_sample(root, spec, mode, repetition):
    if mode not in MODES:
        raise ValueError("unknown mode")
    build_start = time.perf_counter_ns()
    data = materialize(spec)
    initial_compute_ns = time.perf_counter_ns() - build_start
    expected_digest = hashlib.sha256(data).hexdigest()
    key = StateKey("exp003", f"{spec.shape}-{spec.size}", "recipe-v1", ("sort-reduce-v1",))
    contract = {"tenant": key.tenant, "dependencies": key.dependencies, "now": 0.0}
    # Only immutable recipe parameters are captured. The initial payload is
    # deleted before transition and restoration measurements.
    recipe = partial(materialize, spec)
    with TieredStore(root, max_ram_bytes=spec.size,
                     max_file_bytes=2 * spec.size + 4096) as store:
        store.register(key, data, recipe=recipe)
        del data
        start = time.perf_counter_ns()
        if mode.startswith("file_"):
            store.demote(key, codec=mode.removeprefix("file_"), **contract)
        elif mode == "recipe":
            store.drop_to_recipe(key, **contract)
        transition_ns = time.perf_counter_ns() - start
        before = store.describe(key, tenant=key.tenant)
        start = time.perf_counter_ns()
        lease = store.acquire(key, **contract)
        restore_ns = time.perf_counter_ns() - start
        with lease as restored:
            # Independent output check outside the timed restore; acquire's
            # own integrity verification remains inside measured restore time.
            verified = (len(restored) == spec.size
                        and hashlib.sha256(restored).hexdigest() == expected_digest)
        del restored
        after = store.stats()
        if not verified or after["active_leases"] != 0 or after["ram_bytes"] != spec.size:
            raise AssertionError("state restoration invariant failed")
        if mode == "recipe" and (before["ram_bytes"] or before["file_bytes"]):
            raise AssertionError("recipe tier retained a materialized payload")
        return {"spec": asdict(spec), "mode": mode, "repetition": repetition,
                "initial_compute_ns": initial_compute_ns,
                "transition_ns": transition_ns, "restore_ns": restore_ns,
                "round_trip_ns": transition_ns + restore_ns,
                "stored_payload_bytes": before["ram_bytes"] + before["file_bytes"],
                "ram_bytes_before_restore": before["ram_bytes"],
                "file_bytes_before_restore": before["file_bytes"],
                "payload_ratio": (before["ram_bytes"] + before["file_bytes"]) / spec.size,
                "verified": verified, "digest": expected_digest,
                "file_restores": after["file_restores"], "rebuilds": after["rebuilds"]}


def generate(*, smoke=False, work_dir=None):
    repeats = 2 if smoke else REPEATS
    sizes = (4096,) if smoke else SIZES
    work_options = {"cheap": 64, "costlier": 2048 if smoke else 32768}
    tasks = [(shape, size, label, mode, rep)
             for shape in SHAPES for size in sizes for label in work_options
             for mode in MODES for rep in range(repeats)]
    random.Random(ORDER_SEED).shuffle(tasks)
    rows = []
    with tempfile.TemporaryDirectory(prefix="cst-exp003-", dir=work_dir) as temporary:
        root = Path(temporary).resolve()
        fs_type = filesystem_type(root)
        for shape, size, label, mode, rep in tasks:
            spec = RecipeSpec(size, shape, work_options[label], ORDER_SEED + rep)
            row = one_sample(root, spec, mode, rep)
            row["compute_class"] = label
            rows.append(row)
    rows.sort(key=lambda r: (r["spec"]["shape"], r["spec"]["size"],
                            r["compute_class"], r["mode"], r["repetition"]))
    groups = {}
    for shape in SHAPES:
        for size in sizes:
            for label in work_options:
                identity = f"{shape}/{size}/{label}"
                groups[identity] = {}
                for mode in MODES:
                    selected = [r for r in rows if r["spec"]["shape"] == shape
                                and r["spec"]["size"] == size
                                and r["compute_class"] == label and r["mode"] == mode]
                    entry = {"samples": len(selected), "all_verified": all(r["verified"] for r in selected)}
                    for metric in ("initial_compute_ns", "transition_ns", "restore_ns", "round_trip_ns"):
                        values = [r[metric] for r in selected]
                        entry[metric.removesuffix("_ns") + "_ms"] = {
                            "p50": percentile(values, .50) / 1e6,
                            "p95": percentile(values, .95) / 1e6,
                            "min": min(values) / 1e6, "max": max(values) / 1e6}
                    entry["mean_stored_payload_bytes"] = statistics.mean(r["stored_payload_bytes"] for r in selected)
                    entry["mean_payload_ratio"] = statistics.mean(r["payload_ratio"] for r in selected)
                    groups[identity][mode] = entry
    summary = {"protocol": {
        "name": "EXP-003", "version": 1, "protocol_date": "2026-12-20", "smoke": smoke,
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "engine_sha256": hashlib.sha256((Path(__file__).parents[1] / "csm/tiered.py").read_bytes()).hexdigest(),
        "sizes_bytes": list(sizes), "repetitions": repeats, "work_items": work_options,
        "modes": list(MODES), "shapes": list(SHAPES), "order_seed": ORDER_SEED,
        "quantiles": "nearest rank; p95 at n=12 is the maximum; descriptive, not an SLO estimate",
        "transition_includes": "conversion, file write/fsync when applicable, source release",
        "restore_includes": "CSM checks, read/decode or recipe execution, integrity verification, promotion",
        "cache_condition": "newly written files read immediately; OS page cache not flushed",
        "memory_scope": "published payload bytes only; excludes Python objects, recipes, buffers, page cache and RSS",
        "energy": "not measured", "physical_storage": "not identified",
    }, "environment": {
        "python": platform.python_version(), "platform": platform.system(),
        "release": platform.release(), "machine": platform.machine(),
        "logical_cpu_count_reported": os.cpu_count(), "filesystem_type": fs_type,
        "zlib_runtime": zlib.ZLIB_RUNTIME_VERSION,
        "timer": "time.perf_counter_ns", "timer_resolution_seconds": time.get_clock_info("perf_counter").resolution,
    }, "sample_count": len(rows), "all_verified": all(r["verified"] for r in rows), "summary": groups}
    return summary, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help="small correctness run; no performance assertions")
    parser.add_argument("--write", action="store_true", help="save a full local measurement, replacing prior observations")
    parser.add_argument("--work-dir", type=Path, help="existing parent directory on the filesystem to measure")
    args = parser.parse_args()
    if args.smoke and args.write:
        parser.error("smoke output must not replace the full measured artifact")
    summary, rows = generate(smoke=args.smoke, work_dir=args.work_dir)
    if args.write:
        folder = Path(__file__).parent
        (folder / "exp003-results.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
        (folder / "exp003-raw.jsonl").write_text("".join(json.dumps(r, sort_keys=True, allow_nan=False) + "\n" for r in rows))
    print(json.dumps(summary, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
