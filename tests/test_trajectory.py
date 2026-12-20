"""Local persistence and explicit reconciliation, without external side effects."""
import copy
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from csm.trajectory import (NeedsReconciliation, TrajectoryConflict, TrajectoryLog,
                            verified_state_ref)


class TrajectoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "trajectory.sqlite"
        self.log = TrajectoryLog(self.path)
        self.scope = {"tenant": "a", "task": "task-1"}
        self.intent_args = {**self.scope, "step": "write", "attempt": 1,
                            "idempotency_key": "write-1", "request": {"value": 7}}

    def tearDown(self):
        self.log.close()
        self.temp.cleanup()

    def _ref(self):
        return verified_state_ref(**self.scope, identity="state-1", version="v1",
                                  producer_version="worker-v1", data=b"result",
                                  dependencies=("input-v1",))

    def _confirmed(self):
        self.log.intent(**self.intent_args)
        return self.log.confirm(**self.scope, step="write", attempt=1,
                                receipt={"external_id": "operation-7", "outcome": "succeeded"})

    def test_reopen_preserves_confirmed_events_and_manifest(self):
        confirmed = self._confirmed()
        manifest = self.log.checkpoint(**self.scope, name="checkpoint-1",
                                       state_refs=[self._ref()],
                                       through_sequence=confirmed["receipt_sequence"])
        before = self.log.events(**self.scope)
        self.log.close()
        self.assertTrue(self.path.exists())
        self.log = TrajectoryLog(self.path)
        recovered = self.log.recover(**self.scope)
        self.assertEqual(recovered["status"], "ready")
        self.assertEqual(recovered["checkpoint"], manifest)
        self.assertEqual(recovered["confirmed"], [confirmed])
        self.assertEqual(self.log.events(**self.scope), before)

    def test_process_exit_after_intent_requires_reconciliation(self):
        self.log.close()
        code = """import os, sys
from csm.trajectory import TrajectoryLog
log = TrajectoryLog(sys.argv[1])
log.intent(tenant='a', task='task-1', step='write', attempt=1,
           idempotency_key='write-1', request={'value': 7})
os._exit(0)
"""
        completed = subprocess.run([sys.executable, "-c", code, str(self.path)],
                                   capture_output=True, text=True, check=True)
        self.assertEqual(completed.returncode, 0)
        self.log = TrajectoryLog(self.path)
        recovered = self.log.recover(**self.scope)
        self.assertEqual(recovered["status"], "needs_reconciliation")
        self.assertEqual(len(recovered["pending"]), 1)
        self.assertEqual(len(self.log.events(**self.scope)), 1)
        # Recovery is a read: it neither retries nor invents a receipt.
        self.assertEqual(self.log.recover(**self.scope), recovered)
        self.assertEqual(len(self.log.events(**self.scope)), 1)

    def test_intent_and_receipt_idempotency(self):
        one = self.log.intent(**self.intent_args)
        self.assertEqual(self.log.intent(**self.intent_args), one)
        self.assertEqual(len(self.log.events(**self.scope)), 1)
        two = self.log.confirm(**self.scope, step="write", attempt=1,
                               receipt={"outcome": "failed", "error": "known rejection"})
        self.assertEqual(self.log.confirm(**self.scope, step="write", attempt=1,
                                          receipt={"error": "known rejection", "outcome": "failed"}), two)
        self.assertEqual(len(self.log.events(**self.scope)), 2)
        self.assertEqual(self.log.recover(**self.scope)["status"], "ready")
        # "ready" means no unknown outcome, not successful task completion.
        self.assertEqual(two["receipt"]["outcome"], "failed")

    def test_identity_or_receipt_conflicts_do_not_append(self):
        confirmed = self._confirmed()
        for changes in ({"request": {"value": 8}}, {"step": "different"},
                        {"idempotency_key": "different"}, {"attempt": 2}):
            with self.assertRaises(TrajectoryConflict):
                self.log.intent(**{**self.intent_args, **changes})
        with self.assertRaises(TrajectoryConflict):
            self.log.confirm(**self.scope, step="write", attempt=1,
                             receipt={"outcome": "failed", "error": "contradictory"})
        self.assertEqual(self.log.recover(**self.scope)["confirmed"], [confirmed])
        self.assertEqual(len(self.log.events(**self.scope)), 2)

    def test_pending_intents_block_all_new_checkpoints(self):
        first = self._confirmed()
        old = self.log.checkpoint(**self.scope, name="old", state_refs=[self._ref()],
                                  through_sequence=first["receipt_sequence"])
        self.log.intent(**{**self.intent_args, "step": "next", "idempotency_key": "next-1"})
        with self.assertRaises(NeedsReconciliation):
            self.log.checkpoint(**self.scope, name="new", state_refs=[self._ref()],
                                through_sequence=first["receipt_sequence"])
        self.assertEqual(self.log.recover(**self.scope)["checkpoint"], old)

    def test_nonterminal_receipt_cannot_resolve_unknown_outcome(self):
        pending = self.log.intent(**self.intent_args)
        for receipt in ({"outcome": "unknown"}, {"outcome": "pending"},
                        {"outcome": "timeout"}, {"external_id": "no-outcome"}):
            with self.assertRaises(ValueError):
                self.log.confirm(**self.scope, step="write", attempt=1, receipt=receipt)
        self.assertEqual(self.log.recover(**self.scope)["status"], "needs_reconciliation")
        self.assertEqual(len(self.log.events(**self.scope)), 1)
        with self.assertRaises(NeedsReconciliation):
            self.log.checkpoint(**self.scope, name="unknown", state_refs=[self._ref()],
                                through_sequence=pending["intent_sequence"])

    def test_checkpoint_scope_versions_and_boundary_validation(self):
        confirmed = self._confirmed()
        for change in ({"tenant": "b"}, {"task": "other"}, {"version": ""},
                       {"producer_version": ""}, {"verified": False},
                       {"digest": "unknown"}, {"size_bytes": -1}, {"dependencies": None}):
            ref = {**self._ref(), **change}
            with self.assertRaises((TypeError, ValueError)):
                self.log.checkpoint(**self.scope, name="bad", state_refs=[ref],
                                    through_sequence=confirmed["receipt_sequence"])
        with self.assertRaises(ValueError):
            self.log.checkpoint(**self.scope, name="wrong-boundary", state_refs=[self._ref()],
                                through_sequence=confirmed["intent_sequence"])
        with self.assertRaises(ValueError):
            self.log.checkpoint(**self.scope, name="ambiguous", state_refs=[self._ref(), self._ref()],
                                through_sequence=confirmed["receipt_sequence"])
        self.assertIsNone(self.log.recover(**self.scope)["checkpoint"])

    def test_checkpoint_duplicate_and_conflict(self):
        confirmed = self._confirmed()
        args = {**self.scope, "name": "checkpoint", "state_refs": [self._ref()],
                "through_sequence": confirmed["receipt_sequence"]}
        original = self.log.checkpoint(**args)
        self.assertEqual(self.log.checkpoint(**args), original)
        changed = copy.deepcopy(args)
        changed["state_refs"][0]["version"] = "v2"
        with self.assertRaises(TrajectoryConflict):
            self.log.checkpoint(**changed)

    def test_cross_tenant_events_parent_and_checkpoint_are_not_visible(self):
        other = self.log.intent(**{**self.intent_args, "tenant": "b"})
        self.assertEqual(self.log.events(**self.scope), [])
        self.assertEqual(self.log.recover(**self.scope)["pending"], [])
        with self.assertRaises(KeyError):
            self.log.confirm(**self.scope, step="write", attempt=1, receipt={"outcome": "succeeded"})
        with self.assertRaises(ValueError):
            self.log.intent(**self.intent_args, parent_sequence=other["intent_sequence"])
        self.assertEqual(self.log.events(**self.scope), [])
        confirmed = self._confirmed()
        with self.assertRaises(ValueError):
            self.log.checkpoint(**self.scope, name="foreign-boundary", state_refs=[self._ref()],
                                through_sequence=other["intent_sequence"])
        self.assertEqual(self.log.recover(**self.scope)["confirmed"], [confirmed])

    def test_parent_references_committed_event_in_same_task(self):
        confirmed = self._confirmed()
        child = self.log.intent(**{**self.intent_args, "step": "next", "idempotency_key": "next-1"},
                                parent_sequence=confirmed["receipt_sequence"])
        self.assertEqual(child["parent_sequence"], confirmed["receipt_sequence"])

    def test_failed_intent_transaction_leaves_no_orphan_event(self):
        with sqlite3.connect(self.path) as connection:
            connection.execute("""CREATE TRIGGER abort_action BEFORE INSERT ON actions
                BEGIN SELECT RAISE(ABORT, 'injected failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.log.intent(**self.intent_args)
        self.assertEqual(self.log.events(**self.scope), [])
        self.assertEqual(self.log.recover(**self.scope)["pending"], [])
        with sqlite3.connect(self.path) as connection:
            connection.execute("DROP TRIGGER abort_action")
        self.log.intent(**self.intent_args)
        self.assertEqual(len(self.log.events(**self.scope)), 1)

    def test_failed_checkpoint_transaction_leaves_no_partial_manifest(self):
        confirmed = self._confirmed()
        with sqlite3.connect(self.path) as connection:
            connection.execute("""CREATE TRIGGER abort_checkpoint BEFORE INSERT ON checkpoints
                BEGIN SELECT RAISE(ABORT, 'injected failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.log.checkpoint(**self.scope, name="fail", state_refs=[self._ref()],
                                through_sequence=confirmed["receipt_sequence"])
        self.assertIsNone(self.log.recover(**self.scope)["checkpoint"])
        self.assertEqual(len(self.log.events(**self.scope)), 2)

    def test_failed_receipt_transaction_keeps_unknown_outcome(self):
        self.log.intent(**self.intent_args)
        with sqlite3.connect(self.path) as connection:
            connection.execute("""CREATE TRIGGER abort_receipt BEFORE UPDATE ON actions
                BEGIN SELECT RAISE(ABORT, 'injected failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.log.confirm(**self.scope, step="write", attempt=1, receipt={"outcome": "succeeded"})
        self.assertEqual(self.log.recover(**self.scope)["status"], "needs_reconciliation")
        self.assertEqual(len(self.log.events(**self.scope)), 1)

    def test_invalid_json_does_not_append_an_intent(self):
        for request in ({"number": float("nan")}, {7: "ambiguous key"}, {"payload": b"bytes"}):
            with self.assertRaises((TypeError, ValueError)):
                self.log.intent(**{**self.intent_args, "request": request})
        self.assertEqual(self.log.events(**self.scope), [])


if __name__ == "__main__":
    unittest.main()
