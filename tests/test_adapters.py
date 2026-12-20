import tempfile, unittest
from pathlib import Path
from cst.adapters import ByteArtifactAdapter, RecipeAdapter, ApproximateAdapter, ProtectedRecordAdapter
from cst.effect_ledger import EffectLedger

class AdapterTests(unittest.TestCase):
    def test_byte_roundtrip_and_corruption(self):
        a=ByteArtifactAdapter().capture("s",b"payload")
        self.assertEqual(ByteArtifactAdapter().restore(a),b"payload")
        bad=type(a)(a.state_id,a.recovery_class,b"tampered",a.digest)
        with self.assertRaises(ValueError): ByteArtifactAdapter().restore(bad)
    def test_recipe_rebuild(self):
        adapter=RecipeAdapter({"build":lambda:b"rebuilt"})
        a=adapter.capture("s","build")
        self.assertEqual(adapter.restore(a),b"rebuilt")
    def test_missing_recipe_fails_closed(self):
        a=RecipeAdapter({"build":lambda:b"x"}).capture("s","build")
        with self.assertRaises(ValueError): RecipeAdapter({}).restore(a)
    def test_approximate_restore_obeys_quality_budget(self):
        a=ApproximateAdapter().capture("s",bytes([0,31,255]),"l1")
        self.assertEqual(ApproximateAdapter().restore(a,bytes([0,31,255]),30),bytes([0,16,240]))
        with self.assertRaises(ValueError): ApproximateAdapter().restore(a,bytes([0,31,255]),10)
    def test_protected_record_not_evictable(self):
        a=ProtectedRecordAdapter(); a.put("receipt",b"committed")
        with self.assertRaises(PermissionError): a.evict("receipt")
        self.assertEqual(a.read("receipt"),b"committed")

class EffectLedgerTests(unittest.TestCase):
    def test_unknown_outcome_survives_reopen(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"effects.db"
            ledger=EffectLedger(path); ledger.intent("op1","t1","payments","charge","key1")
            ledger.transition("op1","DISPATCHED"); ledger.transition("op1","OUTCOME_UNKNOWN")
            reopened=EffectLedger(path)
            self.assertEqual(reopened.get("op1")["status"],"OUTCOME_UNKNOWN")
    def test_idempotency_binding(self):
        with tempfile.TemporaryDirectory() as d:
            l=EffectLedger(Path(d)/"e.db"); l.intent("op1","t","svc","write","k")
            self.assertEqual(l.intent("op1","t","svc","write","k"),"op1")
            with self.assertRaises(ValueError): l.intent("op2","t","svc","write","k")
    def test_no_retry_transition_from_unknown_to_dispatched(self):
        with tempfile.TemporaryDirectory() as d:
            l=EffectLedger(Path(d)/"e.db"); l.intent("op1","t","svc","write","k")
            l.transition("op1","DISPATCHED"); l.transition("op1","OUTCOME_UNKNOWN")
            with self.assertRaises(ValueError): l.transition("op1","DISPATCHED")
    def test_compensation_is_explicit(self):
        with tempfile.TemporaryDirectory() as d:
            l=EffectLedger(Path(d)/"e.db"); l.intent("op1","t","svc","write","k")
            l.transition("op1","DISPATCHED"); l.transition("op1","CONFIRMED",receipt="receipt://op1")
            l.transition("op1","COMPENSATION_PENDING"); l.transition("op1","COMPENSATED",receipt="receipt://compensation")
            self.assertEqual(l.get("op1")["status"],"COMPENSATED")

    def test_unknown_requires_authoritative_reconciliation(self):
        with tempfile.TemporaryDirectory() as d:
            l=EffectLedger(Path(d)/"e.db"); l.intent("op1","t","svc","write","k")
            l.transition("op1","DISPATCHED"); l.transition("op1","OUTCOME_UNKNOWN")
            with self.assertRaises(ValueError): l.transition("op1","CONFIRMED")
            with self.assertRaises(ValueError): l.reconcile("op1","CONFIRMED","")
            l.reconcile("op1","CONFIRMED","receipt://authoritative/op1")
            self.assertEqual(l.get("op1")["status"],"CONFIRMED")
    def test_unknown_cannot_be_blindly_retried(self):
        with tempfile.TemporaryDirectory() as d:
            l=EffectLedger(Path(d)/"e.db"); l.intent("op1","t","svc","write","k")
            l.transition("op1","DISPATCHED"); l.transition("op1","OUTCOME_UNKNOWN")
            with self.assertRaises(ValueError): l.transition("op1","DISPATCHED")
