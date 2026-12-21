"""Create auditable per-window counts and exact integer totals."""

import csv
import json
import sys
from pathlib import Path

from experiments.exp014b.policies import RATIOS

from .replay import ARMS, FIELDS, replay, summarize
from .trace import FILES, load


def generate(root, out):
    out.mkdir(parents=True, exist_ok=False)
    traces = {}
    with (out / "windows.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            [
                "trace",
                "window",
                "requests",
                *(f"{a}_{field}" for a in ARMS for field in FIELDS),
                *(f"oracle_{p}" for p in RATIOS),
            ]
        )
        for name in FILES:
            counts, calibration, records = replay(load(root, name))
            for i, (requests, row, lower) in enumerate(records):
                writer.writerow(
                    [
                        name,
                        i,
                        requests,
                        *(row[a][field] for a in ARMS for field in FIELDS),
                        *(lower[p] for p in RATIOS),
                    ]
                )
            traces[name] = summarize(counts, calibration, records)
    report = {
        "passed": {
            k: all(t[k] for t in traces.values()) for k in ("transfer", "update")
        },
        "traces": traces,
    }
    (out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    generate(*map(Path, sys.argv[1:]))
