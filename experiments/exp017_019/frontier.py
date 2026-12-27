"""Post-hoc offline bound for EXP-019. Never used for the preregistered verdict."""

import itertools
import json
from collections import Counter

from .retention import audit, encode, transition
from .source import ROOT, load


def best(codes, budget, min_pairs):
    """Exact search retaining the best witness per (count, adjacency, pair count)."""
    if budget < 0 or min_pairs < 0:
        raise ValueError("negative constraint")
    target = min(len(codes), budget)
    states = {(0, False, 0): (0, ())}
    for i, code in enumerate(codes):
        following = {}
        for (n, prev, pairs), item in states.items():
            skip = (n, False, pairs)
            if item > following.get(skip, (-1, ())):
                following[skip] = item
            if n == target:
                continue
            pair = prev and codes[i - 1] is not None and code is not None
            delta = pair and transition(codes[i - 1], code)
            add = (n + 1, True, pairs + int(pair))
            take = (item[0] + int(delta), (*item[1], i))
            if take > following.get(add, (-1, ())):
                following[add] = take
        states = following
    feasible = [
        (v, p, w)
        for (n, _, p), (v, w) in states.items()
        if n == target and p >= min_pairs
    ]
    if not feasible:
        raise ValueError("infeasible floor")
    return max(feasible)


def report():
    panels = {}
    for name, sessions in load(ROOT / "inputs").items():
        overall = Counter()
        witness = None
        for s in sessions:
            records = encode(s)
            codes = [t.status for t in s.turns]
            tail = range(max(0, len(codes) - 8), len(codes))
            baseline = audit(s, {i: records[i] for i in tail})
            floor = baseline["pairs_ok"]
            v, p, idx = best(codes, 8, floor)
            upper = sum(transition(a, b) for a, b in itertools.pairwise(codes))
            # Two nonzero-to-zero pairs cannot share an endpoint.
            upper = min(upper, 4)
            checked = audit(s, {i: records[i] for i in idx})
            if (v, p) != (checked["changes_ok"], checked["pairs_ok"]) or not baseline[
                "changes_ok"
            ] <= v <= upper:
                raise AssertionError("invalid witness")
            overall.update(
                tail_pairs=floor,
                chosen_pairs=p,
                tail_changes=baseline["changes_ok"],
                constrained_changes=v,
                unconstrained_changes=upper,
                strictly_better_tasks=int(v > baseline["changes_ok"]),
                tasks_paying_for_floor=int(v < upper),
            )
            if (
                witness is None
                and v > baseline["changes_ok"]
                and p == floor
                and floor >= 6
            ):
                witness = {
                    "task": s.task,
                    "tail": list(tail),
                    "selected": list(idx),
                    "before": baseline["changes_ok"],
                    "after": v,
                    "pairs": p,
                }
        panels[name] = {"summary": overall, "example": witness}
    return {"post_hoc": True, "slots": 8, "panels": panels}


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
