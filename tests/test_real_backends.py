import tempfile, unittest, sqlite3
from pathlib import Path
from cst.backends import FileArtifactManager, SQLiteArtifactManager
from cst.federation import ArtifactRef, DependencyRef, RecoveryPlan, recover
from cst.effect_ledger import EffectLedger


class RealBackendFederationTests(unittest.TestCase):
    def test_cross_backend_dependency_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            file = FileArtifactManager(Path(d) / "files")
            sql = SQLiteArtifactManager(Path(d) / "state.db")
            file.register("image", "t", "v1", b"container-image")
            sql.register("runtime", "t", "v3", b"runtime-config")
            plan = RecoveryPlan(
                "plan-1",
                "t",
                (
                    ArtifactRef("file", "image", "v1"),
                    ArtifactRef(
                        "sqlite",
                        "runtime",
                        "v3",
                        "1",
                        (DependencyRef("file", "image", "v1", "1"),),
                    ),
                ),
            )
            out = recover(
                plan,
                {"file": file, "sqlite": sql},
                EffectLedger(Path(d) / "effects.db"),
            )
            self.assertEqual(
                out["restored"],
                {"image": b"container-image", "runtime": b"runtime-config"},
            )
            self.assertEqual(file.leases, {})
            with sqlite3.connect(Path(d) / "state.db") as db:
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM leases").fetchone()[0], 0
                )

    def test_preflight_rejects_wrong_tenant_before_any_lease(self):
        with tempfile.TemporaryDirectory() as d:
            file = FileArtifactManager(Path(d) / "files")
            sql = SQLiteArtifactManager(Path(d) / "state.db")
            file.register("a", "t1", "v1", b"a")
            sql.register("b", "t2", "v1", b"b")
            plan = RecoveryPlan(
                "p",
                "t1",
                (
                    ArtifactRef("file", "a", "v1"),
                    ArtifactRef(
                        "sqlite",
                        "b",
                        "v1",
                        "1",
                        (DependencyRef("file", "a", "v1", "1"),),
                    ),
                ),
            )
            with self.assertRaises(ValueError):
                recover(
                    plan, {"file": file, "sqlite": sql}, EffectLedger(Path(d) / "e.db")
                )
            self.assertEqual(file.leases, {})

    def test_file_corruption_rejected_before_lease(self):
        with tempfile.TemporaryDirectory() as d:
            file = FileArtifactManager(Path(d) / "files")
            file.register("a", "t", "v1", b"good")
            rec = file.records["a"]
            (file.root / rec["filename"]).write_bytes(b"bad")
            with self.assertRaises(ValueError):
                file.validate(ArtifactRef("file", "a", "v1"), "t", "plan")
            self.assertEqual(file.leases, {})

    def test_file_generation_rechecked_at_acquire(self):
        with tempfile.TemporaryDirectory() as d:
            file = FileArtifactManager(Path(d) / "files")
            file.register("a", "t", "v1", b"old", "g1")
            ref = ArtifactRef("file", "a", "v1", "g1")
            evidence = file.validate(ref, "t", "plan")
            file.register("a", "t", "v1", b"new", "g2")
            with self.assertRaises(ValueError):
                file.acquire(ref, "plan", tenant="t", digest=evidence.digest)

    def test_sqlite_generation_fenced_at_acquire(self):
        with tempfile.TemporaryDirectory() as d:
            sql = SQLiteArtifactManager(Path(d) / "s.db")
            sql.register("a", "t", "v1", b"old", "g1")
            ref = ArtifactRef("sqlite", "a", "v1", "g1")
            evidence = sql.validate(ref, "t", "plan")
            sql.register("a", "t", "v1", b"new", "g2")
            with self.assertRaises(ValueError):
                sql.acquire(ref, "plan", tenant="t", digest=evidence.digest)

    def test_generation_history_including_restart(self):
        with tempfile.TemporaryDirectory() as d:
            for cls in (FileArtifactManager, SQLiteArtifactManager):
                path = Path(d) / cls.__name__
                m = cls(path)
                m.register("a", "t", "v", b"x", "g1")
                m.register("a", "t", "v", b"x", "g1")
                for tenant, version, payload in (
                    ("t", "v", b"y"),
                    ("t", "w", b"x"),
                    ("u", "v", b"x"),
                ):
                    with self.assertRaisesRegex(ValueError, "generation reuse"):
                        m.register("a", tenant, version, payload, "g1")
                ref = ArtifactRef(m.manager_id, "a", "v", "g1")
                evidence = m.validate(ref, "t", "p")
                with self.assertRaises(ValueError):
                    m.acquire(ref, "p", tenant="t", digest="wrong")
                token = m.acquire(ref, "p", tenant="t", digest=evidence.digest)
                m.register("a", "t", "v", b"x", "g2")
                with self.assertRaises((ValueError, PermissionError)):
                    m.restore(ref, token)
                m.release(token)
                with self.assertRaisesRegex(ValueError, "generation reuse"):
                    cls(path).register("a", "t", "v", b"x", "g1")

    def test_old_leases_not_grandfathered_on_migration(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "db"
            with sqlite3.connect(path) as db:
                db.execute(
                    "CREATE TABLE artifacts(state_id TEXT PRIMARY KEY,tenant TEXT,version TEXT,payload BLOB,digest TEXT)"
                )
                db.execute(
                    "CREATE TABLE leases(token TEXT PRIMARY KEY,state_id TEXT,version TEXT,plan_id TEXT)"
                )
                db.execute("INSERT INTO leases VALUES('old','x','1','p')")
            m = SQLiteArtifactManager(path)
            m.register("x", "t", "1", b"x")
            ref = ArtifactRef("sqlite", "x", "1")
            with self.assertRaises(PermissionError):
                m.restore(ref, "old")
            m.release("old")
            self.assertEqual(
                recover(RecoveryPlan("p", "t", (ref,)), {"sqlite": m}, None)[
                    "restored"
                ],
                {"x": b"x"},
            )

    def test_unknown_cannot_skip_reconciliation_even_with_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            l = EffectLedger(Path(d) / "effects.db")
            l.intent("op", "t", "svc", "write", "k")
            l.transition("op", "DISPATCHED")
            l.transition("op", "OUTCOME_UNKNOWN")
            for status in ("CONFIRMED", "REJECTED", "COMPENSATION_PENDING"):
                with self.assertRaises(ValueError):
                    l.transition("op", status, "receipt")
            l.reconcile("op", "REJECTED", "receipt")
            with self.assertRaises(ValueError):
                l.reconcile("op", "CONFIRMED", "different")
