"""Online prediction and control. Only completed windows supply labels or bids."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from heapq import nlargest
from itertools import groupby

from experiments.exp014b.replay import WINDOW, Read
from experiments.exp014c.__main__ import score

PREDICTORS = ("old", "no_gap", "no_life", "full")
ARMS = ("never", "gap8", "freq8", *PREDICTORS, "reserve")


@dataclass(frozen=True)
class Event:
    read: Read
    gap: int | None
    cells: tuple

    @property
    def gate(self):
        return self.read.frequency >= 8 or self.read.exposures >= 2


def describe(reads):
    last = {}
    for e in reads:
        gap = e.tick - last[e.key] if e.key in last else None
        if not 0 <= e.tick < WINDOW or (gap is not None and gap <= 0):
            raise ValueError("invalid exposure")
        last[e.key] = e.tick
        g = 0 if gap is None else 1 if gap <= 2 else 2 if gap <= 8 else 3
        t = (WINDOW - 1 - e.tick) // (WINDOW // 4)
        c = e.bucket()
        yield Event(e, gap, (c, (c, t), (c, g), (c, g, t)))


class History:
    def __init__(self):
        self.count = [Counter() for _ in PREDICTORS]
        self.total = [Counter() for _ in PREDICTORS]

    def observe(self, groups, predicted=None):
        # Called only after all decisions. Score every event irrespective of writes.
        error = Counter()
        for i, group in enumerate(groups):
            future = Counter()
            for j in range(len(group) - 1, -1, -1):
                item = group[j]
                e = item.read
                y = future[e.key]
                future[e.key] += len(e.requests)
                error["events"] += 1
                for k, cell in enumerate(item.cells):
                    self.count[k][cell] += 1
                    self.total[k][cell] += y
                    if predicted is not None:
                        d = predicted[i][j][k] - y
                        name = PREDICTORS[k]
                        error[name + "_se"] += d * d
                        error[name + "_ae"] += abs(d)
        return error

    def snapshot(self):
        values = [
            {key: self.total[0][key] / (n + 1) for key, n in self.count[0].items()}
        ]
        for i in range(1, len(PREDICTORS)):
            values.append(
                {
                    key: (self.total[i][key] + 8 * values[0][key[0]]) / (n + 8)
                    for key, n in self.count[i].items()
                }
            )
        return values


def predict(item, model):
    prior = model[0].get(item.cells[0], 0)
    return (prior, *(model[i].get(item.cells[i], prior) for i in range(1, len(model))))


def bids(previous, model, max_budget):
    """For any t, price distinct offers after t from the previous window alone."""
    peaks, table = {}, {}
    prior = iter(reversed(previous))
    item = next(prior, None)
    highest = []
    for tick in reversed(range(WINDOW)):
        changed = False
        while item is not None and item.read.tick > tick:
            key = item.read.key
            if item.gate:
                value = predict(item, model)[-1]
                if value > peaks.get(key, 0):
                    peaks[key] = value
                    changed = True
            item = next(prior, None)
        if changed:
            highest = nlargest(max_budget, peaks.values())
        table[tick] = highest
    return table


def offers(items, predictions):
    # Stable ties in input order. Scores and gates never depend on a repair.
    result = {a: [] for a in ARMS if a not in ("never", "reserve")}
    for tick, batch in groupby(
        zip(items, predictions, strict=True), key=lambda x: x[0].read.tick
    ):
        choices = defaultdict(list)
        for item, estimates in batch:
            e = item.read
            if item.gap is not None and item.gap <= 8:
                choices["gap8"].append((e.key, e.frequency))
            if e.frequency >= 8:
                choices["freq8"].append((e.key, e.frequency))
            if item.gate:
                for name, value in zip(PREDICTORS, estimates):
                    choices[name].append((e.key, value))
        for name, rows in choices.items():
            result[name].append((tick, sorted(rows, key=lambda x: -x[1])))
    return result


def decide(candidates, budget, price, bid_table=None):
    if budget < 0 or price < 0:
        raise ValueError("negative budget or price")
    chosen = {}
    for tick, batch in candidates:
        free = budget - len(chosen)
        if not free:
            break
        cutoff = price
        if bid_table is not None and len(bid_table[tick]) >= free:
            cutoff += max(0, bid_table[tick][free - 1] - price) / 2
        for key, value in batch:
            if value <= cutoff:
                break
            if key not in chosen:
                chosen[key] = tick
                if len(chosen) == budget:
                    break
    return chosen


def lower(reads, budget, milli):
    later = Counter()
    total = 0
    for e in reads:
        total += len(e.requests)
        if e.key in later:
            later[e.key] += len(e.requests)
        else:
            later[e.key] = 0
    return 1000 * total - sum(
        max(0, 1000 * n - milli) for n in nlargest(budget, later.values())
    )


def scenario(items, predictions, book, budgets, prices):
    reads = [item.read for item in items]
    candidates = offers(items, predictions)
    never = score(reads, {})
    for budget in budgets:
        fixed = {
            a: score(reads, decide(candidates[a], budget, 0)) for a in ("gap8", "freq8")
        }
        for milli in prices:
            metrics = dict(never=never, **fixed)
            for arm in (*PREDICTORS, "reserve"):
                reserve = arm == "reserve"
                ticks = decide(
                    candidates["full" if reserve else arm],
                    budget,
                    milli / 1000,
                    book if reserve else None,
                )
                metrics[arm] = score(reads, ticks)
            floor = lower(reads, budget, milli)
            for stats in metrics.values():
                if (
                    stats["writes"] > budget
                    or 1000 * stats["reads"] + milli * stats["writes"] < floor
                ):
                    raise AssertionError("budget or oracle violation")
            yield (budget, milli), metrics, floor
