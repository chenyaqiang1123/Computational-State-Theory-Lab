from datetime import datetime, timedelta, timezone
from dataclasses import replace
import unittest
from cst.capabilities import (
    ManagerCapabilities,
    ValidationEvidence,
    require_capabilities,
    require_evidence,
    validate_plan_capabilities,
)


class CapabilityTests(unittest.TestCase):
    def cap(self, **kw):
        d = dict(
            manager_id="kv",
            api_version="1",
            artifact_types=frozenset({"kv"}),
            recovery_classes=frozenset({"RESTORABLE"}),
            operations=frozenset(
                {"inspect", "validate", "acquire", "restore", "release"}
            ),
            compatibility_dimensions=frozenset({"model", "tokenizer", "position"}),
            lease_semantics="generation-fenced",
            fencing_supported=True,
            integrity_on_restore=True,
            durability_scope="process",
        )
        d.update(kw)
        return ManagerCapabilities(**d)

    def test_capability_accept(self):
        self.assertTrue(
            require_capabilities(
                self.cap(),
                artifact_type="kv",
                recovery_class="RESTORABLE",
                operations={"validate", "restore"},
                dimensions={"model", "tokenizer"},
            )
        )

    def test_no_implicit_capability(self):
        with self.assertRaises(ValueError):
            require_capabilities(
                self.cap(),
                artifact_type="sandbox",
                recovery_class="RESTORABLE",
                operations={"restore"},
                dimensions={"kernel"},
            )

    def test_no_fencing_rejected(self):
        with self.assertRaises(ValueError):
            require_capabilities(
                self.cap(fencing_supported=False),
                artifact_type="kv",
                recovery_class="RESTORABLE",
                operations={"restore"},
                dimensions={"model"},
            )

    def test_evidence_binding_and_freshness(self):
        now = datetime(2026, 12, 20, tzinfo=timezone.utc)
        dims = frozenset({"model", "tokenizer"})
        deps = (("file", "a", "v1", "g1"),)
        e = ValidationEvidence(
            "kv",
            "1",
            "plan",
            "state",
            "v2",
            "gen2",
            "tenant",
            True,
            dims,
            deps,
            True,
            now,
            "digest",
        )
        args = dict(
            manager_id="kv",
            api_version="1",
            plan_id="plan",
            state_id="state",
            version="v2",
            generation="gen2",
            tenant="tenant",
            dimensions=set(dims),
            dependency_versions=deps,
            now=now,
            max_age=timedelta(seconds=2),
        )
        self.assertTrue(require_evidence(e, **args))
        self.assertTrue(
            require_evidence(
                replace(e, evidence_timestamp=now - args["max_age"]), **args
            )
        )
        for field in (
            "manager_id",
            "api_version",
            "plan_id",
            "state_id",
            "version",
            "generation",
            "tenant",
        ):
            with self.subTest(field=field), self.assertRaises(PermissionError):
                require_evidence(replace(e, **{field: "wrong"}), **args)
        for change in (
            dict(compatible=False),
            dict(integrity_verified=False),
            dict(digest=""),
            dict(checked_dimensions={"model"}),
            dict(dependency_versions=()),
            dict(dependency_versions=deps * 2),
            dict(evidence_timestamp=now - timedelta(seconds=3)),
            dict(evidence_timestamp=now + timedelta(seconds=1)),
            dict(evidence_timestamp=now.replace(tzinfo=None)),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                require_evidence(replace(e, **change), **args)

    def test_all_requirements_on_one_manager(self):
        req = dict(
            manager_id="kv",
            artifact_type="kv",
            recovery_class="RESTORABLE",
            operations=["restore"],
            dimensions=["model"],
        )
        for change in (
            dict(artifact_type="sandbox"),
            dict(operations=["transform"]),
            dict(dimensions=["unknown"]),
            dict(recovery_class="APPROXIMATE"),
            dict(api_version="2"),
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_plan_capabilities([req, {**req, **change}], {"kv": self.cap()})
        for changed in (
            self.cap(manager_id="other"),
            self.cap(integrity_on_restore=False),
        ):
            with self.assertRaises(ValueError):
                validate_plan_capabilities([req], {"kv": changed})
        self.assertTrue(
            validate_plan_capabilities(
                [req, {**req, "dimensions": ["tokenizer"]}], {"kv": self.cap()}
            )
        )

    def test_plan_preflight_fails_before_manager_invocation(self):
        cap = self.cap()
        req = [
            {
                "manager_id": "kv",
                "artifact_type": "kv",
                "recovery_class": "RESTORABLE",
                "operations": ["validate", "restore"],
                "dimensions": ["model"],
            },
            {
                "manager_id": "sandbox",
                "artifact_type": "sandbox",
                "recovery_class": "RESTORABLE",
                "operations": ["restore"],
                "dimensions": ["kernel"],
            },
        ]
        with self.assertRaises(ValueError):
            validate_plan_capabilities(req, {"kv": cap})

    def test_plan_preflight_accepts_all_declared_managers(self):
        kv = self.cap()
        sandbox = self.cap(
            manager_id="sandbox",
            artifact_types=frozenset({"sandbox"}),
            compatibility_dimensions=frozenset({"kernel"}),
        )
        req = [
            {
                "manager_id": "kv",
                "artifact_type": "kv",
                "recovery_class": "RESTORABLE",
                "operations": ["restore"],
                "dimensions": ["model"],
            },
            {
                "manager_id": "sandbox",
                "artifact_type": "sandbox",
                "recovery_class": "RESTORABLE",
                "operations": ["restore"],
                "dimensions": ["kernel"],
            },
        ]
        self.assertTrue(validate_plan_capabilities(req, {"kv": kv, "sandbox": sandbox}))
