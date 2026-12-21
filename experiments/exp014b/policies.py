"""Frozen controls and one empirical remaining-read policy. No simulated durations."""

from collections import Counter
from itertools import groupby
from random import Random

from .replay import GROUPS

SEEDS = 8
FIXED = {"never": 0.0, "p10": 0.1, "p25": 0.25, "p50": 0.5, "always": 1.0}
FREQ = {"freq2": 2, "freq4": 4, "freq8": 8}
CONTROLS = (*FIXED, *FREQ)
POLICIES = (*CONTROLS, "cst")
BUDGETS = (8, 32, None)
RATIOS = (1, 3, 10)
PRICE = 3


def fit(calibration):
    """Each key occurs in one group. The outcome is available only after calibration."""
    counts = Counter()
    labels = Counter()
    for events in calibration.groups:
        future = Counter()
        for event in reversed(events):
            counts[event.bucket()] += 1
            labels[event.bucket()] += future[event.key]
            future[event.key] += len(event.requests)
    # One pessimistic zero observation per cell. Unseen cells cause no write.
    return {cell: labels[cell] / (n + 1) for cell, n in counts.items()}


def run_arm(events, policy, budget, model, seed=0, *, repair_ticks=None):
    """Return extra reads by request and completed unit writes for one scenario."""
    if policy not in POLICIES or (budget is not None and budget < 0):
        raise ValueError("invalid repair policy or budget")
    repaired = set()
    extra = Counter()
    rng = Random(seed)
    for tick, batch in groupby(events, key=lambda e: e.tick):
        candidates = []
        for event in batch:
            # Paired across fixed probabilities even after their paths diverge.
            coin = rng.random() if policy in FIXED else None
            if event.key in repaired:
                continue
            extra.update(event.requests)
            if budget is not None and len(repaired) >= budget:
                continue
            if policy in FIXED:
                if coin >= FIXED[policy]:
                    continue
                score = 0
            elif policy in FREQ:
                score = event.frequency
                if score < FREQ[policy]:
                    continue
            else:
                score = model.get(event.bucket(), 0)
                if score <= PRICE:
                    continue
            candidates.append((score, event.key))
        # Stable ties in file order. A repair benefits only strictly later batches.
        candidates.sort(key=lambda pair: -pair[0])
        for score, key in candidates:
            if budget is not None and len(repaired) >= budget:
                break
            repaired.add(key)
            if repair_ticks is not None:
                repair_ticks[key] = tick
    return extra, len(repaired)


def offline_cost(events, budget, *, price=PRICE):
    """Clairvoyant minimum under the same write cap, strictly after first read."""
    after = Counter()
    seen = set()
    reads = 0
    for e in events:
        if e.key in seen:
            after[e.key] += len(e.requests)
        seen.add(e.key)
        reads += len(e.requests)
    savings = sorted((n - price for n in after.values() if n > price), reverse=True)
    return reads - sum(savings[:budget])


def hist_quantile(hist, pct):
    total = sum(hist.values())
    if not total:
        raise ValueError("empty observations")
    cumul = 0
    for number, count in sorted(hist.items()):
        cumul += count
        if 100 * cumul >= pct * total:
            return number
    raise AssertionError("invalid distribution")


def evaluate(epochs, budget, model, *, calibrating=False):
    """Keep integer totals over eight seeds, repeating deterministic controls by weight."""
    policies = CONTROLS if calibrating else POLICIES
    totals = {p: Counter() for p in policies}
    hist = {p: Counter() for p in policies}
    rows = []
    oracle = 0
    for ep, epoch in enumerate(epochs):
        for group, events in enumerate(epoch.groups):
            lower = offline_cost(events, budget)
            oracle += lower
            for policy in policies:
                trials = SEEDS if policy in ("p10", "p25", "p50") else 1
                weight = SEEDS // trials
                reads = writes = 0
                for seed in range(trials):
                    key = 1000000 * int(calibrating) + 10000 * ep + 100 * group + seed
                    extra, repairs = run_arm(events, policy, budget, model, key)
                    read_count = sum(extra.values())
                    if read_count + PRICE * repairs < lower:
                        raise AssertionError("beat perfect information")
                    reads += weight * read_count
                    writes += weight * repairs
                    if not calibrating:
                        counts = Counter(extra.values())
                        counts[0] += epoch.requests - len(extra)
                        for count, n in counts.items():
                            hist[policy][count] += weight * n
                totals[policy].update(reads=reads, writes=writes)
                if not calibrating:
                    rows.append((ep + 1, group, policy, reads, writes, lower))

    def cost(p, price=PRICE):
        return totals[p]["reads"] + price * totals[p]["writes"]

    # Ties go to fewer writes, then declaration order.
    best = min(CONTROLS, key=lambda p: (cost(p), totals[p]["writes"]))
    if calibrating:
        return best
    denom = len(epochs) * GROUPS * SEEDS
    stats = {}
    for p in policies:
        stats[p] = {
            "extra_reads": totals[p]["reads"] / denom,
            "writes": totals[p]["writes"] / denom,
            "cost": cost(p) / denom,
            "p99_extra_blocks": hist_quantile(hist[p], 99),
        }
    return stats, best, oracle / (len(epochs) * GROUPS), rows


def analyze(epochs, budget):
    calibration, *test = epochs
    if len(test) != 4:
        raise ValueError("need four evaluation epochs")
    incumbent = evaluate([calibration], budget, {}, calibrating=True)
    stats, best, lower, rows = evaluate(test, budget, fit(calibration))

    def reduction(price, baseline):
        def score(arm):
            return stats[arm]["extra_reads"] + price * stats[arm]["writes"]

        return (
            round((1 - score("cst") / score(baseline)) * 100, 4)
            if score(baseline)
            else None
        )

    result = {
        "frozen": incumbent,
        "best_test_control": best,
        "oracle_cost": lower,
        "reduction_pct_vs_frozen": {str(w): reduction(w, incumbent) for w in RATIOS},
        "reduction_pct_vs_best_test": reduction(PRICE, best),
        "policies": stats,
    }
    return result, rows
