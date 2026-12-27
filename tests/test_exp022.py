"""Independent archive checks; deliberately does not import the harness."""
import json
import unittest
from collections import Counter
from pathlib import Path

RESULTS = Path(__file__).parents[1] / "experiments/exp022/results"
METRICS = ("WP", "WV", "DP", "FR", "MI", "ESC", "DW")
EXPECTED_ORACLE = {
    "M1:Q0": {"rows": 24, "DP": 12}, "M1:Q2": {"rows": 24, "DP": 12},
    "M1:Q3": {"rows": 12, "DP": 0, "WV": 0},
    "M2:Q2": {"rows": 48, "WV": 48, "DP": 36},
    "M2:Q3": {"rows": 0, "WV": 0, "DP": 0},
    "M3:Q3": {"rows": 8, "DP": 0}, "M6:Q3": {"rows": 8, "WV": 0},
    "M7:Q0": {"rows": 24, "DP": 18}, "M7:Q2": {"rows": 24, "DP": 18},
    "M7:Q3": {"rows": 6, "DP": 0, "WV": 0},
}

class Exp022Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = [json.loads(x) for x in (RESULTS/"raw.jsonl").read_text().splitlines()]
        cls.summary = json.loads((RESULTS/"summary.json").read_text())

    def test_archive_cleanup_and_sources(self):
        self.assertEqual(len(self.rows), 129)
        for row in self.rows:
            self.assertTrue(row["cleanup_ok"] and row["checkpoint_ok"] and row["no_orphan"])
            self.assertLessEqual(max(row.get("wait_ms", [0]) or [0]), 5000)
            int(row["witness_sha256"], 16)
            if "raw_tables" in row:
                self.assertEqual(set(row["raw_tables"]), {"results", "revocations", "fences", "receipts", "ledger.effects"})

    def test_independent_raw_reduction_and_oracle(self):
        totals, cells = Counter(), {}
        for row in self.rows:
            if "raw_tables" not in row: continue
            raw = row["raw_tables"]
            results = [(x[1], x[4]) for x in raw["results"]]
            revoked, visible = raw["revocations"][0][2:4]
            counts = Counter(k for k, _ in results)
            prerequisites = (any(x[1] >= 1 for x in raw["fences"])
                             and any(x[1] == "CONFIRMED" for x in raw["receipts"])
                             and any(x[1] == "CONFIRMED" for x in raw["ledger.effects"]))
            eligible = row["strategy"] == "Q3" and row["publish_ns"] < visible and prerequisites
            expected = {
                "WP": sum(p >= revoked for _, p in results), "WV": sum(p >= visible for _, p in results),
                "DP": sum(max(0, n-1) for n in counts.values()),
                "DW": sum(revoked <= p < visible for _, p in results),
                "ESC": max(0, visible-max((p for _, p in results), default=visible)) if results else 0,
                "FR": int(eligible and not results),
                "MI": int(row["strategy"] == "Q3" and
                          (len(results) != (1 if eligible else 0)
                           or any(p != row["publish_ns"] for _, p in results))),
            }
            self.assertEqual({m: row[m] for m in METRICS}, expected)
            totals.update(expected)
            cell = cells.setdefault(f"{row['arm']}:{row['strategy']}", Counter())
            cell["rows"] += len(results); cell.update(expected)
        self.assertEqual(dict(totals), self.summary["totals"])
        for key, oracle in EXPECTED_ORACLE.items():
            self.assertEqual({k: cells[key][k] for k in oracle}, oracle)

    def test_nonvacuous_h22a_and_three_state(self):
        self.assertEqual(self.summary["q3_inserted_rows"], 34)
        self.assertEqual(tuple(self.summary["by_strategy"]["Q3"][m] for m in ("WV","DP","FR","MI")), (0,0,0,0))
        self.assertGreater(self.summary["by_strategy"]["Q0"]["DP"], 0)
        self.assertGreater(self.summary["by_strategy"]["Q2"]["WV"], 0)
        checks = self.summary["checks"]
        expected = "COUNTEREXAMPLE" if not (checks["H22a"] and checks["H22b"]) else (
            "PASS" if all(checks.values()) else "INDETERMINATE")
        self.assertEqual(self.summary["decision"], expected)
        self.assertEqual(len(self.summary["run_signatures"]), 2)

    def test_lease_release_death_and_strategy_paths(self):
        rows = [r for r in self.rows if r["arm"] in ("M4", "M5")]
        self.assertEqual(len(rows), 11)
        self.assertTrue(any(r["baseline"] and r["worker_exit_codes"] == [0] for r in rows))
        self.assertIn(73, {r["worker_exit_codes"][0] for r in rows})
        self.assertTrue(any(r["worker_exit_codes"][0] < 0 for r in rows))
        self.assertEqual({r["strategy"] for r in rows}, {"lease"})
        self.assertEqual({r["lease_rule"] for r in rows},
                         {"token_valid_before_expiry_and_invalid_after_expiry_or_death"})
        for row in rows:
            self.assertEqual(row["LR_pre"], 0 if row["baseline"] else 1)
            self.assertEqual((row["LR_post"],row["expired_restore_ok"],row["old_token_restore_ok"]),(0,0,0))
            if row["arm"] == "M4" and not row["baseline"]:
                self.assertEqual(row["preexpiry_restore_ok"], 1)

if __name__ == "__main__": unittest.main()
