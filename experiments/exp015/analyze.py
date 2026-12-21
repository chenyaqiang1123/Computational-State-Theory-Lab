"""Pure offline reconstruction of the preregistered cost checks."""

import json
import sys
from pathlib import Path
from statistics import median

from .measure import KINDS, OPS, PATHS, RAW, ROUNDS, SIZES, TRIPS, K, flash_chunk


def fit(points):
    # x is KiB, y is ns. No constrained refit after seeing the holdout.
    n = len(points)
    x, y = sum(points), sum(points.values())
    xx = sum(k * k for k in points)
    xy = sum(k * t for k, t in points.items())
    slope = (n * xy - x * y) / (n * xx - x * x)
    return xy / xx, (y - slope * x) / n, slope


def forecast(values):
    actual = values[32]
    origin, intercept, slope = fit({k: v for k, v in values.items() if k != 32})
    pure, affine = origin * 32, intercept + slope * 32

    def error(x):
        return 100 * abs(x / actual - 1)

    return {
        "intercept_ns": round(intercept, 3),
        "ns_per_KiB": round(slope, 3),
        "pure_ns": round(pure, 3),
        "affine_ns": round(affine, 3),
        "pure_error_pct": round(error(pure), 3),
        "affine_error_pct": round(error(affine), 3),
        "passed": intercept >= 0 and slope >= 0 and error(affine) < error(pure),
    }


def check(rows, axes, n):
    indexed = {(r, k, a): v for r, k, a, *v in rows}
    expected = {(r, k, a) for r in range(ROUNDS) for k in axes[0] for a in axes[1]}
    if (
        len(indexed) != len(rows)
        or set(indexed) != expected
        or any(len(v) != n for v in indexed.values())
    ):
        raise ValueError("missing, duplicate or unexpected cells")
    return indexed


def summarize(path):
    ops = ("read", "write")
    codecs = ("raw", "zlib")
    io = check(path["io"], (SIZES, ops), 1)
    trips = check(path["trips"], (KINDS, codecs), 3)
    if any(t <= 0 for (t,) in io.values()):
        raise ValueError("nonpositive service time")
    rounds = range(ROUNDS)
    latency = {
        a: {k: median(io[r, k, a][0] for r in rounds) / OPS for k in SIZES} for a in ops
    }
    timings = {
        a: {
            str(k): {"ns": t, "MiB_s": round(k * 1e9 / K / t, 3)}
            for k, t in latency[a].items()
        }
        for a in ops
    }
    paired = [round(io[r, 32, "write"][0] / io[r, 32, "read"][0], 5) for r in rounds]
    ratio = latency["write"][32] / latency["read"][32]
    prices = {"milli_reads": int(ratio * 1000 + 0.5), "paired": paired}
    results = {}
    for kind in KINDS:
        estimates = {}
        for a in codecs:
            sizes, cpu, total = zip(*(trips[r, kind, a] for r in rounds))
            size = sizes[0]
            if (
                len(set(sizes)) != 1
                or (a == "raw" and size != RAW)
                or any(
                    not 0 <= c < t or (a == "raw") != (c == 0)
                    for c, t in zip(cpu, total)
                )
            ):
                raise ValueError("bad round-trip record")
            chunk = flash_chunk(size)["chunk_B"] // K
            prediction = (
                6 * latency["write"][chunk]
                + 4 * latency["read"][chunk]
                + median(cpu) / TRIPS
            )
            estimates[a] = {
                "bytes": size,
                "six_KiB": 6 * chunk,
                "codec_ns": median(cpu) / TRIPS,
                "prediction_ns": prediction,
                "observed_ns": median(total) / TRIPS,
            }

        def delta(field, estimates=estimates):
            return estimates["zlib"][field] - estimates["raw"][field]

        results[kind] = dict(
            estimates,
            passed=delta("prediction_ns") * delta("observed_ns") > 0,
            size_choice_wins=(delta("six_KiB") < 0) == (delta("observed_ns") < 0)
            and delta("observed_ns") != 0,
        )
    return {
        "fs": path["fs"],
        "timings": timings,
        "holdout": {a: forecast(latency[a]) for a in ops},
        "prices": prices,
        "compression": results,
    }


def analyze(raw):
    if (raw["ops"], raw["trips"], raw["rounds"]) != (OPS, TRIPS, ROUNDS) or set(
        raw["paths"]
    ) != set(PATHS):
        raise ValueError("unexpected protocol")
    paths = {name: summarize(raw["paths"][name]) for name in PATHS}
    return {
        "boundary": [flash_chunk(n) for n in (RAW - 1, RAW)],
        "paths": paths,
        "H15a": all(v["passed"] for p in paths.values() for v in p["holdout"].values()),
        "H15b": all(
            v["passed"] for p in paths.values() for v in p["compression"].values()
        ),
        "zero_extra_read": "no repair minimizes optional cost for every positive write price",
    }


def price():
    return analyze(
        json.loads((Path(__file__).parent / "results/rounds.json").read_text())
    )["paths"]["direct"]["prices"]["milli_reads"]


if __name__ == "__main__":
    print(json.dumps(analyze(json.loads(Path(sys.argv[1]).read_text())), indent=2))
