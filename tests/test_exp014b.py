"""Protocol checks and offline arithmetic verification of the public trace replay."""

import csv
import json
import os
import tempfile
import unittest
from collections import Counter, defaultdict
from itertools import combinations, product
from pathlib import Path

from experiments.exp014b.__main__ import generate
from experiments.exp014b.attribution import diagnose
from experiments.exp014b.figure import render
from experiments.exp014b.policies import (
    BUDGETS,
    CONTROLS,
    POLICIES,
    PRICE,
    SEEDS,
    analyze,
    fit,
    hist_quantile,
    offline_cost,
    run_arm,
)
from experiments.exp014b.replay import (
    CAPACITIES,
    GROUPS,
    TRACES,
    Epoch,
    PrefixLRU,
    Read,
    parse,
    read_trace,
)
from experiments.exp014b.sensitivity import stress

ROOT = Path(__file__).resolve().parents[1] / "experiments" / "exp014b" / "results"


def request(t, keys, length=None):
    return {
        "timestamp": t,
        "input_length": 512 * len(keys) if length is None else length,
        "hash_ids": keys,
    }


class CacheTests(unittest.TestCase):
    def test_input_integrity_and_order(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)
            (path / "conversation_trace.jsonl").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "revision"):
                read_trace(path, "conversation")
        for rows in (
            [request(1, [1]), request(0, [1])],
            [request(1, [1], 513)],
            [request(1, [1, 2]), request(2, [3, 2])],
        ):
            with self.assertRaises(ValueError):
                list(parse(rows))

    def test_equal_times_and_partial_block(self):
        cache = PrefixLRU(4)
        batches = list(
            parse(
                [
                    request(0, [0, 1], 513),
                    request(0, [0, 1], 513),
                    request(1, [0, 1], 513),
                ]
            )
        )
        epoch = cache.epoch(batches, [0, 0])
        self.assertEqual((epoch.requests, epoch.hits, cache.full), (3, 1, 3))
        self.assertEqual(list(cache.cache), [0])
        self.assertEqual(cache.inputs, 1539)

    def test_missing_ancestor_blocks_suffix_credit(self):
        cache = PrefixLRU(3)
        cache.cache[1] = 0
        epoch = cache.epoch(list(parse([request(0, [0, 1])])), [0, 0])
        self.assertEqual((cache.present, epoch.hits), (1, 0))
        self.assertFalse(any(epoch.groups))

    def test_eviction_recreation_is_healthy(self):
        cache = PrefixLRU(1)
        cache.epoch([(0, [(512, (0,))])], [0, 0])
        e = cache.epoch(
            list(parse([request(i, [k]) for i, k in enumerate([0, 1, 0, 0])])), [0, 0]
        )
        self.assertEqual(e.hits, 2)
        self.assertEqual(len(e.groups[0]), 1)
        self.assertEqual(e.groups[0][0].tick, 0)
        self.assertEqual(len(cache.cache), 1)


class ControlTests(unittest.TestCase):
    def test_repair_after_batch_only_and_hard_budget(self):
        events = [
            Read(t, k, 0, t + 1, (t + 1) * 2, [t * 2, t * 2 + 1])
            for t in range(3)
            for k in range(2)
        ]
        extra, writes = run_arm(events, "always", 1, {})
        self.assertEqual((sum(extra.values()), writes), (8, 1))
        self.assertEqual((extra[0], extra[1]), (2, 2))
        for policy in POLICIES:
            extra, writes = run_arm(events, policy, 0, {})
            self.assertEqual((sum(extra.values()), writes), (12, 0))

    def test_cst_bound_and_no_future_access(self):
        first = Read(0, 0, 1, 1, 2, [0])
        second = Read(1, 0, 1, 2, 3, [1])
        self.assertEqual(run_arm([first], "cst", 1, {first.bucket(): 3})[1], 0)
        self.assertEqual(
            run_arm([first, second], "cst", 1, {first.bucket(): 4}),
            (Counter({0: 1}), 1),
        )
        self.assertEqual(
            run_arm([first, second], "cst", 1, {}), (Counter({0: 1, 1: 1}), 0)
        )
        model = fit(Epoch([[first, second]], 2, 2, 1))
        self.assertEqual(model[first.bucket()], 0.5)
        self.assertEqual(model[second.bucket()], 0)

    def test_calibration_does_not_select_on_test(self):
        a = Epoch(
            [[Read(0, 0, 0, 1, 1, [0])]] + [[] for _ in range(GROUPS - 1)], 1, 1, 1
        )
        b = Epoch(
            [[Read(t, 0, 0, t + 1, t + 1, [t]) for t in range(30)]]
            + [[] for _ in range(GROUPS - 1)],
            30,
            30,
            1,
        )
        result, _ = analyze([a, b, b, b, b], 32)
        self.assertEqual(result["frozen"], "never")
        self.assertNotEqual(result["best_test_control"], "never")

    def test_oracle_matches_exhaustive_first_read_decisions(self):
        counts = [(1, 2, 3), (1, 7, 8), (9, 0, 1)]
        events = [
            Read(t, k, 0, 1, 1, list(range(n)))
            for t in range(3)
            for k, v in enumerate(counts)
            if (n := v[t])
        ]
        for cap in (0, 1, 2, 3):
            expected = min(
                sum(c[0] if j in subset else sum(c) for j, c in enumerate(counts))
                + 3 * len(subset)
                for size in range(cap + 1)
                for subset in combinations(range(3), size)
            )
            self.assertEqual(offline_cost(events, cap), expected)
        self.assertEqual(hist_quantile({0: 99, 2: 1}, 99), 0)


