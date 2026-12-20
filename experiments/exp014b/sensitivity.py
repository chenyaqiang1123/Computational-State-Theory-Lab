"""Post-hoc robustness only. Keep the locked main study unchanged."""

import json
import sys
from pathlib import Path

from .policies import analyze
from .replay import TRACES, read_trace, replay


def stress(root):
    out = {}
    for name in TRACES:
        batches = read_trace(root, name)
        out[name] = {}
        for seed in range(14002, 14007):
            _, epochs = replay(batches, 16384, placement_seed=seed)
            r, _ = analyze(epochs, 32)
            baseline = r["frozen"]
            a, b = r["policies"]["cst"], r["policies"][baseline]
            out[name][str(seed)] = {
                "frozen": baseline,
                "cost_reduction_pct": r["reduction_pct_vs_frozen"],
                "extra_reads_delta": a["extra_reads"] - b["extra_reads"],
                "writes_delta": a["writes"] - b["writes"],
            }
    return out


if __name__ == "__main__":
    print(json.dumps(stress(Path(sys.argv[1])), indent=2))
