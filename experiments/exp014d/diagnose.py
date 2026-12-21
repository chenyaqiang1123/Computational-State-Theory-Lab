"""Post-hoc paired accounting. Read only archived windows, never change a policy."""

import csv
import json
from itertools import groupby
from pathlib import Path

from experiments.exp014b.policies import PRICE


def compare(rows, reference):
    reads_saved = writes_added = wins = ties = losses = 0
    for row in rows:
        saved = int(row[f"{reference}_reads"]) - int(row["updated_3_reads"])
        extra = int(row["updated_3_writes"]) - int(row[f"{reference}_writes"])
        delta = PRICE * extra - saved
        reads_saved += saved
        writes_added += extra
        wins += delta < 0
        ties += delta == 0
        losses += delta > 0
    return {
        "wins_ties_losses": [wins, ties, losses],
        "reads_saved": reads_saved,
        "writes_added": writes_added,
        "cost_delta": PRICE * writes_added - reads_saved,
        "equal_cost_price": reads_saved / writes_added if writes_added else None,
    }


def diagnose():
    results = {}
    with (Path(__file__).parent / "results/windows.csv").open() as f:
        for trace, group in groupby(csv.DictReader(f), key=lambda r: r["trace"]):
            rows = list(group)
            results[trace] = {arm: compare(rows, arm) for arm in ("gated", "gap8")}
    return results


if __name__ == "__main__":
    print(json.dumps(diagnose(), indent=2))
