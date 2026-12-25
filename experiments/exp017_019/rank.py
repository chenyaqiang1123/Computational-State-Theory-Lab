"""EXP-017. Separate the price of a common deadline from the loss of ranking."""

from collections import Counter, OrderedDict
from itertools import groupby, product
from random import Random

from experiments.exp014b.policies import offline_cost
from experiments.exp014b.replay import GROUPS, WARM, WINDOW, PrefixLRU
from experiments.exp014c.__main__ import CAPACITY, score
from experiments.exp014d.replay import History

from .source import schedule

CUT = 31
RANKS = ("weighted", "recent", "window_count", "frequency")
ONLINE = ("never", "freq8", "gap8", "gap16", "updated")
GRID = tuple(product((8, 32), (1, 3)))


class Tracked(OrderedDict):
    """Remove a key permanently from the eligible incarnation set on eviction."""

    def popitem(self, last=True):
        pair = super().popitem(last=last)
        if self.live is not None:
            self.live.discard(pair[0])
        return pair


def observe(cache, rows, placement):
    tracker = Tracked(cache.cache)
    tracker.live = set(tracker)
    cache.cache = tracker
    at_cut = set()

    def batches():
        for i, row in enumerate(rows):
            yield row
            if i == CUT:
                at_cut.update(tracker.live)
                tracker.live = None

    epoch = cache.epoch(batches(), placement)
    return epoch, at_cut


def snapshot(events, live):
    stats = {}
    for e in events:
        if e.tick > CUT:
            break
        if e.key not in live:
            continue
        row = stats.setdefault(e.key, [0, 0, 0, 0])
        row[0] += (e.tick + 1) * len(e.requests)
        row[1] = e.tick
        row[2] += len(e.requests)
        row[3] = e.frequency
    return {
        a: sorted(stats, key=lambda k, i=i: -stats[k][i]) for i, a in enumerate(RANKS)
    }


def online(events, arm, budget, price, model):
    if arm not in ONLINE:
        raise ValueError("unknown rule")
    if arm == "never":
        return {}
    ticks, last = {}, {}
    for t, batch in groupby(events, key=lambda e: e.tick):
        if len(ticks) >= budget:
            break
        offers = []
        for e in batch:
            if e.key in ticks:
                continue
            value = e.frequency
            if arm == "updated":
                value = model.get(e.bucket(), 0)
                ok = value > price and (e.exposures >= 2 or e.frequency >= 8)
            elif arm == "freq8":
                ok = value >= 8
            else:
                ok = e.key in last and t - last[e.key] <= int(arm[3:])
            last[e.key] = t
            if ok:
                offers.append((e.key, value))
        offers.sort(key=lambda x: -x[1])
        for key, _ in offers[: budget - len(ticks)]:
            ticks[key] = t
    return ticks


def compare(events, live, model):
    orders = snapshot(events, live)
    after = Counter()
    n = 0
    for e in events:
        n += len(e.requests)
        if e.tick > CUT:
            after[e.key] += len(e.requests)
    future = sorted((after[k] for k in orders["recent"]), reverse=True)
    for budget, price in GRID:
        lower = offline_cost(events, budget, price=price)
        delayed = n - sum(max(0, y - price) for y in future[:budget])
        if delayed < lower:
            raise AssertionError("oracle order")
        row = Counter(lower=lower, delayed=delayed)
        for arm in (*RANKS, *ONLINE):
            if arm in orders:
                ticks = dict.fromkeys(orders[arm][:budget], CUT)
            else:
                ticks = online(events, arm, budget, price, model)
            metrics = score(events, ticks)
            cost = metrics["reads"] + price * metrics["writes"]
            if len(ticks) > budget or cost < (delayed if arm in orders else lower):
                raise AssertionError("infeasible cost")
            row[arm] = cost
            row[arm + "_writes"] = metrics["writes"]
        yield (budget, price), row


def replay(sessions, slots):
    series = list(schedule(sessions, slots))
    start = WARM + WINDOW
    stop = start + (len(series) - start) // WINDOW * WINDOW
    if stop <= start:
        raise ValueError("no complete test window")
    rng = Random(14002)
    largest = max(
        (k for _, rows in series for _, keys in rows for k in keys), default=-1
    )
    placement = [rng.randrange(GROUPS) for _ in range(largest + 1)]
    cache = PrefixLRU(CAPACITY)
    cache.epoch(series[:WARM], placement)
    history = History()
    history.observe_completed(cache.epoch(series[WARM:start], placement))
    windows = []
    totals = {p: Counter() for p in GRID}
    for offset in range(start, stop, WINDOW):
        model = history.snapshot()
        epoch, live = observe(cache, series[offset : offset + WINDOW], placement)
        rows = {p: Counter() for p in GRID}
        for events in epoch.groups:
            for p, row in compare(events, live, model):
                rows[p].update(row)
                totals[p].update(row)
        history.observe_completed(epoch)
        windows.append((epoch.requests, rows))

    def count(items):
        return sum(len(rows) for _, rows in items)

    stats = {
        "batches": len(series),
        "windows": len(windows),
        "warm": count(series[:WARM]),
        "calibration": count(series[WARM:start]),
        "test": count(series[start:stop]),
        "tail": count(series[stop:]),
        "tail_batches": len(series) - stop,
        "grid": {f"{b}/{p}": v for (b, p), v in totals.items()},
    }
    return stats, windows


def verdict(primary):
    win = all(primary["weighted"] < primary[a] for a in RANKS[1:])
    return {
        "H17a": win,
        "H17b": win
        and primary["weighted_writes"] > 0
        and all(primary["weighted"] < primary[a] for a in ONLINE),
    }
