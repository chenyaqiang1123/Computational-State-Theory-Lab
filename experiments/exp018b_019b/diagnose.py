"""Exploratory challenge after the primary run. Does dropping unknowns suffice?"""

import json
from collections import Counter, deque

from .records import ROOT, read
from .retention import append, assess, required, transitions


def contrast(trace):
    # Only explicit receipts take slots. Keep original step IDs so gaps stay gaps.
    recent = deque(maxlen=8)
    guarded = {}
    unprotected = {}
    lost = 0
    must = kept = set()
    for i, raw in enumerate(trace.rows()):
        if trace.codes[i] is not None:
            recent.append((i, raw))
        guarded = append(guarded, raw, 8, "guarded")
        unprotected = append(unprotected, raw, 8, "transitions")
        kept, wrong = assess(trace, dict(recent))
        must = required(trace.codes, i, 8)
        if wrong:
            raise AssertionError("incorrect receipt")
        lost += len(must - kept)
    choice = assess(trace, guarded)[0]
    blind = assess(trace, unprotected)[0]
    targets = transitions(trace.codes)
    lhs, rhs = kept & targets, choice & targets
    stats = Counter(
        known_tail_hits=len(lhs),
        known_tail_pairs=len(kept),
        known_tail_lost=lost,
        guarded_hits=len(rhs),
        guarded_pairs=len(choice),
        extra_hits=len(rhs - lhs),
        missed_hits=len(lhs - rhs),
        more=int(len(rhs) > len(lhs)),
        same=int(len(rhs) == len(lhs)),
        less=int(len(rhs) < len(lhs)),
        all_known_tail=int(len(must) == 7),
    )
    example = None
    if len(must) == len(blind) and must != blind:
        example = {
            "task": trace.task,
            "tail": sorted(must),
            "transitions_first": sorted(blind),
        }
    return stats, example


def analyze():
    primary = json.loads((ROOT / "results/summary.json").read_text())
    output = {"post_hoc": True, "panels": {}}
    for name, traces in read(ROOT / "inputs").items():
        total = Counter()
        witness = None
        for trace in traces:
            stats, example = contrast(trace)
            total.update(stats)
            if witness is None and example is not None:
                witness = example
        p = primary["panels"][name]["receipts"]["8/guarded"]
        if total["guarded_hits"] != p["hits"] or total["guarded_pairs"] != p["pairs"]:
            raise AssertionError("different primary run")
        output["panels"][name] = {
            "counts": total,
            "same_count_other_questions": witness,
        }
    return output


if __name__ == "__main__":
    print(json.dumps(analyze(), indent=2))
