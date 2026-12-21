"""Past-window updates. Each decision uses the same policy-independent reads."""

from collections import Counter
from random import Random

from experiments.exp014b.policies import PRICE, RATIOS, offline_cost, run_arm
from experiments.exp014b.replay import GROUPS, WARM, WINDOW, PrefixLRU
from experiments.exp014c.__main__ import CAPACITY, LIMIT, decide, score

SIMPLE = ("never", "always", "freq2", "freq4", "freq8", "second", "gap8")
FIXED = (*SIMPLE, "cst", "gated")
ARMS = (*FIXED, *(f"updated_{p}" for p in RATIOS))
FIELDS = ("reads", "writes", "no_later")


class History:
    """The same estimator as 014B, with one zero per bucket, not per epoch."""

    def __init__(self):
        self.counts = Counter()
        self.labels = Counter()

    def observe_completed(self, epoch):
        for events in epoch.groups:
            remaining = Counter()
            for e in reversed(events):
                cell = e.bucket()
                self.counts[cell] += 1
                self.labels[cell] += remaining[e.key]
                remaining[e.key] += len(e.requests)

    def snapshot(self):
        return {k: self.labels[k] / (n + 1) for k, n in self.counts.items()}


def fixed_ticks(events, arm, model):
    if arm in ("never", "always", "freq2", "freq4"):
        ticks = {}
        run_arm(events, arm, LIMIT, model, repair_ticks=ticks)
        return ticks
    return decide(events, arm, model)


def cost(stats, price):
    return stats["reads"] + price * stats["writes"]


def select(metrics, price):
    # min preserves declaration order on a double tie.
    return min(SIMPLE, key=lambda a: (cost(metrics[a], price), metrics[a]["writes"]))


def window(epoch, fixed, updated):
    """Aggregate eight distinct counterfactuals within a window."""
    totals = {a: Counter() for a in ARMS}
    lower = Counter()
    for events in epoch.groups:
        for p in RATIOS:
            lower[p] += offline_cost(events, LIMIT, price=p)
        for arm in FIXED:
            totals[arm].update(score(events, fixed_ticks(events, arm, fixed)))
        for p in RATIOS:
            ticks = decide(events, "gated", updated, gate_price=p)
            totals[f"updated_{p}"].update(score(events, ticks))
    for p in RATIOS:
        if any(cost(stats, p) < lower[p] for stats in totals.values()):
            raise AssertionError("cost below the perfect-information minimum")
    return totals, lower


def replay(series):
    stop = WARM + (len(series) - WARM) // WINDOW * WINDOW
    if stop < WARM + 2 * WINDOW:
        raise ValueError("no complete test window")
    rng = Random(14002)
    # IDs are allocated on first observation. New keys cannot change the prefix.
    mx = max((k for _, rows in series for _, path in rows for k in path), default=-1)
    placement = [rng.randrange(GROUPS) for _ in range(mx + 1)]
    cache = PrefixLRU(CAPACITY)
    cache.epoch(series[:WARM], placement)
    start = WARM + WINDOW
    calibration = cache.epoch(series[WARM:start], placement)
    history = History()
    history.observe_completed(calibration)
    frozen = history.snapshot()
    # Evaluate only simple rules on calibration. No fitted predictions scored here.
    control = {a: Counter() for a in SIMPLE}
    for events in calibration.groups:
        for a in SIMPLE:
            control[a].update(score(events, fixed_ticks(events, a, {})))

    records = []
    for pos in range(start, stop, WINDOW):
        snapshot = history.snapshot()
        epoch = cache.epoch(series[pos : pos + WINDOW], placement)
        totals, lower = window(epoch, frozen, snapshot)
        records.append((epoch.requests, totals, lower))
        history.observe_completed(epoch)
    counts = {
        "warmup_requests": sum(len(rs) for _, rs in series[:WARM]),
        "calibration_requests": calibration.requests,
        "test_requests": sum(r[0] for r in records),
        "tail_requests": sum(len(rs) for _, rs in series[stop:]),
        "tail_batches": len(series) - stop,
    }
    return counts, control, records


def summarize(counts, control, records):
    totals = {}
    for arm in ARMS:
        entries = [row[arm] for _, row, _ in records]
        totals[arm] = {f: sum(e[f] for e in entries) for f in FIELDS}
        totals[arm]["zero_write_windows"] = sum(e["writes"] == 0 for e in entries)
    prices = {}
    for p in RATIOS:
        cost_by_arm = {a: cost(totals[a], p) for a in ARMS}
        baseline = select(control, p)
        best = select(totals, p)
        floor = sum(lower[p] for _, _, lower in records)
        prices[str(p)] = {
            "selected": baseline,
            "best_simple_posthoc": best,
            "lower_bound": floor,
            "possible_saving": cost_by_arm["never"] - floor,
            "updated_minus_best": cost_by_arm[f"updated_{p}"] - cost_by_arm[best],
            "rethreshold_minus_fixed_price": cost_by_arm[f"updated_{p}"]
            - cost_by_arm[f"updated_{PRICE}"],
            "cost": cost_by_arm,
        }
    primary = prices[str(PRICE)]
    values = primary["cost"]
    threshold = min(values["freq8"], values[primary["selected"]])

    def passes(candidate, incumbent):
        return (
            primary["possible_saving"] > 0
            and totals[candidate]["writes"] > 0
            and values[candidate] < min(threshold, values[incumbent])
        )

    return {
        **counts,
        "windows": len(records),
        "scenarios": GROUPS * len(records),
        "calibration": control,
        "totals": totals,
        "prices": prices,
        "transfer": passes("gated", "cst"),
        "update": passes(f"updated_{PRICE}", "gated"),
    }
