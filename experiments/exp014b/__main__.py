"""python -m experiments.exp014b TRACE_DIRECTORY NEW_OUTPUT_DIRECTORY"""

import argparse
import csv
import json
from pathlib import Path

from .policies import BUDGETS, analyze
from .replay import CAPACITIES, TRACES, read_trace, replay


def generate(root):
    results = {}
    pairs = []
    for name in TRACES:
        batches = read_trace(root, name)
        results[name] = {}
        for size in CAPACITIES:
            stats, epochs = replay(batches, size)
            entry = {"lru": stats, "repair": {}}
            results[name][str(size)] = entry
            for budget in BUDGETS:
                label = str(budget) if budget is not None else "unlimited"
                result, rows = analyze(epochs, budget)
                entry["repair"][label] = result
                pairs.extend((name, size, label, *row) for row in rows)
    return results, pairs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("traces", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    results, pairs = generate(args.traces)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    with (args.out / "pairs.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(
            (
                "trace",
                "blocks",
                "budget",
                "window",
                "group",
                "policy",
                "read_sum8",
                "write_sum8",
                "oracle_cost",
            )
        )
        writer.writerows(pairs)


if __name__ == "__main__":
    main()
