import importlib.util
import json
import platform
from pathlib import Path
import sys
import unittest

IN_MATRIX = (
    sys.platform == "linux"
    and platform.machine() == "x86_64"
    and (3, 10) <= sys.version_info[:2] < (3, 13)
)


@unittest.skipUnless(
    IN_MATRIX or importlib.util.find_spec("rocksdict"), "optional RocksDB binding"
)
class NativeRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from experiments.exp011 import run

        cls.rows = run()

    def test_archive_replays(self):
        archive = (
            Path(__file__).resolve().parents[1] / "experiments" / "exp011-results.json"
        )
        self.assertEqual(self.rows, json.loads(archive.read_text()))

    def test_native_checkpoint_survives_exit_but_lease_remains(self):
        self.assertTrue(self.rows["snapshot_survived"])
        self.assertEqual(self.rows["writer_exit"], 73)
        self.assertEqual(self.rows["orphan_sqlite_leases"], 1)

    def test_independent_binding_rejects_other_valid_content(self):
        self.assertTrue(self.rows["same_identity_and_sequence"])
        self.assertTrue(self.rows["alternate_locally_valid"])
        for case in ("wrong_checkpoint", "swap_after_acquire"):
            self.assertFalse(self.rows["cases"][case]["restored"])

    def test_late_revocation_blocks_only_at_local_publication(self):
        for case, record in self.rows["cases"].items():
            self.assertEqual(record["leases"], 0)
            self.assertEqual(record["published_rows"], int(case == "normal"))
            self.assertEqual(record["published"], case == "normal")
            self.assertFalse(record["repeat_inserted"])
            if case in ("normal", "revoke_source", "revoke_effect"):
                self.assertTrue(record["restored"])
