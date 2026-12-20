import csv
import json
from pathlib import Path
import unittest

from experiments.exp009 import stats, measure
from experiments.exp010 import ARMS, SAFE, INVALID, LIMITS, matrix, summarize

ROOT = Path(__file__).resolve().parents[1] / "experiments"


class DifferentialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = matrix()

    def test_deterministic_replay_including_traces(self):
        self.assertEqual(
            len(self.rows), len(ARMS) * (len(SAFE) + len(INVALID) + len(LIMITS))
        )
        self.assertEqual(
            self.rows, json.loads((ROOT / "exp010-results.json").read_text())
        )

    def test_safety_and_limits(self):
        summary = summarize(self.rows)
        for arm, s in summary.items():
            self.assertEqual(s["false_blocks"], [])
            self.assertEqual(s["residual_leases"], {"release_fails": 1})
            self.assertEqual(s["boundary_misses"], list(LIMITS))
            if arm in ("B", "C"):
                self.assertEqual(s["unsafe_accepts"], [])
        self.assertEqual(
            summary["C0"]["unsafe_accepts"], ["omitted_edge", "omitted_effect"]
        )
        self.assertEqual(len(summary["A"]["unsafe_accepts"]), 16)
        self.assertEqual(len(summary["G"]["unsafe_accepts"]), 6)

    def test_detection_phase_and_cleanup(self):
        for r in self.rows:
            if r["arm"] not in ("B", "C"):
                continue
            trace = r["trace"]
            if r["case"] in ("wrong_dep_version", "omitted_effect", "unsupported_api"):
                self.assertEqual(trace, [])
            if r["case"] in (
                "wrong_plan",
                "stale_observation",
                "unknown_effect",
                "missing_receipt",
            ):
                self.assertFalse(any(v.endswith(".acquire") for v in trace))
            if r["case"] == "second_acquire_fails":
                self.assertEqual(trace[-2:], ["sqlite.acquire", "file.release"])
            if r["case"] in ("second_restore_fails", "release_fails"):
                self.assertEqual(trace[-2:], ["sqlite.release", "file.release"])

    def test_paired_timing_recalculation_and_corruption(self):
        with (ROOT / "exp009-raw.csv").open(newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(
            stats(rows),
            json.loads((ROOT / "exp009-results.json").read_text())["timing"],
        )
        with self.assertRaises(ValueError):
            stats(rows[:-1])
        with self.assertRaises(ValueError):
            stats([rows[1]] + rows[1:])

    def test_smoke_benchmark_without_host_time_thresholds(self):
        self.assertEqual(len(list(measure(5))), 50)
