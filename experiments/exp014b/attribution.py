"""Post-hoc decomposition of the paired difference by actual repair decisions."""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from .policies import PRICE, fit, run_arm
from .replay import GROUPS, TRACES, read_trace, replay


def decompose(epochs):
    calibration, *test = epochs
    model = fit(calibration)
    effects = defaultdict(Counter)
    for epoch in test:
        for events in epoch.groups:
            ticks = {"cst": {}, "freq8": {}}
            for strategy, decisions in ticks.items():
                run_arm(events, strategy, 32, model, repair_ticks=decisions)
            by_key = defaultdict(list)
            for event in events:
                by_key[event.key].append(event)
            for key in ticks["cst"].keys() | ticks["freq8"].keys():
                a, b = (ticks[p].get(key) for p in ("cst", "freq8"))
                if a is None:
                    case = "freq8_only"
                elif b is None:
                    case = "cst_only"
                elif a == b:
                    case = "same_batch"
                else:
                    case = "cst_earlier" if a < b else "freq8_earlier"

                def avoided(tick, reads=by_key[key]):
                    return sum(
                        len(e.requests)
                        for e in reads
                        if tick is not None and e.tick > tick
                    )

                # Read count under each policy equals no repair minus its avoided reads.
                dr = avoided(b) - avoided(a)
                dw = int(a is not None) - int(b is not None)
                effects[case].update(
                    keys=1,
                    no_later_reads=int(avoided(a) == avoided(b) == 0),
                    extra_reads_delta=dr,
                    writes_delta=dw,
                    cost_delta=dr + PRICE * dw,
                )
    return {
        case: {k: v / (len(test) * GROUPS) for k, v in effects[case].items()}
        for case in sorted(effects)
    }


def diagnose(root):
    return {
        name: decompose(replay(read_trace(root, name), 16384)[1]) for name in TRACES
    }


if __name__ == "__main__":
    print(json.dumps(diagnose(Path(sys.argv[1])), indent=2))
