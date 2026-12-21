"""Replay two regression series and one synthetic holdout using the B controls."""

import json
import sys
from collections import Counter
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from random import Random

from experiments.exp014b.policies import PRICE, fit, run_arm
from experiments.exp014b.replay import (
    GROUPS,
    TRACES,
    WINDOW,
    PrefixLRU,
    parse,
    read_trace,
)

SHA = "bd070915a98fc0ed264d7cfef2ce746002eb3076a695ec31ba2674c0111ec131"
CAPACITY = 16384
LIMIT = 32
ARMS = ("freq8", "cst", "second", "gap8", "gated")


def synthetic(root):
    data = (root / "synthetic_trace.jsonl").read_bytes()
    if sha256(data).hexdigest() != SHA:
        raise ValueError("wrong synthetic trace revision")
    batches = list(parse([json.loads(line) for line in data.splitlines()]))
    if len(batches) != 3982 or sum(len(b) for _, b in batches) != 3993:
        raise ValueError("unexpected workload shape")
    return batches


def decide(events, arm, model, *, gate_price=PRICE):
    ticks = {}
    if arm in ("freq8", "cst"):
        run_arm(events, arm, LIMIT, model, repair_ticks=ticks)
        return ticks
    if arm not in ARMS:
        raise ValueError("unknown policy")
    previous = {}
    for tick, batch in groupby(events, key=lambda e: e.tick):
        if len(ticks) >= LIMIT:
            break
        choices = []
        for e in batch:
            if e.key in ticks:
                continue
            score = e.frequency
            if arm == "second":
                ok = e.exposures >= 2
            elif arm == "gap8":
                ok = e.key in previous and tick - previous[e.key] <= 8
            else:
                score = model.get(e.bucket(), 0)
                ok = score > gate_price and (e.frequency >= 8 or e.exposures >= 2)
            previous[e.key] = tick
            if ok:
                choices.append((e.key, score))
        choices.sort(key=lambda x: -x[1])
        for key, _ in choices[: LIMIT - len(ticks)]:
            ticks[key] = tick
    return ticks


def score(events, ticks):
    reads = 0
    reused = set()
    for e in events:
        if e.key in ticks and e.tick > ticks[e.key]:
            reused.add(e.key)
        else:
            reads += len(e.requests)
    return Counter(reads=reads, writes=len(ticks), no_later=len(ticks) - len(reused))


def visibility(batches):
    """Identical materialization order. Contrast batch reads with per-row reads."""
    occurrences = unique = duplicates = largest = 0
    for _, rows in batches:
        keys = [key for _, path in rows for key in path]
        distinct = len(set(keys))
        occurrences += len(keys)
        unique += distinct
        largest = max(largest, distinct)
        duplicates += len(keys) > distinct
    result = {
        "complete_blocks": occurrences,
        "distinct_within_batches": unique,
        "batches_with_duplicates": duplicates,
        "largest_distinct_batch": largest,
    }
    for key, data in (
        ("batch", batches),
        ("serial", ((ts, [row]) for ts, rows in batches for row in rows)),
    ):
        cache = PrefixLRU(CAPACITY)
        cache.epoch(data, [])
        result[key + "_hit_tokens"] = cache.hit_blocks * 512
        result["input_tokens"] = cache.inputs
    return result


def evaluate(batches, warm):
    mx = max(k for _, rs in batches for _, keys in rs for k in keys)
    rng = Random(14002)
    placement = [rng.randrange(GROUPS) for _ in range(mx + 1)]
    cache = PrefixLRU(CAPACITY)
    cache.epoch(batches[:warm], placement)
    model = fit(cache.epoch(batches[warm : warm + WINDOW], placement))
    totals = {a: Counter() for a in ARMS}
    windows = []
    for i in range(warm + WINDOW, len(batches), WINDOW):
        if len(batches) - i < WINDOW:
            raise ValueError("partial test window")
        ep = cache.epoch(batches[i : i + WINDOW], placement)
        rows = []
        for events in ep.groups:
            row = {}
            for arm in ARMS:
                t = score(events, decide(events, arm, model))
                totals[arm].update(t)
                row[arm] = [t["reads"], t["writes"], t["no_later"]]
            rows.append(row)
        windows.append(rows)
    denom = len(windows) * GROUPS
    metrics = {}
    for arm, t in totals.items():
        metrics[arm] = {k: v / denom for k, v in t.items()}
        metrics[arm]["cost"] = {
            str(r): (t["reads"] + r * t["writes"]) / denom for r in (1, 3, 10)
        }
    return {"scenarios": denom, "metrics": metrics}, windows


def generate(root):
    summary = {}
    raw = {}
    for name in (*TRACES, "synthetic"):
        held = name == "synthetic"
        batches = synthetic(root) if held else read_trace(root, name)
        result, raw[name] = evaluate(batches, 182 if held else 180)
        result["visibility"] = visibility(batches)
        summary[name] = result

    def cost(name, arm):
        return summary[name]["metrics"][arm]["cost"]["3"]

    summary["passed"] = all(
        cost("synthetic", "gated") < cost("synthetic", arm) for arm in ARMS[:-1]
    ) and all(cost(n, "gated") <= min(cost(n, "cst"), cost(n, "freq8")) for n in TRACES)
    return summary, raw


if __name__ == "__main__":
    root, out = map(Path, sys.argv[1:])
    summary, raw = generate(root)
    out.mkdir(parents=True, exist_ok=False)
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (out / "pairs.json").write_text(json.dumps(raw, separators=(",", ":")) + "\n")
