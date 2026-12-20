"""Public source arithmetic, out-of-time splits and analytical controls."""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from experiments.exp014a.__main__ import (
    HERE,
    block_cost,
    compare,
    cost_drop,
    repair,
    run,
    same_mean,
    summarize,
)
from experiments.exp014a.extract import PDF_SHA256, SOURCE, extract, interpolate


class EvidenceTests(unittest.TestCase):
    def test_archived_replay(self):
        self.assertEqual(run(), json.loads((HERE / "results.json").read_text()))
        facts = json.loads((HERE / "facts.json").read_text())
        self.assertEqual(
            (facts["source_commit"], facts["pdf_sha256"]), (SOURCE, PDF_SHA256)
        )
        self.assertEqual(
            set(facts["table2_seconds_p50_p90_p95_p99_p999"]),
            {"F_chat", "P_chat", "F_api", "P_api"},
        )

    def test_reject_wrong_revision_before_optional_import(self):
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "wrong.pdf"
            f.write_bytes(b"unexpected input")
            with self.assertRaisesRegex(ValueError, "wrong 3FS PDF"):
                extract(f, Path(td))

    def test_path_sort_and_interpolation(self):
        self.assertEqual(interpolate([(4, 8), (0, 0), (2, 2)], 5), [0, 1, 2, 5, 8])
        for pts in ([(0, 0), (0, 1), (1, 1)], [(0, 0), (0.33, 1), (1, 1)]):
            with self.assertRaises(ValueError):
                interpolate(pts, 3)

    def test_figure_aggregation_tolerance(self):
        f = json.loads((HERE / "facts.json").read_text())["figure7_approx"]
        for key, target, error in [
            ("read_mean_TiB_s", 6.3, 0.05),
            ("read_peak_TiB_s", 10.8, 0.05),
            ("write_mean_GiB_s", 530, 1),
            ("write_peak_GiB_s", 858, 1),
        ]:
            self.assertAlmostEqual(f[key], target, delta=error)
        with (HERE / "figure8.csv").open(newline="") as source:
            rows = list(csv.DictReader(source))
        with self.assertRaises(ValueError):
            summarize({}, rows[:-1])
        with self.assertRaises(ValueError):
            summarize({}, list(reversed(rows)))

    def test_billing_and_encoding(self):
        self.assertAlmostEqual(cost_drop(0.02, 0.95, 0.99), 1 - 0.0298 / 0.069)
        self.assertEqual(cost_drop(1, 0.9, 1), 0)
        with self.assertRaises(ValueError):
            cost_drop(-1, 0.9, 1)
        self.assertEqual(block_cost(112, 4, 2)["fragment_KiB"], 28)
        self.assertEqual(block_cost(440, 10, 2)["encoded_KiB"], 528)
        self.assertEqual(block_cost(1, 3, 1)["encoded_KiB"] * 1024, 342 * 4)

    def test_past_only_predictors_ignore_future_floors(self):
        y = [90 + i % 48 / 10 for i in range(336)]
        t = list(range(336))
        a = compare(y, t)
        b = compare(y, t[:288] + [0] * 48, split=240)
        for k in (
            "previous_day_same_time",
            "training_mean",
            "previous_day_floor_linear",
            "previous_day_plus_floor_correction",
        ):
            self.assertEqual(a[k], b[k])
        self.assertEqual(a["previous_day_same_time"], 0)

    def test_repair_against_first_success_enumeration(self):
        for p in (0, 0.1, 0.65, 1):
            for n in range(25):
                expected = sum(
                    p * (1 - p) ** (j - 1) * (n - j - 3) for j in range(1, n + 1)
                )
                self.assertAlmostEqual(repair(n, p)["net"], expected, delta=0.000001)
        pair = same_mean()
        self.assertEqual(pair["uniform"]["reads"], pair["skew"]["reads"])
        self.assertLess(pair["uniform"]["net_total"]["0.1"], 0)
        self.assertGreater(pair["skew"]["net_total"]["0.1"], 0)
