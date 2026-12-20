import unittest
from cst.capabilities import ManagerCapabilities, ValidationEvidence, require_capabilities, require_evidence, validate_plan_capabilities

class CapabilityTests(unittest.TestCase):
    def cap(self,**kw):
        d=dict(manager_id="kv",api_version="1",artifact_types=frozenset({"kv"}),recovery_classes=frozenset({"RESTORABLE"}),operations=frozenset({"inspect","validate","acquire","restore","release"}),compatibility_dimensions=frozenset({"model","tokenizer","position"}),lease_semantics="generation-fenced",fencing_supported=True,integrity_on_restore=True,durability_scope="process")
        d.update(kw); return ManagerCapabilities(**d)
    def test_capability_accept(self):
        self.assertTrue(require_capabilities(self.cap(),artifact_type="kv",recovery_class="RESTORABLE",operations={"validate","restore"},dimensions={"model","tokenizer"}))
    def test_no_implicit_capability(self):
        with self.assertRaises(ValueError): require_capabilities(self.cap(),artifact_type="sandbox",recovery_class="RESTORABLE",operations={"restore"},dimensions={"kernel"})
    def test_no_fencing_rejected(self):
        with self.assertRaises(ValueError): require_capabilities(self.cap(fencing_supported=False),artifact_type="kv",recovery_class="RESTORABLE",operations={"restore"},dimensions={"model"})
    def test_evidence_plan_and_generation_binding(self):
        e=ValidationEvidence("kv","1","plan","state","gen2","tenant",True,frozenset({"model","tokenizer"}),(),True,"2026-12-20T00:00:00Z")
        self.assertTrue(require_evidence(e,manager_id="kv",api_version="1",plan_id="plan",state_id="state",generation="gen2",tenant="tenant",dimensions={"model"}))
        with self.assertRaises(PermissionError): require_evidence(e,manager_id="kv",api_version="1",plan_id="plan",state_id="state",generation="gen1",tenant="tenant",dimensions={"model"})
    def test_evidence_missing_dimension_rejected(self):
        e=ValidationEvidence("kv","1","p","s","g","t",True,frozenset({"model"}),(),True,"now")
        with self.assertRaises(ValueError): require_evidence(e,manager_id="kv",api_version="1",plan_id="p",state_id="s",generation="g",tenant="t",dimensions={"model","tokenizer"})

    def test_plan_preflight_fails_before_manager_invocation(self):
        cap=self.cap()
        req=[{"manager_id":"kv","artifact_type":"kv","recovery_class":"RESTORABLE","operations":["validate","restore"],"dimensions":["model"]},
             {"manager_id":"sandbox","artifact_type":"sandbox","recovery_class":"RESTORABLE","operations":["restore"],"dimensions":["kernel"]}]
        with self.assertRaises(ValueError):
            validate_plan_capabilities(req,{"kv":cap})
    def test_plan_preflight_accepts_all_declared_managers(self):
        kv=self.cap()
        sandbox=self.cap(manager_id="sandbox",artifact_types=frozenset({"sandbox"}),compatibility_dimensions=frozenset({"kernel"}))
        req=[{"manager_id":"kv","artifact_type":"kv","recovery_class":"RESTORABLE","operations":["restore"],"dimensions":["model"]},
             {"manager_id":"sandbox","artifact_type":"sandbox","recovery_class":"RESTORABLE","operations":["restore"],"dimensions":["kernel"]}]
        self.assertTrue(validate_plan_capabilities(req,{"kv":kv,"sandbox":sandbox}))
