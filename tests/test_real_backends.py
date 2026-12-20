import tempfile, unittest
from pathlib import Path
from cst.backends import FileArtifactManager, SQLiteArtifactManager
from cst.federation import ArtifactRef, DependencyRef, RecoveryPlan, recover
from cst.effect_ledger import EffectLedger

class RealBackendFederationTests(unittest.TestCase):
    def test_cross_backend_dependency_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            file=FileArtifactManager(Path(d)/"files")
            sql=SQLiteArtifactManager(Path(d)/"state.db")
            file.register("image","t","v1",b"container-image")
            sql.register("runtime","t","v3",b"runtime-config")
            plan=RecoveryPlan("plan-1","t",(
                ArtifactRef("file","image","v1"),
                ArtifactRef("sql","runtime","v3","1",(DependencyRef("file","image","v1","1"),))
            ))
            ledger=EffectLedger(Path(d)/"effects.db")
            out=recover(plan,{"file":file,"sql":sql},ledger)
            self.assertEqual(out["restored"],{"image":b"container-image","runtime":b"runtime-config"})
            self.assertEqual(file.leases,{})
            with sqlite3_connect(Path(d)/"state.db") as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM leases").fetchone()[0],0)
    def test_preflight_rejects_wrong_tenant_before_any_lease(self):
        with tempfile.TemporaryDirectory() as d:
            file=FileArtifactManager(Path(d)/"files"); sql=SQLiteArtifactManager(Path(d)/"state.db")
            file.register("a","t1","v1",b"a"); sql.register("b","t2","v1",b"b")
            plan=RecoveryPlan("p","t1",(ArtifactRef("file","a","v1"),ArtifactRef("sql","b","v1","1",(DependencyRef("file","a","v1","1"),))))
            with self.assertRaises(ValueError): recover(plan,{"file":file,"sql":sql},EffectLedger(Path(d)/"e.db"))
            self.assertEqual(file.leases,{})
    def test_file_corruption_rejected_before_lease(self):
        with tempfile.TemporaryDirectory() as d:
            file=FileArtifactManager(Path(d)/"files"); file.register("a","t","v1",b"good")
            rec=file.records["a"]; (file.root/rec["filename"]).write_bytes(b"bad")
            with self.assertRaises(ValueError): file.validate(ArtifactRef("file","a","v1"),"t")
            self.assertEqual(file.leases,{})

def sqlite3_connect(path):
    import sqlite3
    return sqlite3.connect(path)

    def test_file_generation_rechecked_at_acquire(self):
        with tempfile.TemporaryDirectory() as d:
            file=FileArtifactManager(Path(d)/"files"); file.register("a","t","v1",b"old","g1")
            ref=ArtifactRef("file","a","v1","g1")
            file.validate(ref,"t")
            file.register("a","t","v1",b"new","g2")
            with self.assertRaises(ValueError): file.acquire(ref,"plan")
    def test_sqlite_generation_fenced_at_acquire(self):
        with tempfile.TemporaryDirectory() as d:
            sql=SQLiteArtifactManager(Path(d)/"s.db"); sql.register("a","t","v1",b"old","g1")
            ref=ArtifactRef("sql","a","v1","g1")
            sql.validate(ref,"t")
            sql.register("a","t","v1",b"new","g2")
            with self.assertRaises(ValueError): sql.acquire(ref,"plan")
