"""EXP-009. Paired, interleaved trials on local file and SQLite backends."""

import argparse
import csv
import json
import math
import platform
import random
import sqlite3
import statistics
import tempfile
from pathlib import Path
from time import perf_counter_ns

from experiments.exp010 import ARMS, Trial

SIZES = (4096, 1048576)
SEED = 90010
COLUMNS = (
    "bytes_per_artifact",
    "block",
    "position",
    "arm",
    "first_acquire_ns",
    "total_ns",
)


def measure(blocks):
    """A fresh permutation, then all cyclic rotations, balances position every 5 blocks."""
    if blocks < 5 or blocks % len(ARMS):
        raise ValueError("blocks must be a positive multiple of five")
    rng = random.Random(SEED)
    for size in SIZES:
        with tempfile.TemporaryDirectory() as root:
            t = Trial(Path(root), size=size)
            for block in range(-10, blocks):
                if block % len(ARMS) == 0:
                    order = list(ARMS)
                    rng.shuffle(order)
                for index, arm in enumerate(order):
                    t.plan = type(t.plan)(
                        f"resume-{block}-{arm}",
                        t.plan.tenant,
                        t.plan.artifacts,
                        t.plan.effect_ids,
                    )
                    start = perf_counter_ns()
                    result = t.run(arm)
                    elapsed = perf_counter_ns() - start
                    if result != t.expected or t.leaked():
                        raise RuntimeError("incorrect measured recovery")
                    if block >= 0:
                        yield dict(
                            zip(
                                COLUMNS,
                                (
                                    size,
                                    block,
                                    index,
                                    arm,
                                    t.first_acquire - start,
                                    elapsed,
                                ),
                            )
                        )
                order = order[1:] + order[:1]


def quantile(values, p):
    return sorted(values)[math.ceil(p * len(values)) - 1]


def stats(rows):
    """Compute paired deltas before aggregation. Keep raw nanoseconds in CSV."""
    summary = {}
    for size in SIZES:
        data = [r for r in rows if int(r["bytes_per_artifact"]) == size]
        n = len(data) // len(ARMS)
        if not n or n % 5 or len(data) != n * len(ARMS):
            raise ValueError("unbalanced samples")
        values = {arm: {} for arm in ARMS}
        pre = {arm: [] for arm in ARMS}
        positions = set()
        counts = {(arm, i): 0 for arm in ARMS for i in range(len(ARMS))}
        for r in data:
            block = int(r["block"])
            arm = r["arm"]
            position = int(r["position"])
            duration = int(r["total_ns"])
            first = int(r["first_acquire_ns"])
            if (
                not (0 <= block < n and 0 < first <= duration)
                or block in values[arm]
                or (block, position) in positions
            ):
                raise ValueError("invalid timing or duplicate")
            values[arm][block] = duration
            pre[arm].append(first)
            counts[arm, position] += 1
            positions.add((block, position))
        if set(counts.values()) != {n // len(ARMS)}:
            raise ValueError("position imbalance")
        summary[str(size)] = out = {"blocks": n}
        for arm in ARMS:
            times = list(values[arm].values())
            out[arm] = {
                f"p{p}_us": quantile(times, p / 100) / 1000 for p in (50, 95, 99)
            }
            out[arm]["to_first_acquire_p50_us"] = quantile(pre[arm], 0.5) / 1000
        diffs = [values["C"][i] - values["B"][i] for i in range(n)]
        # Resample whole rotation groups, preserving order effects within a group.
        rng = random.Random(SEED)
        groups = [diffs[i : i + len(ARMS)] for i in range(0, n, len(ARMS))]
        estimates = [
            statistics.median(x for g in rng.choices(groups, k=len(groups)) for x in g)
            for _ in range(2000)
        ]
        out["C_minus_B"] = {
            "paired_median_us": statistics.median(diffs) / 1000,
            "bootstrap_95_us": [quantile(estimates, p) / 1000 for p in (0.025, 0.975)],
            "paired_median_percent": round(
                statistics.median(
                    100 * d / values["B"][i] for i, d in enumerate(diffs)
                ),
                3,
            ),
        }
    if len(rows) != sum(o["blocks"] for o in summary.values()) * len(ARMS):
        raise ValueError("unknown size")
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--blocks", type=int, default=300)
    parser.add_argument("--output", type=Path, help="new CSV path, never overwrites")
    parser.add_argument(
        "--replay", type=Path, help="recompute statistics from archived CSV"
    )
    args = parser.parse_args()
    if args.replay:
        with args.replay.open(newline="") as source:
            rows = list(csv.DictReader(source))
    else:
        rows = list(measure(args.blocks))
        if args.output:
            with args.output.open("x", newline="") as target:
                writer = csv.DictWriter(target, fieldnames=COLUMNS, lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
    result = {"timing": stats(rows)}
    if not args.replay:
        result["host"] = {
            "python": platform.python_version(),
            "os": platform.system(),
            "machine": platform.machine(),
            "sqlite": sqlite3.sqlite_version,
            "tempdir": tempfile.gettempdir(),
        }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
