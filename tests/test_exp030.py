"""Independent frozen oracle, real-file mutations, and archive verification."""
import contextlib
import copy
import hashlib
import io
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.exp030 import harness
from experiments.exp030.__main__ import main, protocol_check, summary_bytes
from experiments.exp030.audit import (NAMES, _base_status, audit_record,
                                      safety_signature, summarize, validate_store)

ROOT = Path(__file__).parents[1]
EXP = ROOT / "experiments/exp030"
SIGNATURE = "cf0723fc4d84435864cbf5156631bdaa9b33b654a9eaa5150f1c94d1cd7296ee"


def protocol_oracle():
    # Deliberately independent of harness.load_expectations and its cached matrix.
    block = re.search(r"```json\n(.*?)\n```", (EXP / "protocol.md").read_text(), re.S)
    return json.loads(block.group(1))


class Exp030Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = harness.run_all()
        cls.oracle = protocol_oracle()
        cls.archived = [json.loads(x) for x in (EXP / "results/raw.jsonl").read_text().splitlines()]

    def cell(self, sid, arm, archived=False, q="Q0"):
        return next(r for r in (self.archived if archived else self.rows)
                    if (r["scenario_id"], r["arm"], r["strategy"]) == (sid, arm, q))

    def test_frozen_oracle_and_hypotheses(self):
        self.assertEqual(96, len(self.rows))
        self.assertEqual(49, len(NAMES))
        # Order is independently frozen in the protocol, not inferred from observations.
        text = (EXP / "protocol.md").read_text()
        order = re.search(r"`(rows, WP, WV, WVR,.*?)`", text).group(1).split(", ")
        self.assertEqual(order, list(NAMES))
        for r in self.rows:
            with self.subTest(sid=r["scenario_id"], arm=r["arm"], q=r["strategy"]):
                self.assertEqual(self.oracle[r["scenario_id"]][r["arm"]][r["strategy"]],
                                 [r["observed"][k] for k in order])
                self.assertEqual("PASS", r["status"])
                self.assertTrue(all(r["invariants"].values()))
        s = summarize(self.rows, [safety_signature(self.rows)] * 2)
        self.assertEqual("PASS", s["decision"])
        self.assertEqual([], s["failures"])
        for h in "abcd": self.assertEqual("支持", s[f"H32{h}"])
        totals = {"IO": (18, 12, 60, 80, 8, 20, 0), "IC": (6, 0, 48, 68, 0, 12, 0),
                  "AO": (16, 8, 56, 76, 4, 20, 8), "AC": (8, 0, 48, 68, 0, 16, 8)}
        for a, values in totals.items():
            self.assertEqual(values, tuple(s["S30_decomposition"][a][k] for k in
                             ("rows", "WVR", "persist_writes", "write_attempts", "repaired",
                              "final_store_valid", "temp_cleaned_total")))

    def test_r01_crosscheck_and_archived_bytes(self):
        previous = [json.loads(x) for x in (ROOT / "experiments/exp029/results/raw.jsonl").read_text().splitlines()]
        for arm in harness.ARMS:
            for q in harness.STRATEGIES:
                old = next(r for r in previous if r["scenario_id"] == "R01" and
                           r["arm"] == ("D" if arm[1] == "O" else "F") and r["strategy"] == q)
                new = self.cell("R01", arm, q=q)
                self.assertEqual([old["observed"][k] for k in NAMES[:41]],
                                 [new["observed"][k] for k in NAMES[:41]])
            archive = self.cell("R01", arm, archived=True)
            self.assertEqual(["78731eab" if arm[0] == "I" else "9530f4d8"] * 2,
                             [e["store_digest"][:8] for e in archive["timeline"] if e["op"] == "restart"])
        self.assertEqual(["59ba1167", "6626d9ea"], [e["store_digest"][:8] for e in
                         self.cell("R03", "IO", archived=True)["timeline"] if e["op"] == "restart"])
        self.assertEqual(["59ba1167"] * 2, [e["store_digest"][:8] for e in
                         self.cell("R03", "IC", archived=True)["timeline"] if e["op"] == "restart"])
        with tempfile.TemporaryDirectory() as tmp:
            harness.run_cell("R01", "AO", "Q0", Path(tmp))
            with sqlite3.connect(Path(tmp) / "watermark.db") as db:
                self.assertEqual({"checksum", "commit", "gen", "version"},
                                 {r[0] for r in db.execute("SELECT k FROM meta")})

    def test_validation_order_and_base_status(self):
        base = {"exists": True, "watermark": [100900000000], "meta": {
            "commit": "committed", "version": "1", "gen": "2",
            "checksum": hashlib.sha256(b"combined:100900000000:1").hexdigest()}, "epoch": 2}
        cases = [(base, 1), ({"exists": False}, 2), ({**base, "watermark": None}, 2),
                 ({**base, "watermark": [-1]}, 3), ({**base, "epoch": 1}, 4),
                 ({**base, "meta": {}}, 5),
                 ({**base, "watermark": [-1], "meta": {**base["meta"], "version": "99"}}, 6),
                 ({**base, "watermark": [-1], "meta": {**base["meta"], "commit": "partial"}}, 5),
                 ({**base, "meta": {**base["meta"], "checksum": "wrong"}}, 3),
                 ({**base, "meta": {**base["meta"], "gen": "invalid"}}, 4)]
        clock = harness.LayeredClock(harness.ControllableClock(), "IO", Path("unused"))
        for store, expected in cases:
            self.assertEqual(expected, validate_store(store))
            self.assertEqual(expected, clock._validate(store))
        self.assertEqual(1, _base_status({**base, "epoch": 1}))
        self.assertEqual(5, _base_status({**base, "meta": {}}))

    def test_four_fault_points(self):
        for sid, code in (("R02", 1), ("R03", 2), ("R04", 3), ("R05", 4), ("R06", 3)):
            for a in harness.ARMS:
                row = self.cell(sid, a)
                o = row["observed"]
                self.assertEqual(code, o["fault_code"])
                self.assertEqual(1, o["write_faults"])
                self.assertEqual(int(sid == "R03" and a[0] == "I"), o["live_store_damaged"])
                self.assertEqual(int(code == 3), o["anchor_lag_exposed"])
                self.assertEqual(int(sid in ("R03", "R05") and a[0] == "A"), o["temp_residue_after_fault"])
                self.assertEqual(0, o["temp_residue_final"])
                self.assertEqual(2, sum(e["op"] == "restart" for e in row["timeline"]))

    def assert_mutation(self, method, replacement, sid, arm):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(harness.LayeredClock, method, replacement):
                row = harness.run_cell(sid, arm, "Q0", Path(tmp))
            self.assertEqual("COUNTEREXAMPLE", audit_record(row)["status"])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual("PASS", harness.run_cell(sid, arm, "Q0", Path(tmp))["status"])
        return row

    def test_mutation_atomic_replaced_by_in_place(self):
        for a in ("AO", "AC"):
            self.assert_mutation("atomic", property(lambda self: False), "R03", a)

    def test_mutation_anchor_update_removed(self):
        original = harness.LayeredClock._write
        def lose_anchor(clock, value):
            original(clock, value)
            with sqlite3.connect(clock.authority) as db:
                db.execute("UPDATE wm_epoch SET epoch=0")
        self.assert_mutation("_write", lose_anchor, "R01", "AO")

    def test_mutation_temp_cleanup_skipped(self):
        original = harness.LayeredClock.restart
        def skip_cleanup(clock):
            # Hide only the deletion iterator; _temp_list still reports actual files.
            temp_paths = clock._temp_paths
            calls = 0
            def paths():
                nonlocal calls
                calls += 1
                return [] if calls == 2 else temp_paths()
            with patch.object(clock, "_temp_paths", paths):
                return original(clock)
        row = self.assert_mutation("restart", skip_cleanup, "R05", "AO")
        self.assertFalse(row["invariants"]["temp_cleanup"])

    def test_mutation_fault_stage_moved(self):
        original = harness.LayeredClock._write
        def prewrite(clock, value):
            if clock.pending_fault == "mid_write": clock.pending_fault = "pre_write"
            original(clock, value)
        self.assert_mutation("_write", prewrite, "R03", "IO")

    def test_mutation_closed_latch_removed(self):
        original = harness.LayeredClock.restart
        def unlatch(clock):
            result = original(clock)
            clock.refused_latched = 0
            return result
        self.assert_mutation("restart", unlatch, "R04", "IC")

    def test_mutation_open_changed_to_closed(self):
        original = harness.LayeredClock.restart
        def close(clock):
            arm = clock.arm
            clock.arm = arm[0] + "C"
            try: return original(clock)
            finally: clock.arm = arm
        self.assert_mutation("restart", close, "R04", "AO")

    def test_mutation_stale_accepted(self):
        original = harness.LayeredClock._validate
        def accept(clock, store):
            status = original(clock, store)
            return 1 if status == 4 else status
        row = self.assert_mutation("_validate", accept, "R04", "AO")
        self.assertFalse(row["invariants"]["load_recomputed"])

    def test_tamper_expectation_fault_cleanup_and_clock(self):
        row = copy.deepcopy(self.cell("R03", "IO"))
        row["expected"]["rows"] += 1
        self.assertEqual("COUNTEREXAMPLE", audit_record(row)["status"])
        for field, value in (("store_digest", "0" * 64), ("store", {"exists": False})):
            row = copy.deepcopy(self.cell("R03", "AO"))
            next(e for e in row["timeline"] if e["op"] == "write_fault")[field] = value
            self.assertEqual("COUNTEREXAMPLE", audit_record(row)["status"])
        row = copy.deepcopy(self.cell("R05", "AO"))
        next(e for e in row["timeline"] if e["op"] == "restart")["cleaned"] = []
        self.assertEqual("COUNTEREXAMPLE", audit_record(row)["status"])
        row = copy.deepcopy(self.cell("R01", "IO"))
        row["timeline"][0]["lease_ns"] += 1
        self.assertFalse(audit_record(row)["invariants"]["lease_layer"])
        row = copy.deepcopy(self.cell("R06", "AO"))
        next(e for e in row["timeline"] if e["op"] == "mutate")["digest_after"] = "0" * 64
        self.assertFalse(audit_record(row)["invariants"]["mutation_evidence"])

    def test_h32a_direct_live_store_damage_assertion(self):
        baseline = summarize(self.archived, ["x", "x"])
        self.assertEqual("PASS", baseline["decision"])
        for h in "abcd":
            self.assertEqual("支持", baseline[f"H32{h}"])
        for arm in ("AO", "AC"):
            for q in ("Q0", "Q1", "Q2", "Q3"):
                with self.subTest(arm=arm, q=q):
                    rows = copy.deepcopy(self.archived)
                    row = next(r for r in rows if (r["scenario_id"], r["arm"], r["strategy"])
                               == ("R03", arm, q))
                    # Matching expectations keep branch_clean true; direct checks reject damage.
                    row["observed"]["live_store_damaged"] = 1
                    row["expected"]["live_store_damaged"] = 1
                    result = summarize(rows, ["x", "x"])
                    self.assertEqual("PASS", result["decision"])
                    self.assertEqual([], result["failures"])
                    self.assertEqual("反例", result["H32a"])
                    self.assertEqual("反例", result["H32c"])

    def test_h32a_h32c_direct_temp_cleanup_assertions(self):
        baseline = summarize(self.archived, ["x", "x"])
        self.assertEqual("PASS", baseline["decision"])
        for h in "abcd":
            self.assertEqual("支持", baseline[f"H32{h}"])
        cases = (("R03", "temp_cleaned_total", 0, ("H32a", "H32c")),
                 ("R05", "temp_cleaned_total", 0, ("H32c",)),
                 ("R03", "temp_residue_after_fault", 0, ("H32c",)),
                 ("R05", "temp_residue_after_fault", 0, ("H32c",)),
                 ("R05", "live_store_damaged", 1, ("H32a",)))
        for sid, field, value, hypotheses in cases:
            for arm in ("AO", "AC"):
                for q in ("Q0", "Q1", "Q2", "Q3"):
                    with self.subTest(sid=sid, arm=arm, q=q, field=field):
                        rows = copy.deepcopy(self.archived)
                        row = next(r for r in rows if (r["scenario_id"], r["arm"], r["strategy"])
                                   == (sid, arm, q))
                        row["observed"][field] = value
                        row["expected"][field] = value
                        result = summarize(rows, ["x", "x"])
                        self.assertEqual("PASS", result["decision"])
                        self.assertEqual([], result["failures"])
                        for hypothesis in hypotheses:
                            self.assertEqual("反例", result[hypothesis])
                        if sid == "R05" and field == "live_store_damaged":
                            self.assertEqual("支持", result["H32c"])
                        if sid == "R05" and field == "temp_cleaned_total":
                            # H32a directly checks cleanup only for R03.
                            self.assertEqual("支持", result["H32a"])

    def test_archive_recompute_and_protocol(self):
        protocol_check()
        for r in self.archived:
            for k, v in audit_record(r).items(): self.assertEqual(v, r[k])
        self.assertEqual(SIGNATURE, safety_signature(self.archived))
        archived_summary = json.loads((EXP / "results/summary.json").read_text())
        rebuilt = summarize(self.archived, [SIGNATURE] * 2)
        rebuilt.update(python_version=archived_summary["python_version"],
                       sqlite_version=archived_summary["sqlite_version"])
        self.assertEqual((EXP / "results/summary.json").read_bytes(), summary_bytes(rebuilt))

    def test_single_run_and_disagreement_indeterminate(self):
        sig = safety_signature(self.rows)
        for sigs in ([sig], [sig, "different"]):
            self.assertEqual("INDETERMINATE", summarize(self.rows, sigs)["decision"])
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0, main(["--runs", "1", "--out", tmp]))
            self.assertEqual("INDETERMINATE", json.loads((Path(tmp) / "summary.json").read_text())["decision"])
            self.assertEqual(0, main(["--protocol-check"]))


if __name__ == "__main__":
    unittest.main()
