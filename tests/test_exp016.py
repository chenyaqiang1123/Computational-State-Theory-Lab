import csv
import itertools
import json
import os
import tempfile
import unittest
from collections import Counter
from hashlib import sha256
from pathlib import Path

from experiments.exp014b.replay import Read
from experiments.exp015.analyze import price
from experiments.exp016.__main__ import (
    ERRORS,
    HEADER,
    METRICS,
    ROOT,
    SESSIONS,
    agent_input,
    generate,
    replay,
    verdict,
)
from experiments.exp016.agent import BLOCK, derive, read, schedule
from experiments.exp016.policy import (
    History,
    bids,
    decide,
    describe,
    lower,
    offers,
    predict,
    score,
)
from experiments.exp016.replay import ARMS, PREDICTORS, breakdown


def samples():
    return [
        Read(0, 1, 9, 1, 11, [0, 1]),
        Read(2, 1, 9, 2, 12, [2]),
        Read(2, 2, 0, 1, 1, [2]),
        Read(10, 1, 9, 3, 14, [3, 4]),
        Read(11, 2, 0, 2, 2, [5]),
    ]


class Policies(unittest.TestCase):
    def test_later_batches_only_all_requests_and_zeros(self):
        group = list(describe(samples()))
        hist = History()
        label = hist.observe([group], [[(0, 0, 0, 0)] * 5])
        self.assertEqual(label["events"], 5)
        self.assertEqual(label["old_se"], 9 + 4 + 1)
        self.assertEqual(label["old_ae"], 6)
        self.assertEqual(predict(group[0], hist.snapshot())[0], 3 / 2)
        self.assertEqual(score(samples(), {1: 0})["reads"], 4)

    def test_features_and_gates(self):
        records = list(describe(samples() + [Read(199, 2, 0, 3, 3, [6])]))
        self.assertEqual(
            [x.cells[-1][1:] for x in records],
            [(0, 3), (1, 3), (0, 3), (2, 3), (3, 3), (3, 0)],
        )
        self.assertFalse(records[2].gate)
        with self.assertRaises(ValueError):
            list(describe([samples()[0]] * 2))
        with self.assertRaises(ValueError):
            decide([], 1, -1)

    def test_reserve_excludes_current_tick_and_duplicate_bids(self):
        group = list(describe(samples()))
        model = [{x.cells[0]: 10 for x in group}, {}, {}, {}]
        book = bids(group, model, 2)
        self.assertEqual(book[0], [10, 10])
        self.assertEqual(book[2], [10, 10])
        self.assertEqual(book[10], [10])
        self.assertEqual(book[11], [])
        choices = [(0, [(1, 6)]), (11, [(2, 6)])]
        self.assertEqual(decide(choices, 1, 2), {1: 0})
        self.assertEqual(decide(choices, 1, 2, book), {2: 11})
        self.assertEqual(decide(choices, 0, 2, book), {})

    def test_unseen_future_does_not_change_decisions(self):
        prev = list(describe(samples()))
        hist = History()
        hist.observe([prev])
        model = hist.snapshot()
        table = bids(prev, model, 2)

        def plan(rows):
            events = list(describe(rows))
            candidates = offers(events, [predict(x, model) for x in events])
            ticks = decide(candidates["full"], 2, 0.1, table)
            return {k: t for k, t in ticks.items() if t <= 2}

        self.assertTrue(plan(samples()[:3]))
        self.assertEqual(plan(samples()[:3]), plan(samples()))
        self.assertEqual(model, hist.snapshot())

    def test_exhaustive_oracle(self):
        events = samples()
        for n in (0, 1, 2):
            for p in (549, 1000, 3000, 10000):
                costs = []
                for a, b in itertools.product((None, 0, 2, 10), (None, 2, 11)):
                    chosen = {k: t for k, t in ((1, a), (2, b)) if t is not None}
                    if len(chosen) <= n:
                        row = score(events, chosen)
                        costs.append(1000 * row["reads"] + p * row["writes"])
                self.assertEqual(lower(events, n, p), min(costs))


