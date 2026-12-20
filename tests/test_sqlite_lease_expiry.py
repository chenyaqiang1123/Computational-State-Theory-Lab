"""Post-EXP-011 recovery. The writer exits for real. Read time is controlled."""

from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from cst.backends import SQLiteArtifactManager
from cst.federation import ArtifactRef


class SQLiteLeaseExpiryTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.path = Path(self.root.name) / "state.db"
        self.ref = ArtifactRef("sqlite", "state", "1")
        self.now = 100
        self.manager = SQLiteArtifactManager(
            self.path, clock_ns=lambda: self.now, lease_seconds=1
        )
        self.manager.register("state", "t", "1", b"payload")
        self.obs = self.manager.validate(self.ref, "t", "plan")

    def acquire(self):
        return self.manager.acquire(
            self.ref, "plan", tenant="t", digest=self.obs.digest
        )

    def tokens(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {row[0] for row in db.execute("SELECT token FROM leases")}

    def test_crash_and_reacquire(self):
        child = subprocess.run(
            [
                sys.executable,
                "-c",
                """
import os,sys
from cst.backends import SQLiteArtifactManager
from cst.federation import ArtifactRef
m=SQLiteArtifactManager(sys.argv[1],clock_ns=lambda:100,lease_seconds=1)
r=ArtifactRef("sqlite","state","1")
e=m.validate(r,"t","abandoned")
m.acquire(r,"abandoned",tenant="t",digest=e.digest)
os._exit(73)
""",
                str(self.path),
            ],
            timeout=30,
        )
        self.assertEqual(child.returncode, 73)
        (old,) = self.tokens()
        self.now = 1_000_000_099
        self.assertEqual(self.manager.reap_expired(), 0)
        self.assertEqual(self.manager.restore(self.ref, old), b"payload")
        self.now += 1
        with self.assertRaises(PermissionError):
            self.manager.restore(self.ref, old)
        new = self.acquire()
        self.assertNotEqual(old, new)
        self.assertEqual(self.tokens(), {new})
        with self.assertRaises(PermissionError):
            self.manager.restore(self.ref, old)
        self.manager.release(old)
        self.assertEqual(self.manager.restore(self.ref, new), b"payload")
        self.manager.release(new)
        self.assertEqual(self.tokens(), set())

    def test_expiration_is_per_lease_and_reaping_is_idempotent(self):
        self.acquire()
        self.now += 500_000_000
        current = self.acquire()
        self.now += 500_000_000
        self.assertEqual(self.manager.reap_expired(), 1)
        self.assertEqual(self.manager.reap_expired(), 0)
        self.assertEqual(self.tokens(), {current})

    def test_clock_before_issue_does_not_grant_access(self):
        token = self.acquire()
        self.now -= 1
        with self.assertRaises(PermissionError):
            self.manager.restore(self.ref, token)

    def test_unbounded_legacy_token_requires_reacquisition(self):
        token = self.acquire()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE leases SET expires_ns=NULL")
        with self.assertRaises(PermissionError):
            self.manager.restore(self.ref, token)
        self.assertEqual(self.manager.reap_expired(), 1)
        self.assertFalse(self.tokens())

    def test_invalid_duration(self):
        for duration in (0, -1, 1.5, True):
            with self.assertRaises(ValueError):
                SQLiteArtifactManager(self.path, lease_seconds=duration)
