"""Check holdout integrity, regression equivalence, and units of the public audit."""

import json
import os
import unittest
from pathlib import Path

from experiments.exp014b.replay import Read
from experiments.exp014c.__main__ import ARMS, decide, generate, score, visibility
from experiments.exp014c.crosschecks import (
    PATTERN,
    ROOT,
    clocks,
    compute,
    flash_chunk,
    mimic_config,
    prefix_price_saving,
    request_mix,
)


def archive(name):
    return json.loads((ROOT / "results" / (name + ".json")).read_text())


class DecisionTests(unittest.TestCase):
    def test_gate_counts_batches_and_obeys_strict_benefit_threshold(self):
        a = Read(1, 2, 0, 1, 7, list(range(7)))
        b = Read(14, 2, 0, 2, 8, [7])
        d = Read(20, 2, 0, 3, 9, [8])
        events = [a, b, d]
        model = {e.bucket(): 4 for e in events}
        self.assertEqual(decide(events, "gated", model), {2: 14})
        self.assertEqual(decide(events, "second", {}), {2: 14})
        self.assertEqual(decide(events, "gap8", {}), {2: 20})
        self.assertEqual(decide(events, "gated", dict.fromkeys(model, 3)), {})
        self.assertEqual(
            score(events, {2: 14}), {"reads": 8, "writes": 1, "no_later": 0}
        )
        self.assertEqual(score(events, {2: 20})["no_later"], 1)
        a.frequency = 8
        self.assertEqual(decide(events, "gated", model), {2: 1})

    def test_priority_and_cap(self):
        events = [Read(1, i, 0, 2, i + 2, [i]) for i in range(34)]
        self.assertEqual(set(decide(events, "second", {})), set(range(2, 34)))
        self.assertEqual(
            set(decide(events, "gated", {events[0].bucket(): 5})), set(range(32))
        )

    def test_tied_times(self):
        data = visibility([(0, [(512, (0,)), (512, (0,))])])
        self.assertEqual(data["batch_hit_tokens"], 0)
        self.assertEqual(data["serial_hit_tokens"], 512)
        self.assertEqual(data["distinct_within_batches"], 1)

    def test_pair_totals_and_regressions(self):
        data = archive("summary")
        raw = archive("pairs")
        baseline = json.loads(
            (ROOT.parent / "exp014b/results/summary.json").read_text()
        )
        self.assertEqual(set(raw), {"conversation", "toolagent", "synthetic"})
        for name, windows in raw.items():
            self.assertEqual(len(windows), 18 if name == "synthetic" else 4)
            self.assertTrue(all(len(window) == 8 for window in windows))
            for arm in ARMS:
                summary = data[name]["metrics"][arm]
                rows = [scenario[arm] for window in windows for scenario in window]
                self.assertTrue(
                    all(0 <= idle <= w <= 32 and r >= w for r, w, idle in rows)
                )
                self.assertEqual(len(rows), data[name]["scenarios"])
                for col, field in enumerate(("reads", "writes", "no_later")):
                    self.assertEqual(
                        sum(r[col] for r in rows) / len(rows), summary[field]
                    )
                for weight in (1, 3, 10):
                    self.assertEqual(
                        sum(r + weight * w for r, w, _ in rows) / len(rows),
                        summary["cost"][str(weight)],
                    )
                if name in baseline and arm in ("freq8", "cst"):
                    old = baseline[name]["16384"]["repair"]["32"]["policies"][arm]
                    self.assertEqual(
                        (old["cost"], old["extra_reads"], old["writes"]),
                        (summary["cost"]["3"], summary["reads"], summary["writes"]),
                    )
        self.assertEqual(data["synthetic"]["metrics"]["gated"]["writes"], 0)
        self.assertEqual(
            data["synthetic"]["metrics"]["gated"], data["synthetic"]["metrics"]["cst"]
        )
        self.assertFalse(data["passed"])

    @unittest.skipUnless(
        os.environ.get("CST_MOONCAKE_TRACES"),
        "optional replay of all three pinned traces",
    )
    def test_pinned_replay(self):
        self.assertEqual(
            generate(Path(os.environ["CST_MOONCAKE_TRACES"])),
            (archive("summary"), archive("pairs")),
        )


