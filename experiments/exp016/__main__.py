"""Rebuild all panels from the pinned derived trace and the six external inputs."""

import csv
import json
import sys
from hashlib import sha256
from pathlib import Path

from experiments.exp014b.replay import TRACES, read_trace
from experiments.exp014d.trace import FILES, load
from experiments.exp015.analyze import price

from .agent import read, schedule
from .replay import ARMS, FIELDS, PREDICTORS, ROOT, prior_windows, replay

SESSIONS = "3f7183772b3714d40df6863858ef5d9e90b37a2cecb737c4ad533f6c6e1365ee"
ERRORS = ["events", *(a + "_" + m for a in PREDICTORS for m in ("se", "ae"))]
METRICS = ["lower_milli", *(a + "_" + k for a in ARMS for k in FIELDS)]
HEADER = ["trace", "window", "requests", *ERRORS, *METRICS]


def agent_input():
    path = ROOT / "results/sessions.csv"
    if sha256(path.read_bytes()).hexdigest() != SESSIONS:
        raise ValueError("session input mismatch")
    return read(path)


def datasets(bailian, mooncake):
    sessions = agent_input()
    for slots in (16, 4, 64):
        yield f"agent{slots}", list(schedule(sessions, slots))
    for name in FILES:
        yield name, load(bailian, name)
    for name in TRACES:
        yield name, read_trace(mooncake, name)


def verdict(traces, p):
    main = traces["agent16"]
    key = f"8/{p}"
    point = main["grid"][key]

    def cost(row, a):
        return row[a]["cost_milli"]

    return {
        "H16a": main["events"] > 0
        and main["loss"]["full"]["mse"] < main["loss"]["old"]["mse"],
        "H16b": point["reserve"]["writes"] > 0
        and all(
            cost(point, "reserve") < cost(point, a)
            for a in ("never", "gap8", "freq8", "old", "full")
        ),
        "transfer": all(
            cost(traces[name]["grid"][key], "reserve")
            <= cost(traces[name]["grid"][key], "gap8")
            for name in (*FILES, *TRACES)
        ),
    }


def generate(bailian, mooncake, out):
    out.mkdir(parents=True, exist_ok=False)
    p = price()
    reference = prior_windows()
    traces = {}
    with (out / "windows.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(HEADER)
        for name, series in datasets(bailian, mooncake):
            stats, windows = replay(
                name, series, p, reference if name in FILES else None
            )
            traces[name] = stats
            for i, count, error, metrics in windows:
                writer.writerow(
                    [
                        name,
                        i,
                        count,
                        *(round(error[k], 8) for k in ERRORS),
                        *(metrics[k] for k in METRICS),
                    ]
                )
            print(name, stats["windows"], stats["events"], flush=True)
    if len(reference) != sum(traces[n]["windows"] for n in FILES):
        raise AssertionError("missing legacy windows")
    summary = {"milli_reads": p, "passed": verdict(traces, p), "traces": traces}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    generate(*map(Path, sys.argv[1:]))
