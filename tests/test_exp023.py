"""Independent oracles and archive checks for EXP-023."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from experiments.exp023.audit import audit_record, summarize
from experiments.exp023.harness import run_all

ROOT = Path(__file__).parents[1]
RESULTS = ROOT / "experiments" / "exp023" / "results"


class Exp023Tests(unittest.TestCase):
    def records(self):
        return [json.loads(line) for line in (RESULTS / "raw.jsonl").read_text().splitlines()]

    def test_archive_has_frozen_matrix(self):
        records = self.records()
        self.assertEqual(17, len(records))
        self.assertEqual(
            ["S01","S02","S03","S04","S05","S06","S07","S08","S09","S10","S11","S12",
             "S03-M","S04-M","S05-M","S08-M","S11-M"],
            [r["scenario_id"] for r in records],
        )

    def test_independent_key_oracle(self):
        by_id = {r["scenario_id"]: r["observed_metrics"] for r in self.records()}
        oracle = {
            "S03": {"effective_extension_ns": 500_000_000, "restore_ok": 2},
            "S04": {"rejected": 1, "reaped": 0, "token_present_final": 1},
            "S05": {"resurrected": 1, "rejected": 1},
            "S06": {"resurrected": 0, "reaped": 1},
            "S07": {"reaped_by_acquire": 1, "new_lease_valid": 1},
            "S08": {"restore_ok": 1, "rejected": 2, "reaped": 1},
            "S10": {"effective_extension_ns": 900_000_000, "restore_ok": 5},
            "S11": {"resurrected": 2, "effective_extension_ns": 1_500_000_000},
            "S03-M": {"effective_extension_ns": 0},
            "S05-M": {"resurrected": 0, "token_present_final": 1},
            "S08-M": {"restore_ok": 2, "rejected": 1},
            "S11-M": {"restore_ok": 0, "rejected": 4, "resurrected": 0},
        }
        for scenario, cells in oracle.items():
            for key, value in cells.items(): self.assertEqual(value, by_id[scenario][key])

    def test_sql_snapshots_and_restore_invariant(self):
        for record in self.records():
            for event in record["timeline"]:
                if event["op"] == "restore":
                    self.assertEqual(event["lease_rows_before"], event["lease_rows_snapshot"])
                if event["op"] == "reap":
                    before = event["lease_rows_before"]
                    now = event["clock_ns"]
                    if record["clock_mode"] == "high-water":
                        now = max(e["clock_ns"] for e in record["timeline"][:event["step"]])
                    expected = {r["token_role"] for r in before if r["expires_ns"] <= now}
                    after = {r["token_role"] for r in event["lease_rows_snapshot"]}
                    self.assertEqual(expected, {r["token_role"] for r in before} - after)

    def test_protocol_check(self):
        result = subprocess.run([sys.executable, "-m", "experiments.exp023", "--protocol-check"],
                                cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_temporary_databases_are_cleaned(self):
        with tempfile.TemporaryDirectory() as parent:
            old = tempfile.tempdir
            tempfile.tempdir = parent
            try: self.assertEqual(17, len(run_all()))
            finally: tempfile.tempdir = old
            self.assertEqual([], list(Path(parent).iterdir()))

    def test_mutated_resurrection_is_counterexample(self):
        records = copy.deepcopy(self.records())
        row = next(r for r in records if r["scenario_id"] == "S05")
        row["observed_metrics"]["resurrected"] = 0
        result = summarize(records, ["same", "same"])
        self.assertEqual("COUNTEREXAMPLE", result["decision"])
        self.assertTrue(any(f["metric"] == "resurrected" for f in result["failures"]))

    def test_mutated_timeline_is_caught_by_audit_recomputation(self):
        record = copy.deepcopy(next(r for r in self.records() if r["scenario_id"] == "S11-M"))
        restore = next(e for e in record["timeline"] if e["op"] == "restore")
        restore["outcome"] = "OK"
        observed, witness, status, reason = audit_record(record)
        record.update(observed_metrics=observed, witness_sha256=witness, status=status, reason=reason)
        result = summarize([record], ["same", "same"])
        self.assertEqual("COUNTEREXAMPLE", result["decision"])
        self.assertTrue(any(f["scenario_id"] == "S11-M" for f in result["failures"]))


if __name__ == "__main__":
    unittest.main()