class EvidenceTests(unittest.TestCase):
    def test_numerical_examples(self):
        data = compute()
        self.assertEqual(data, archive("crosschecks"))
        self.assertEqual(len(data), 9)
        self.assertEqual(
            data["google"]["printed_total"], data["google"]["prompt_plus_candidates"]
        )
        self.assertNotEqual(
            data["google"]["printed_total"], data["google"]["if_cached_excluded"]
        )
        self.assertEqual(data["deepseek"]["stored_window_B"], 1415040)
        self.assertAlmostEqual(data["glm"]["prefill_speedup"][-1], 1.82, places=2)
        self.assertEqual(data["kimi"]["toolagent"]["duplicate_references"], 117927)

    def test_time_and_price_examples(self):
        self.assertEqual(clocks(8, 2, 1)["submission"], 1)
        self.assertEqual(clocks(3, 5, 1)["submission"], 3)
        self.assertGreater(prefix_price_saving(900, 1100, 0.3, 0.9), 0)
        self.assertLess(prefix_price_saving(900, 1100, 0.3, 0.5), 0)

    def test_one_hit_can_raise_or_lower_input_cost(self):
        mix = compute()["openai"]["request_mix"]
        for key, saving in (("hit_1024", -8.0), ("hit_1792", 2.6667)):
            self.assertEqual(mix[key]["hits_if_complete"], 1)
            self.assertEqual(mix[key]["input_saving_pct"], [saving, saving])
        boundary = request_mix((1600, 0, 0, 0))
        self.assertEqual(boundary["break_even_cached_tokens"], 1600)
        self.assertEqual(boundary["input_saving_pct"], [0, 0])

    def test_missing_usage_can_reverse_the_decision(self):
        unknown = request_mix((None, 0, 0, 0))
        self.assertIsNone(unknown["hits_if_complete"])
        self.assertEqual(unknown["cached_tokens"], [0, 1792])
        self.assertEqual(unknown["input_saving_pct"], [-22.2222, 2.6667])
        self.assertEqual(request_mix((0, 0, 0, 0))["hits_if_complete"], 0)
        for bad in ((0, 1025, 0, 0), (-1, 0, 0, 0), (0, 0, 0)):
            with self.assertRaises(ValueError):
                request_mix(bad)

    def test_3fs_4_plus_2_alignment_boundary(self):
        kib = 1024
        exact = flash_chunk(112 * kib)
        self.assertEqual(exact["chunk_B"], 28 * kib)
        self.assertEqual(exact["six_chunks_B"], 168 * kib)
        above = flash_chunk(112 * kib + 1)
        self.assertEqual(above["fragment_B"], 28 * kib + 1)
        self.assertEqual(above["chunk_B"], 32 * kib)
        self.assertEqual(above["six_chunks_B"], 192 * kib)
        self.assertEqual(flash_chunk(128 * kib)["chunk_B"], 32 * kib)
        self.assertEqual(flash_chunk(128 * kib + 1)["chunk_B"], 36 * kib)
        for bad in (0, -1, 1.5, True):
            with self.assertRaises(ValueError):
                flash_chunk(bad)

    def test_model_layout(self):
        actual = mimic_config(PATTERN, 262144)
        self.assertEqual(actual["global_layers"], [0, 5, 11, 17, 23, 29, 35, 41, 47])
        self.assertEqual(actual["local_count"], 39)
        self.assertEqual(actual["kv_elements"], (9 * 4 * 262144 + 39 * 8 * 128) * 320)
        with self.assertRaises(ValueError):
            mimic_config("1" * 47, 262144)
