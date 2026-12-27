"""Regression and byte-for-byte reconstruction checks for EXP-021."""

import json
import unittest
from pathlib import Path

from experiments.exp021.__main__ import build
from experiments.exp021.harness import run_all


ROOT = Path(__file__).parents[1]
RESULTS = ROOT / "experiments" / "exp021" / "results"


class Exp021Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = run_all()
        cls.cells = {(r["scenario"], r["strategy"]): r for r in cls.records}

    def test_archived_results_rebuild_byte_for_byte(self):
        raw, summary = build()
        self.assertEqual(raw, (RESULTS / "raw.jsonl").read_bytes())
        self.assertEqual(summary, (RESULTS / "summary.json").read_bytes())

    def test_two_runs_are_deterministic(self):
        self.assertEqual(self.records, run_all())

    def test_s00_crash_control(self):
        control = self.cells[("S00", "BASELINE")]
        self.assertEqual(control["LR_pre"], 1)
        self.assertEqual(control["reaped"], 1)
        self.assertEqual(control["LR"], 0)

    def test_visible_negative_controls(self):
        for sid in ("S04", "S09"):
            for strategy in ("Q0", "Q1"):
                self.assertGreaterEqual(self.cells[(sid, strategy)]["WP"], 1)
        # S07 publishes after the original lease expires: Q0 demonstrates the
        # stale-memory escape while Q1 rejects it, as frozen in the matrix.
        self.assertGreaterEqual(self.cells[("S07", "Q0")]["WP"], 1)
        self.assertEqual(self.cells[("S07", "Q1")]["WP"], 0)
        self.assertEqual(self.cells[("S08", "Q2")]["WP"], 1)
        self.assertEqual(self.cells[("S08", "Q2")]["WV"], 1)

    def test_unobservable_windows_and_delayed_write(self):
        for strategy in ("Q0", "Q1", "Q2", "Q3"):
            cell = self.cells[("S05", strategy)]
            self.assertEqual(cell["WP"], 1)
            self.assertEqual(cell["WV"], 0)
            self.assertEqual(cell["ESC"], 300_000_000)
        for strategy in ("Q0", "Q2", "Q3"):
            cell = self.cells[("S06", strategy)]
            self.assertEqual(cell["WP"], 1)
            self.assertEqual(cell["DW"], 1)
            self.assertEqual(cell["ESC"], 800_000_000)

    def test_q3_visible_and_control_cells_are_zero(self):
        for record in self.records:
            if record["strategy"] == "Q3" and record["set"] in {"V", "C"}:
                with self.subTest(scenario=record["scenario"]):
                    for metric in ("WV", "FR", "MI", "DP"):
                        self.assertEqual(record[metric], 0)

    def test_summary_passes_all_preregistered_checks(self):
        summary = json.loads((RESULTS / "summary.json").read_text())
        self.assertEqual(summary["decision"], "PASS")
        self.assertTrue(summary["deterministic_two_runs"])
        self.assertTrue(all(summary["checks"].values()))


if __name__ == "__main__":
    unittest.main()
