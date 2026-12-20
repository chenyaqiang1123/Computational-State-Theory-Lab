"""One end-to-end integration test without an external service."""
import hashlib
from pathlib import Path
import tempfile
import unittest

from csm.trajectory import TrajectoryLog
from examples.state_lifecycle import run_demo


class LifecycleExampleTests(unittest.TestCase):
    def test_independent_checkpoint_blob_survives_temporary_state_teardown(self):
        with tempfile.TemporaryDirectory() as root:
            sentinel = Path(root) / "keep.txt"
            sentinel.write_text("existing content")
            result = run_demo(root)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["roundtrips"], ["ram", "raw", "zlib", "recipe"])
            self.assertEqual(result["after_intent_reopen"], "needs_reconciliation")
            self.assertTrue(result["premature_checkpoint_blocked"])
            self.assertEqual(result["external_calls"], 0)
            directory = Path(result["artifact_directory"])
            with TrajectoryLog(directory / "trajectory.sqlite") as log:
                recovered = log.recover(tenant="demo", task="fixture-task")
            ref = recovered["checkpoint"]["state_refs"][0]
            blob = (directory / ref["storage"]["path"]).read_bytes()
            self.assertEqual(hashlib.sha256(blob).hexdigest(), ref["digest"])
            self.assertEqual(sentinel.read_text(), "existing content")
            self.assertEqual(list((directory / "runtime").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
