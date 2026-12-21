"""Post-hoc checks. No outcome from this module feeds the frozen policies."""

import csv
import itertools
import json
from collections import Counter
from hashlib import sha256
from random import Random
from statistics import median

from experiments.exp014b.replay import GROUPS, WARM, WINDOW, PrefixLRU
from experiments.exp014c.__main__ import CAPACITY, score
from experiments.exp015.analyze import price

from .__main__ import ROOT, agent_input
from .agent import schedule
from .policy import History, bids, decide, describe, lower, offers, predict

WATCH = ("old", "full", "reserve", "gap8")
FILES = (
    "exp015/protocol.md",
    "exp015/results/rounds.json",
    "exp015/results/summary.json",
    "exp016/protocol.md",
    "exp016/results/sessions.csv",
    "exp016/results/windows.csv",
    "exp016/results/summary.json",
)


def integrity(root, expected):
    missing, changed = [], []
    for name in FILES:
        path = root / name
        if name not in expected or not path.is_file():
            missing.append(name)
        elif sha256(path.read_bytes()).hexdigest() != expected[name]:
            changed.append(name)
    return {
        "status": "changed" if changed else "unknown" if missing else "matched",
        "missing": missing,
        "changed": changed,
    }


def regret(reads, chosen, budget, milli):
    # Hold the selected set fixed. Advance each repair to its earliest legal batch.
    first, valid = {}, set()
    for r in reads:
        if r.key in chosen:
            first.setdefault(r.key, r.tick)
            if chosen[r.key] == r.tick:
                valid.add(r.key)
    if valid != chosen.keys() or len(chosen) > budget:
        raise ValueError("infeasible set")
    floor = lower(reads, budget, milli)
    stats = score(reads, chosen)
    actual = stats["reads"] * 1000 + len(chosen) * milli
    early = score(reads, first)["reads"] * 1000 + len(chosen) * milli
    if not floor <= early <= actual:
        raise AssertionError("invalid counterfactual")
    return Counter(
        selection_milli=early - floor,
        delay_milli=actual - early,
        cost_milli=actual,
        lower_milli=floor,
        **stats,
    )


def prefix_comparison(sessions):
    exceptions = []
    for sid, session in enumerate(sessions):
        for i, (a, b) in enumerate(itertools.pairwise(session), 1):
            naive = min(a[1], b[1])
            if naive > b[0]:
                exceptions.append(
                    {"session": sid, "turn": i, "shorter_blocks": naive, "shared": b[0]}
                )
    return {
        "sessions": len(sessions),
        "rows": sum(map(len, sessions)),
        "exceptions": exceptions,
        "overstated_blocks": sum(e["shorter_blocks"] - e["shared"] for e in exceptions),
    }


def paired(raw):
    pairs = {}
    for name, item in raw["paths"].items():
        values = {(r, c): t for r, k, c, _, _, t in item["trips"] if k == "periodic"}
        diff = [
            (values[r, "zlib"] - values[r, "raw"]) / raw["trips"]
            for r in range(raw["rounds"])
        ]
        pairs[name] = {
            "zlib_faster_rounds": sum(x < 0 for x in diff),
            "median_paired_delta_ns": median(diff),
            "paired_delta_ns": diff,
        }
    return pairs


def diagnose():
    sessions = agent_input()
    series = list(schedule(sessions, 16))
    rng = Random(14002)
    place = [
        rng.randrange(GROUPS)
        for _ in range(max(k for _, rs in series for _, p in rs for k in p) + 1)
    ]
    cache = PrefixLRU(CAPACITY)
    cache.epoch(series[:WARM], place)

    def groups(start):
        return [
            list(describe(rows))
            for rows in cache.epoch(series[start : start + WINDOW], place).groups
        ]

    hist = History()
    previous = groups(WARM)
    hist.observe(previous)
    milli = price()
    summary = {a: Counter() for a in WATCH}
    differences = Counter()
    evidence = []
    with (ROOT / "results/windows.csv").open() as f:
        archived = [row for row in csv.DictReader(f) if row["trace"] == "agent16"]
    for w, start in enumerate(range(WARM + WINDOW, len(series) - WINDOW + 1, WINDOW)):
        current = groups(start)
        model = hist.snapshot()
        window = {a: Counter() for a in WATCH}
        for items, past in zip(current, previous, strict=True):
            batch = offers(items, [predict(e, model) for e in items])
            actions = {a: decide(batch[a], 8, milli / 1000) for a in ("old", "full")}
            actions["gap8"] = decide(batch["gap8"], 8, 0)
            actions["reserve"] = decide(
                batch["full"], 8, milli / 1000, bids(past, model, 8)
            )
            for a in ("old", "reserve", "gap8"):
                differences[a] += actions[a] != actions["full"]
            reads = [item.read for item in items]
            for arm, chosen in actions.items():
                window[arm].update(regret(reads, chosen, 8, milli))
        for arm in WATCH:
            stats = window[arm]
            for field in ("reads", "writes", "no_later", "lower_milli"):
                key = field if field == "lower_milli" else f"{arm}_{field}"
                if (
                    stats[field] != int(archived[w][key])
                    or int(archived[w]["window"]) != w
                ):
                    raise AssertionError("decision and archive disagree")
            summary[arm].update(stats)
        evidence.append(
            {
                "window": w,
                "reserve_minus_gap8_milli": window["reserve"]["cost_milli"]
                - window["gap8"]["cost_milli"],
            }
        )
        hist.observe(current)
        previous = current
    if len(evidence) != len(archived):
        raise ValueError("incomplete archive")
    field = "reserve_minus_gap8_milli"
    raw = json.loads((ROOT.parent / "exp015/results/rounds.json").read_text())
    return {
        "post_hoc": True,
        "input_sha256": {
            n: sha256((ROOT.parent / n).read_bytes()).hexdigest() for n in FILES
        },
        "periodic": paired(raw),
        "length_only": prefix_comparison(sessions),
        "agent16": {
            "scenarios": len(evidence) * GROUPS,
            "different_actions_vs_full": differences,
            "regret": summary,
            "wins": sum(row[field] < 0 for row in evidence),
            "losses": sum(row[field] > 0 for row in evidence),
            "best": min(evidence, key=lambda x: x[field]),
            "worst": max(evidence, key=lambda x: x[field]),
        },
    }


if __name__ == "__main__":
    print(json.dumps(diagnose(), indent=2))