class ArchiveTests(unittest.TestCase):
    def test_recompute_all_costs_from_pairs(self):
        data = json.loads((ROOT / "summary.json").read_text())
        with (ROOT / "pairs.csv").open(newline="") as source:
            rows = list(csv.DictReader(source))
        observed = defaultdict(dict)
        for row in rows:
            key = row["trace"], row["blocks"], row["budget"], row["policy"]
            incident = int(row["window"]), int(row["group"])
            self.assertNotIn(incident, observed[key])
            r, w, lower = (
                int(row[k]) for k in ("read_sum8", "write_sum8", "oracle_cost")
            )
            if row["budget"] != "unlimited":
                self.assertLessEqual(w, int(row["budget"]) * SEEDS)
            self.assertGreaterEqual(r + PRICE * w, lower * SEEDS)
            observed[key][incident] = r, w, lower
        expected = set(
            product(
                TRACES,
                map(str, CAPACITIES),
                [str(b) if b else "unlimited" for b in BUDGETS],
                POLICIES,
            )
        )
        self.assertEqual(set(observed), expected)
        for key, scenarios in observed.items():
            trace, blocks, budget, policy = key
            self.assertEqual(set(scenarios), set(product(range(1, 5), range(GROUPS))))
            reads, writes, lower = map(sum, zip(*scenarios.values()))
            summary = data[trace][blocks]["repair"][budget]
            arm = summary["policies"][policy]
            d = len(scenarios) * SEEDS
            self.assertEqual(
                (reads / d, writes / d, (reads + PRICE * writes) / d),
                (arm["extra_reads"], arm["writes"], arm["cost"]),
            )
            self.assertEqual(lower / len(scenarios), summary["oracle_cost"])
            for price in (1, 3, 10):

                def rescore(p, summary=summary, price=price):
                    m = summary["policies"][p]
                    return m["extra_reads"] + price * m["writes"]

                self.assertIn(summary["frozen"], CONTROLS)
                self.assertEqual(
                    round(100 * (1 - rescore("cst") / rescore(summary["frozen"])), 4),
                    summary["reduction_pct_vs_frozen"][str(price)],
                )

    def test_attribution_matches_independent_totals(self):
        data = json.loads((ROOT / "summary.json").read_text())
        effects = json.loads((ROOT / "attribution.json").read_text())
        for name in TRACES:
            primary = data[name]["16384"]["repair"]["32"]["policies"]
            for metric in ("cost", "extra_reads", "writes"):
                self.assertEqual(
                    sum(row[metric + "_delta"] for row in effects[name].values()),
                    primary["cst"][metric] - primary["freq8"][metric],
                )
            for policy in ("cst", "freq8"):
                omitted = "freq8_only" if policy == "cst" else "cst_only"
                self.assertEqual(
                    sum(v["keys"] for k, v in effects[name].items() if k != omitted),
                    primary[policy]["writes"],
                )

    def test_rendered_figure(self):
        self.assertEqual(render(), (ROOT / "cost.svg").read_text())

    def test_primary_mapping_matches_sensitivity(self):
        data = json.loads((ROOT / "summary.json").read_text())
        scenarios = json.loads((ROOT / "placement.json").read_text())
        for name in TRACES:
            primary = data[name]["16384"]["repair"]["32"]
            self.assertEqual(
                primary["reduction_pct_vs_frozen"],
                scenarios[name]["14002"]["cost_reduction_pct"],
            )
            self.assertEqual(primary["frozen"], "freq8")

    @unittest.skipUnless(
        os.environ.get("CST_MOONCAKE_TRACES"), "optional full replay with pinned inputs"
    )
    def test_external_replay(self):
        source = Path(os.environ["CST_MOONCAKE_TRACES"])
        self.assertEqual(
            diagnose(source), json.loads((ROOT / "attribution.json").read_text())
        )
        data, rows = generate(source)
        self.assertEqual(data, json.loads((ROOT / "summary.json").read_text()))
        with (ROOT / "pairs.csv").open(newline="") as f:
            self.assertEqual([list(map(str, r)) for r in rows], list(csv.reader(f))[1:])
        self.assertEqual(
            stress(source), json.loads((ROOT / "placement.json").read_text())
        )
