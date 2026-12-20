import tempfile, unittest
from pathlib import Path
from cst.federation import ArtifactRef, DependencyRef, RecoveryPlan, recover
from cst.effect_ledger import EffectLedger

from cst.backends import _LocalManager


class FakeManager(_LocalManager):
    def __init__(self, values, fail_restore=None):
        super().__init__("m", "test")
        self.values = values
        self.fail_restore = fail_restore
        self.leases = []

    def _validated_digest(self, ref, tenant):
        if ref.state_id not in self.values:
            raise ValueError("missing")
        return "test-digest"

    def acquire(self, ref, plan_id, *, tenant, digest):
        lease = plan_id + ":" + ref.state_id
        self.leases.append(lease)
        return lease

    def restore(self, ref, lease):
        if ref.state_id == self.fail_restore:
            raise RuntimeError("restore failed")
        return self.values[ref.state_id]

    def release(self, lease):
        if lease in self.leases:
            self.leases.remove(lease)


class FederationTests(unittest.TestCase):
    def test_dependency_order_and_release(self):
        m = FakeManager({"base": b"b", "derived": b"d"})
        plan = RecoveryPlan(
            "p",
            "t",
            (
                ArtifactRef(
                    "m", "derived", "1", "g1", (DependencyRef("m", "base", "1", "g1"),)
                ),
                ArtifactRef("m", "base", "1", "g1"),
            ),
        )
        with tempfile.TemporaryDirectory() as d:
            ledger = EffectLedger(Path(d) / "e.db")
            out = recover(plan, {"m": m}, ledger)
        self.assertEqual(out["status"], "complete")
        self.assertEqual(out["restored"], {"base": b"b", "derived": b"d"})
        self.assertEqual(m.leases, [])

    def test_missing_manager_fails_before_lease(self):
        m = FakeManager({"a": b"a"})
        plan = RecoveryPlan("p", "t", (ArtifactRef("missing", "a", "1", "g1"),))
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                recover(plan, {"m": m}, EffectLedger(Path(d) / "e.db"))
        self.assertEqual(m.leases, [])

    def test_cycle_rejected(self):
        m = FakeManager({"a": b"a", "b": b"b"})
        plan = RecoveryPlan(
            "p",
            "t",
            (
                ArtifactRef("m", "a", "1", "g1", (DependencyRef("m", "b", "1", "g1"),)),
                ArtifactRef("m", "b", "1", "g1", (DependencyRef("m", "a", "1", "g1"),)),
            ),
        )
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                recover(plan, {"m": m}, EffectLedger(Path(d) / "e.db"))

    def test_restore_failure_releases_all_leases(self):
        m = FakeManager({"a": b"a", "b": b"b"}, fail_restore="b")
        plan = RecoveryPlan(
            "p",
            "t",
            (ArtifactRef("m", "a", "1", "g1"), ArtifactRef("m", "b", "1", "g1")),
        )
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(RuntimeError):
                recover(plan, {"m": m}, EffectLedger(Path(d) / "e.db"))
        self.assertEqual(m.leases, [])

    def test_unknown_external_effect_blocks_before_acquire(self):
        m = FakeManager({"a": b"a"})
        plan = RecoveryPlan("p", "t", (ArtifactRef("m", "a", "1", "g1"),), ("op",))
        with tempfile.TemporaryDirectory() as d:
            ledger = EffectLedger(Path(d) / "e.db")
            ledger.intent("op", "t", "svc", "write", "key")
            ledger.transition("op", "DISPATCHED")
            ledger.transition("op", "OUTCOME_UNKNOWN")
            with self.assertRaises(RuntimeError):
                recover(plan, {"m": m}, ledger)
        self.assertEqual(m.leases, [])

    def test_cross_tenant_effect_blocks(self):
        m = FakeManager({"a": b"a"})
        plan = RecoveryPlan("p", "other", (ArtifactRef("m", "a", "1"),), ("op",))
        with tempfile.TemporaryDirectory() as d:
            ledger = EffectLedger(Path(d) / "e.db")
            ledger.intent("op", "t", "svc", "write", "key")
            ledger.transition("op", "DISPATCHED")
            ledger.transition("op", "OUTCOME_UNKNOWN")
            with self.assertRaises(PermissionError):
                recover(plan, {"m": m}, ledger)
        self.assertEqual(m.leases, [])

    def test_dependency_version_mismatch_rejected_before_leases(self):
        m = FakeManager({"base": b"b", "derived": b"d"})
        plan = RecoveryPlan(
            "p",
            "t",
            (
                ArtifactRef(
                    "m", "derived", "1", "g1", (DependencyRef("m", "base", "v1", "g1"),)
                ),
                ArtifactRef("m", "base", "v2", "g1"),
            ),
        )
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                recover(plan, {"m": m}, EffectLedger(Path(d) / "e.db"))
        self.assertEqual(m.leases, [])

    def test_dependency_generation_mismatch_rejected(self):
        m = FakeManager({"base": b"b", "derived": b"d"})
        plan = RecoveryPlan(
            "p",
            "t",
            (
                ArtifactRef(
                    "m", "derived", "1", "g1", (DependencyRef("m", "base", "1", "old"),)
                ),
                ArtifactRef("m", "base", "1", "new"),
            ),
        )
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                recover(plan, {"m": m}, EffectLedger(Path(d) / "e.db"))
        self.assertEqual(m.leases, [])

    def test_ambiguous_outputs_and_duplicate_dependencies(self):
        dep = DependencyRef("m", "base", "1", "1")
        base = ArtifactRef("m", "base", "1")
        for second in (
            ArtifactRef("other", "base", "1"),
            ArtifactRef("m", "d", "1", "1", (dep, dep)),
        ):
            with self.assertRaisesRegex(ValueError, "duplicate"):
                recover(RecoveryPlan("p", "t", (base, second)), {}, None)

    def test_release_continues_and_keeps_primary_error(self):
        class Faulty(FakeManager):
            def release(self, lease):
                super().release(lease)
                if lease == "p:b":
                    raise OSError("error after freeing b")

        for failure, message in (("b", "restore failed"), (None, "cleanup incomplete")):
            manager = Faulty({"a": b"a", "b": b"b"}, failure)
            with self.assertRaisesRegex(RuntimeError, message) as caught:
                recover(
                    RecoveryPlan(
                        "p",
                        "t",
                        (ArtifactRef("m", "a", "1"), ArtifactRef("m", "b", "1")),
                    ),
                    {"m": manager},
                    None,
                )
            self.assertEqual(manager.leases, [])
            self.assertEqual(len(caught.exception.cleanup_errors), 1)

    def test_independent_workflow_requirements(self):
        from cst.federation import WorkflowRequirements
        from dataclasses import replace

        base = ArtifactRef("m", "a", "1")
        child = ArtifactRef("m", "b", "1", "1", (DependencyRef("m", "a", "1", "1"),))
        expected = WorkflowRequirements(
            "t",
            frozenset({("m", "a"), ("m", "b")}),
            frozenset({(("m", "b"), ("m", "a"))}),
            frozenset({"write"}),
        )
        plan = RecoveryPlan("p", "t", (child, base), ("write",))
        expected.check(replace(plan, artifacts=(base, child)))
        for changed in (
            replace(plan, effect_ids=()),
            replace(plan, tenant="other"),
            replace(plan, artifacts=(base,)),
            replace(plan, artifacts=(base, replace(child, dependencies=()))),
        ):
            with self.assertRaisesRegex(PermissionError, "workflow requirements"):
                recover(changed, {}, None, requirements=expected)
