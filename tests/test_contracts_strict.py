import copy, hashlib, unittest
from cst.contracts import validate_descriptor

def base(cls="RESTORABLE"):
    d={"schema_version":"0.1","state_id":"s1","state_type":"tensor","producer":"runtime","producer_version":"1","tenant":"tenant-a","recovery_class":cls,"created_at":"2026-12-20T00:00:00Z","dependencies":[],"payload_ref":{"backend":"test","uri":"mem://s1"},"integrity":{"algorithm":"sha256","digest":hashlib.sha256(b"x").hexdigest()},"validity":{"status":"valid"},"security_domain":"tenant-a"}
    if cls=="RECOMPUTABLE": d["reconstruction"]={"recipe":"r","version":"1"}
    if cls=="APPROXIMATE": d["quality"]={"metric":"loss","epsilon":0.01,"validator":"v1"}
    if cls=="IRREPLACEABLE": d["durability"]={"policy":"replicated"}
    return d

class StrictContractTests(unittest.TestCase):
    def test_all_classes(self):
        for c in ("RECOMPUTABLE","RESTORABLE","APPROXIMATE","IRREPLACEABLE"):
            self.assertTrue(validate_descriptor(base(c)))
    def rejects(self,d):
        with self.assertRaises(ValueError): validate_descriptor(d)
    def test_unknown_field(self):
        d=base(); d["invented_heat"]=1; self.rejects(d)
    def test_bad_digest(self):
        d=base(); d["integrity"]["digest"]="0"*63; self.rejects(d)
    def test_duplicate_dependencies(self):
        d=base(); dep={"state_id":"a","version":"1","edge":"hard"}; d["dependencies"]=[dep,copy.deepcopy(dep)]; self.rejects(d)
    def test_bad_date(self):
        d=base(); d["created_at"]="yesterday"; self.rejects(d)
    def test_recompute_requires_recipe(self):
        d=base("RECOMPUTABLE"); del d["reconstruction"]; self.rejects(d)
    def test_approximate_requires_nonnegative_epsilon(self):
        d=base("APPROXIMATE"); d["quality"]["epsilon"]=-1; self.rejects(d)
    def test_unknown_validity_is_allowed_but_not_valid(self):
        d=base(); d["validity"]["status"]="unknown"; self.assertTrue(validate_descriptor(d))

    def test_effect_reference_is_separate_from_recovery_class(self):
        d=base(); d["effect_refs"]=[{"operation_id":"op-1","ledger_ref":"ledger://op-1"}]
        self.assertTrue(validate_descriptor(d))
