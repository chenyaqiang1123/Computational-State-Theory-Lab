"""Counterexamples for prefix identity, chronological updates, and archived costs."""

import csv
import json
import os
import unittest
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory

from experiments.exp014b.policies import RATIOS, fit, offline_cost
from experiments.exp014b.replay import GROUPS, WARM, WINDOW, Epoch, Read
from experiments.exp014c.__main__ import decide
from experiments.exp014d.__main__ import generate
from experiments.exp014d.diagnose import compare, diagnose
from experiments.exp014d.replay import ARMS, FIELDS, History, replay, summarize
from experiments.exp014d.trace import FILES, batches, load

ARCHIVE = Path(__file__).resolve().parents[1] / "experiments/exp014d/results"


class BailianTests(unittest.TestCase):
    def test_prefix_is_parent_and_all_32_identifiers(self):
        def row(ts, ids, n=1024):
            return {"timestamp": ts, "hash_ids": ids, "input_length": n}

        a = [0] * 32
        b = [1] + [0] * 31
        c = [2] * 32
        data = list(
            batches(
                [
                    row(0, a + c),
                    row(0, b + c),
                    row(1, a + c),
                    row(2, a + c, 1023),
                    row(3, a, 511),
                ]
            )
        )
        self.assertEqual(data[0], (0, [(1024, (0, 1)), (1024, (2, 3))]))
        self.assertEqual(data[1][1], [(1024, (0, 1))])
        self.assertEqual(data[2][1], [(1023, (0,))])
        self.assertEqual(data[3][1], [(511, ())])
        for bad in ([row(1, a)], [row(1, a + c), row(0, a + c)], [row(1, [-1] * 64)]):
            with self.assertRaises(ValueError):
                list(batches(bad))

    def test_wrong_file_is_rejected_before_replay(self):
        with TemporaryDirectory() as root:
            (Path(root) / "qwen_traceA_blksz_16.jsonl").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "digest"):
                load(Path(root), "traceA")

    def test_fit_counts_only_future_batches_and_smooths_once(self):
        events = [Read(1, 0, 7, 1, 9, [0, 1]), Read(3, 0, 7, 2, 17, list(range(8)))]
        ep = Epoch([events], 10, 10, 1)
        history = History()
        history.observe_completed(ep)
        fixed = history.snapshot()
        self.assertEqual(fixed, fit(ep))
        self.assertEqual(fixed[events[0].bucket()], 4)
        self.assertEqual(fixed[events[1].bucket()], 0)
        history.observe_completed(ep)
        self.assertEqual(history.snapshot()[events[0].bucket()], 16 / 3)
        self.assertEqual(fixed[events[0].bucket()], 4)
        for price, expected, floor in (
            (1, {0: 1}, 3),
            (3, {0: 1}, 5),
            (4, {}, 6),
            (10, {}, 10),
        ):
            self.assertEqual(decide(events, "gated", fixed, gate_price=price), expected)
            self.assertEqual(offline_cost(events, 32, price=price), floor)

    def test_first_window_and_future_invariance(self):
        prefix = [(i, [(512, (0,))]) for i in range(WARM + 2 * WINDOW)]
        suffix = [(len(prefix) + i, [(512, (1 + i,))]) for i in range(WINDOW)]
        _, ctl, first = replay(prefix)
        _, second_ctl, both = replay(prefix + suffix)
        self.assertEqual(ctl, second_ctl)
        self.assertEqual(first, both[:1])
        self.assertEqual(first[0][1]["updated_3"], first[0][1]["gated"])
        self.assertGreater(first[0][1]["updated_3"]["writes"], 0)

    def test_rebuild_every_total_and_verdict(self):
        saved = json.loads((ARCHIVE / "summary.json").read_text())
        seen = set()
        with (ARCHIVE / "windows.csv").open() as f:
            for name, rows in groupby(csv.DictReader(f), key=lambda r: r["trace"]):
                self.assertNotIn(name, seen)
                seen.add(name)
                t = saved["traces"][name]
                count, ticks, _ = FILES[name]
                records = []
                for i, r in enumerate(rows):
                    self.assertEqual(int(r["window"]), i)
                    metrics = {a: {k: int(r[f"{a}_{k}"]) for k in FIELDS} for a in ARMS}
                    lower = {p: int(r[f"oracle_{p}"]) for p in RATIOS}
                    for m in metrics.values():
                        self.assertTrue(
                            0 <= m["no_later"] <= m["writes"] <= 32 * GROUPS
                        )
                        self.assertTrue(
                            m["writes"] <= m["reads"] <= metrics["never"]["reads"]
                        )
                        for p in RATIOS:
                            self.assertGreaterEqual(
                                m["reads"] + p * m["writes"], lower[p]
                            )
                    records.append((int(r["requests"]), metrics, lower))
                self.assertEqual(records[0][1]["updated_3"], records[0][1]["gated"])
                windows, tail = divmod(ticks - WARM - WINDOW, WINDOW)
                self.assertEqual(len(records), windows)
                counts = {
                    k: t[k]
                    for k in (
                        "warmup_requests",
                        "calibration_requests",
                        "tail_requests",
                    )
                }
                counts["test_requests"] = sum(row[0] for row in records)
                self.assertEqual(sum(counts.values()), count)
                counts["tail_batches"] = tail
                self.assertEqual(summarize(counts, t["calibration"], records), t)
        self.assertEqual(seen, set(FILES))
        self.assertEqual(saved["passed"], {"transfer": False, "update": False})
        for k in saved["passed"]:
            self.assertEqual(
                saved["passed"][k], all(t[k] for t in saved["traces"].values())
            )
        self.assertEqual(
            {n for n, t in saved["traces"].items() if t["update"]},
            {"traceB", "thinking", "coder"},
        )
        self.assertEqual(
            {n for n, t in saved["traces"].items() if t["transfer"]},
            {"traceB", "coder"},
        )

    def test_paired_price_diagnostic(self):
        saved = json.loads((ARCHIVE / "summary.json").read_text())["traces"]
        for name, comparisons in diagnose().items():
            values = saved[name]["prices"]["3"]["cost"]
            for arm, result in comparisons.items():
                self.assertEqual(
                    sum(result["wins_ties_losses"]), saved[name]["windows"]
                )
                self.assertEqual(
                    result["cost_delta"], values["updated_3"] - values[arm]
                )
            self.assertEqual(
                comparisons["gap8"]["equal_cost_price"] > 3, name == "coder"
            )
        self.assertIsNone(compare([], "gated")["equal_cost_price"])

    @unittest.skipUnless(
        os.environ.get("CST_BAILIAN_TRACES"), "optional replay of four pinned traces"
    )
    def test_all_traces(self):
        with TemporaryDirectory() as d:
            out = Path(d) / "result"
            generate(Path(os.environ["CST_BAILIAN_TRACES"]), out)
            for f in ("summary.json", "windows.csv"):
                self.assertEqual((out / f).read_bytes(), (ARCHIVE / f).read_bytes())
