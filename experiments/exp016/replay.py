"""Rolling fixed-window evaluation and comparison against archived 014D outputs."""

import csv
from collections import Counter
from itertools import product
from pathlib import Path
from random import Random

from experiments.exp014b.replay import GROUPS, WARM, WINDOW, PrefixLRU
from experiments.exp014c.__main__ import CAPACITY
from experiments.exp014d.replay import FIELDS

from .policy import ARMS, PREDICTORS, History, bids, describe, predict, scenario

BUDGETS = (8, 32)
FIXED = (1000, 3000, 10000)
ROOT = Path(__file__).parent


def prior_windows():
    with (ROOT.parent / "exp014d/results/windows.csv").open() as f:
        return {(r["trace"], int(r["window"])): r for r in csv.DictReader(f)}


def check_prior(reference, count, grid):
    if int(reference["requests"]) != count:
        raise AssertionError("window mismatch")
    for p in FIXED:
        result = grid[32, p]
        if int(reference[f"oracle_{p // 1000}"]) * 1000 != result["lower_milli"]:
            raise AssertionError("oracle regression")
        for name in ("never", "gap8", "freq8", "old"):
            previous = f"updated_{p // 1000}" if name == "old" else name
            for k in FIELDS:
                if int(reference[previous + "_" + k]) != result[name + "_" + k]:
                    raise AssertionError(f"014D mismatch: {name}/{k}")


def evaluate(current, previous, history, prices):
    model = history.snapshot()
    predictions = [[predict(e, model) for e in g] for g in current]
    grid = {point: Counter() for point in product(BUDGETS, prices)}
    for group, predicted, past in zip(current, predictions, previous, strict=True):
        if not group:
            continue
        book = bids(past, model, max(BUDGETS))
        for point, metrics, floor in scenario(group, predicted, book, BUDGETS, prices):
            row = grid[point]
            row["lower_milli"] += floor
            for arm, values in metrics.items():
                for field in FIELDS:
                    row[arm + "_" + field] += values[field]
    errors = history.observe(current, predictions)
    return grid, errors


def breakdown(counter, price):
    result = {"lower_milli": counter["lower_milli"]}
    for arm in ARMS:
        row = {k: counter[arm + "_" + k] for k in FIELDS}
        row["cost_milli"] = row["reads"] * 1000 + row["writes"] * price
        result[arm] = row
    return result


def replay(name, series, price, reference=None):
    if price <= 0:
        raise ValueError("nonpositive write price")
    begin = WARM + WINDOW
    stop = begin + ((len(series) - begin) // WINDOW) * WINDOW
    if stop <= begin:
        raise ValueError("no test windows")
    prices = tuple(dict.fromkeys((price, *FIXED)))
    rng = Random(14002)
    mx = max((k for _, rs in series for _, path in rs for k in path), default=-1)
    placement = [rng.randrange(GROUPS) for _ in range(mx + 1)]
    cache = PrefixLRU(CAPACITY)
    cache.epoch(series[:WARM], placement)
    history = History()

    def window(start):
        epoch = cache.epoch(series[start : start + WINDOW], placement)
        return epoch.requests, [list(describe(g)) for g in epoch.groups]

    _, previous = window(WARM)
    history.observe(previous)
    total = {point: Counter() for point in product(BUDGETS, prices)}
    errors = Counter()
    windows = []
    for i, pos in enumerate(range(begin, stop, WINDOW)):
        count, current = window(pos)
        grid, loss = evaluate(current, previous, history, prices)
        if reference is not None:
            check_prior(reference[name, i], count, grid)
        for point, metrics in grid.items():
            total[point].update(metrics)
        errors.update(loss)
        windows.append((i, count, loss, grid[8, price]))
        previous = current

    def requests(rows):
        return sum(len(rs) for _, rs in rows)

    n = errors["events"]
    losses = {
        arm: {
            stat: round(errors[arm + "_" + metric] / n, 6) if n else None
            for metric, stat in (("se", "mse"), ("ae", "mae"))
        }
        for arm in PREDICTORS
    }
    stats = {
        "warm": requests(series[:WARM]),
        "calibration": requests(series[WARM:begin]),
        "test": requests(series[begin:stop]),
        "tail": requests(series[stop:]),
        "tail_batches": len(series) - stop,
        "windows": len(windows),
        "events": n,
        "loss": losses,
        "grid": {f"{b}/{p}": breakdown(row, p) for (b, p), row in total.items()},
    }
    return stats, windows