class Source(unittest.TestCase):
    def test_rewritten_prefix_and_interleaving(self):
        msg = lambda x: [{"role": "user", "content": x * BLOCK}]
        rows = [
            {"session_id": s, "input": msg(x), "output_length": 2, "pre_gap": g}
            for s, x, g in [(1, "甲", 0), (2, "甲", 0), (1, "乙", 0.2), (2, "甲", 0)]
        ]
        derived = list(derive(rows))
        self.assertEqual([r[1] for r in derived], [0, 0, 0, 3])
        series = list(
            schedule([[r[1:] for r in derived if r[0] == i] for i in range(2)], 2)
        )
        self.assertEqual([t for t, _ in series], [0, 140, 340])
        self.assertEqual(series[0][1][1], series[1][1][0])
        self.assertNotEqual(series[0][1][0], series[2][1][0])
        self.assertNotEqual(series[0][1][0], series[0][1][1])

    def test_impossible_shared_count(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "input"
            path.write_text("session,shared,blocks,wait_ms,output_tokens\n0,1,1,0,0\n")
            with self.assertRaises(ValueError):
                read(path)

    def test_exact_session_shape(self):
        ss = agent_input()
        self.assertEqual((len(ss), sum(map(len, ss))), (767, 24880))
        self.assertEqual(
            sha256((ROOT / "results/sessions.csv").read_bytes()).hexdigest(), SESSIONS
        )


class Regression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads((ROOT / "results/summary.json").read_text())
        cls.traces = cls.report["traces"]
        with (ROOT / "results/windows.csv").open() as f:
            reader = csv.DictReader(f)
            cls.rows = list(reader)
            if reader.fieldnames != HEADER:
                raise AssertionError("wrong window schema")

    def test_every_archived_window_and_price(self):
        p = price()
        self.assertEqual(self.report["milli_reads"], p)
        self.assertEqual(self.report["passed"], verdict(self.traces, p))
        self.assertEqual(
            self.report["passed"], {"H16a": True, "H16b": False, "transfer": True}
        )
        self.assertEqual(set(self.traces), {r["trace"] for r in self.rows})
        for name, t in self.traces.items():
            rows = [r for r in self.rows if r["trace"] == name]
            self.assertEqual(
                [int(r["window"]) for r in rows], list(range(t["windows"]))
            )
            self.assertEqual(sum(int(r["requests"]) for r in rows), t["test"])
            self.assertEqual(sum(int(r["events"]) for r in rows), t["events"])
            for a in PREDICTORS:
                for suffix in ("ae", "se"):
                    mean = sum(float(r[a + "_" + suffix]) for r in rows) / t["events"]
                    self.assertAlmostEqual(
                        mean, t["loss"][a]["m" + suffix], delta=0.00000051
                    )
            counts = Counter({k: sum(int(r[k]) for r in rows) for k in METRICS})
            self.assertEqual(breakdown(counts, p), t["grid"][f"8/{p}"])
            self.assertEqual(len(t["grid"]), 8)
            for point, grid in t["grid"].items():
                budget, milli = map(int, point.split("/"))
                for a in ARMS:
                    x = grid[a]
                    self.assertLessEqual(x["no_later"], x["writes"])
                    self.assertLessEqual(x["writes"], 8 * budget * t["windows"])
                    self.assertEqual(
                        x["cost_milli"], 1000 * x["reads"] + milli * x["writes"]
                    )
                    self.assertGreaterEqual(x["cost_milli"], grid["lower_milli"])

    def test_fresh_primary_replay(self):
        fresh, windows = replay("agent16", list(schedule(agent_input(), 16)), price())
        self.assertEqual(fresh, self.traces["agent16"])
        archived = [r for r in self.rows if r["trace"] == "agent16"]
        for (i, q, error, metrics), r in zip(windows, archived, strict=True):
            self.assertEqual((int(r["window"]), int(r["requests"])), (i, q))
            for k in METRICS:
                self.assertEqual(metrics[k], int(r[k]))
            for k in ERRORS:
                self.assertAlmostEqual(error[k], float(r[k]), delta=1e-7)

    @unittest.skipUnless(
        os.environ.get("CST_BAILIAN_TRACES") and os.environ.get("CST_MOONCAKE_TRACES"),
        "set both public trace directories for the full replay",
    )
    def test_all_nine_panels_from_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            output = Path(d) / "replay"
            generate(
                Path(os.environ["CST_BAILIAN_TRACES"]),
                Path(os.environ["CST_MOONCAKE_TRACES"]),
                output,
            )
            for name in ("windows.csv", "summary.json"):
                self.assertEqual(
                    (ROOT / "results" / name).read_bytes(), (output / name).read_bytes()
                )
