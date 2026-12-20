"""EXP-002R: frozen synthetic protocol, canonical GDSF and matched admission.

Source: Cherkasova, HPL-98-69(R.1), November 1998, section 5.
Costs are abstract incremental miss penalties; no latency or energy claim.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import random
import statistics

SEEDS = tuple(range(1000, 1012))
TAUS = (50, 250, 1000)
REQUESTS = 2400
CAPACITY = 40
HIT_COST = 1
MODES = ("uniform_heterogeneous", "hot_heterogeneous", "disjoint_shift",
         "short_bursts", "one_shot_expensive", "scan_pollution")
POLICIES = ("lru", "gdsf_1998", "gdsf_avoided", "gdsf_always", "gdsf_gate_250",
            "value_always_250", "value_gate_50", "value_gate_250",
            "value_gate_1000")
T95_DF11 = 2.200985160082949


@dataclass
class Resident:
    frequency: int
    priority: float
    last: int


def simulate(trace, sizes, penalties, capacity, policy, *, debug=False):
    """Simulate payload capacity; metadata and decision work are reported separately."""
    if policy not in POLICIES:
        raise ValueError("unknown policy")
    if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 0:
        raise ValueError("capacity must be a non-negative integer")
    if len(sizes) != len(penalties) or any(type(s) is not int or s <= 0 for s in sizes):
        raise ValueError("positive integer sizes and matching penalties required")
    if any(isinstance(c, bool) or not isinstance(c, (int, float))
           or not math.isfinite(c) or c <= 0 for c in penalties):
        raise ValueError("positive finite miss penalties required")
    if any(type(k) is not int or not 0 <= k < len(sizes) for k in trace):
        raise ValueError("trace key outside object catalog")
    tau = int(policy.rsplit("_", 1)[1]) if policy.startswith("value_") or "_gate_" in policy else None
    history = {}  # Only value or shared-gate arms allocate global history.
    cache = {}
    used = 0
    inflation = 0.0
    costs = [0, 0]
    hits = [0, 0]
    bypassed = oversize = evaluations = peak_bytes = peak_resident = 0

    def retrieval_cost(k):
        return penalties[k] + HIT_COST if policy == "gdsf_1998" else penalties[k]

    def avoided(k, now):
        count, last = history[k]
        return count * math.exp(-(now - last) / tau) * penalties[k]

    for t, key in enumerate(trace):
        phase = int(t >= len(trace) // 2)
        costs[phase] += HIT_COST
        if tau is not None:
            count, prev = history.get(key, (0.0, t))
            history[key] = (count * math.exp(-(t - prev) / tau) + 1, t)
        if key in cache:
            hits[phase] += 1
            entry = cache[key]
            entry.last = t
            entry.frequency += 1
            if policy.startswith("gdsf"):
                entry.priority = inflation + entry.frequency * retrieval_cost(key) / sizes[key]
            continue
        costs[phase] += penalties[key]
        if sizes[key] > capacity:
            oversize += 1
            continue
        # GDSF frequency is resident-local: every miss starts at one.
        candidate = Resident(1, inflation + retrieval_cost(key) / sizes[key], t)
        required = used + sizes[key] - capacity
        victims = []
        rejected = False
        if required > 0:
            if policy in ("gdsf_1998", "gdsf_avoided"):
                # Rank candidate alongside residents before mutating either clock
                # or cache. Rejecting candidate leaves all residents untouched.
                entries = dict(cache)
                entries[key] = candidate
                evaluations += len(entries)
                order = sorted(entries, key=lambda k: (entries[k].priority, entries[k].last, k))
            elif policy.startswith("gdsf"):
                evaluations += len(cache)
                order = sorted(cache, key=lambda k: (cache[k].priority, cache[k].last, k))
            elif policy == "lru":
                evaluations += len(cache)
                order = sorted(cache, key=lambda k: (cache[k].last, k))
            else:
                evaluations += len(cache)
                order = sorted(cache, key=lambda k: (avoided(k, t) / sizes[k], cache[k].last, k))
            for victim in order:
                if victim == key:
                    rejected = True
                    break
                victims.append(victim)
                required -= sizes[victim]
                if required <= 0:
                    break
            if "_gate_" in policy:
                evaluations += len(victims) + 1
                rejected = avoided(key, t) <= sum(avoided(v, t) for v in victims)
            if rejected:
                bypassed += 1
                continue
        # Canonical candidate priority uses the clock at request arrival.
        # The forced/shared-gate variants can accept a candidate below the
        # updated clock, so they refresh its key after eviction to preserve
        # monotonic aging; they are explicitly non-canonical variants.
        if victims and policy.startswith("gdsf"):
            inflation = max(cache[v].priority for v in victims)
        if policy in ("gdsf_always", "gdsf_gate_250"):
            candidate.priority = inflation + retrieval_cost(key) / sizes[key]
        for victim in victims:
            used -= sizes[victim]
            del cache[victim]
        cache[key] = candidate
        used += sizes[key]
        peak_bytes = max(peak_bytes, used)
        peak_resident = max(peak_resident, len(cache))
        assert used <= capacity
    result = {
        "cost_by_phase": costs,
        "total_cost": sum(costs),
        "hits_by_phase": hits,
        "admission_bypasses": bypassed,
        "oversized_bypasses": oversize,
        "peak_payload_units": peak_bytes,
        "peak_resident_records": peak_resident,
        "history_records": len(history),
        "rank_evaluations": evaluations,
        "final_inflation": inflation,
        "final_resident": sorted(cache),
    }
    if debug:
        result["resident_details"] = {k: vars(v) for k, v in cache.items()}
    return result


def workload(mode, seed):
    """Prespecified families; seeds randomize labels, sizes, and arrival order."""
    if mode not in MODES:
        raise ValueError("unknown workload")
    rng = random.Random(seed)
    size = [rng.randint(1, 8) for _ in range(64)]
    penalty = [99 if k < 16 else 9 for k in range(64)]
    trace = []
    if mode in ("uniform_heterogeneous", "hot_heterogeneous"):
        for _ in range(REQUESTS):
            hot = mode == "hot_heterogeneous" and rng.random() < .8
            trace.append(rng.randrange(16 if hot else 64))
    elif mode == "disjoint_shift":
        # Equal costs/sizes isolate adaptation; no cost/popularity advantage.
        size, penalty = [4] * 64, [19] * 64
        for t in range(REQUESTS):
            offset = 0 if t < REQUESTS // 2 else 16
            trace.append(offset + rng.randrange(10))
    elif mode == "short_bursts":
        # Each working set fits but soon moves: old frequency can be harmful.
        size, penalty = [4] * 64, [19] * 64
        labels = list(range(60))
        rng.shuffle(labels)
        for block in range(REQUESTS // 40):
            group = labels[(block % 6) * 10:(block % 6 + 1) * 10]
            for _ in range(4):
                order = group[:]
                rng.shuffle(order)
                trace.extend(order)
    elif mode == "one_shot_expensive":
        # Valuable once does not imply valuable later; mostly reusable cheap data.
        size = [4] * 8 + [rng.randint(4, 8) for _ in range(120)]
        penalty = [9] * 8 + [199] * 120
        for t in range(REQUESTS):
            trace.append(8 + t // 20 if t % 20 == 0 else rng.randrange(8))
    else:
        size, penalty = [4] * 64, [19] * 64
        for t in range(REQUESTS):
            within = t % 120
            trace.append(10 + within - 100 if within >= 100 else rng.randrange(8))
    assert len(trace) == REQUESTS
    return trace, size, penalty


def interval(values):
    if len(values) != len(SEEDS):
        raise ValueError("protocol expects 12 paired seeds")
    mean = statistics.mean(values)
    half = T95_DF11 * statistics.stdev(values) / math.sqrt(len(values))
    return {"mean": mean, "ci95_low": mean - half, "ci95_high": mean + half,
            "min": min(values), "max": max(values)}


def generate():
    rows = []
    summaries = {}
    for mode in MODES:
        by_policy = {p: [] for p in POLICIES}
        for seed in SEEDS:
            trace, sizes, penalties = workload(mode, seed)
            runs = {p: simulate(trace, sizes, penalties, CAPACITY, p) for p in POLICIES}
            for policy, result in runs.items():
                row = {"workload": mode, "seed": seed, "policy": policy, **result}
                rows.append(row)
                by_policy[policy].append((result, runs["lru"], runs["gdsf_1998"]))
        summaries[mode] = {}
        for policy, triples in by_policy.items():
            summaries[mode][policy] = {
                "saving_vs_lru": interval([1 - r["total_cost"] / l["total_cost"] for r, l, _ in triples]),
                "phase2_saving_vs_lru": interval([1 - r["cost_by_phase"][1] / l["cost_by_phase"][1] for r, l, _ in triples]),
                "saving_vs_gdsf_1998": interval([1 - r["total_cost"] / g["total_cost"] for r, _, g in triples]),
                "mean_rank_evaluations": statistics.mean(r["rank_evaluations"] for r, _, _ in triples),
                "mean_history_records": statistics.mean(r["history_records"] for r, _, _ in triples),
            }
    summary = {"protocol": {
        "name": "EXP-002R", "version": 1, "date": "2026-12-20",
        "baseline_commit": "edad9c1a770f04cfc2bc58aaac21c508edc0f7aa",
        "source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "seeds": list(SEEDS), "requests_per_trace": REQUESTS,
        "capacity_payload_units": CAPACITY, "hit_cost": HIT_COST,
        "taus_requests": list(TAUS), "modes": list(MODES), "policies": list(POLICIES),
        "cost_unit": "abstract incremental miss penalty plus unit access cost",
        "metadata_budget": "excluded from payload budget; record counts reported",
        "confidence_interval": "paired-seed mean relative savings, Student t df=11, approximate 95%",
        "gdsf_source": "https://eclass.uoa.gr/modules/document/file.php/D245/2015/HPL-98-69R1_GDS.pdf",
        "same_gate": "candidate avoided work must exceed sum of all proposed victims; ties bypass",
        "gdsf_costs": "gdsf_1998 uses full miss cost; gdsf_avoided uses incremental miss penalty; other GDSF arms use incremental penalty",
        "gdsf_variant_clock": "always/shared-gate variants refresh candidate priority after eviction to keep aging clock monotone; canonical variants retain pre-eviction priority",
        "tie_break": "lowest priority, then oldest resident access, then numeric key; candidates have current timestamp",
        "held_out_status": "new prespecified synthetic families; not an independent real-world test set",
    }, "summary": summaries}
    return summary, rows


def experiment():
    return generate()[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="write generated summary and raw rows")
    args = parser.parse_args()
    summary, rows = generate()
    if args.write:
        root = Path(__file__).parent
        (root / "exp002-robustness-results.json").write_text(
            json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        (root / "exp002-robustness-raw.jsonl").write_text(
            "".join(json.dumps(r, sort_keys=True, allow_nan=False) + "\n" for r in rows), encoding="utf-8")
    print(json.dumps(summary, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
