import copy, hashlib, unittest
from cst.contracts import validate_descriptor

def base(cls="RESTORABLE"):
    d={"schema_version":"0.1","state_id":"s1","state_type":"tensor","producer":"runtime","producer_version":"1","tenant":"tenant-a","recovery_class":cls,"created_at":"2026-12-20T00:00:00Z","dependencies":[],"payload_ref":{"backend":"test","uri":"mem://s1"},"integrity":{"algorithm":"sha256","digest":hashlib.sha256(b"x").hexdigest()},"validity":{"status":"valid"},"security_domain":"tenant-a"}
    if cls=="RECOMPUTABLE": d["reconstruction"]={"recipe":"r","version":"1"}
    if cls=="APPROXIMATE": d["quality"]={"metric":"loss","epsilon":0.01,"validator":"v1"}
    if cls=="IRREPLACEABLE": d["durability"]={"policy":"replicated"}
    if cls=="EXTERNAL_EFFECT": d["external_effect"]={"idempotency_key":"k","target":"svc","operation":"write","receipt_state":"OUTCOME_UNKNOWN"}
    return d

class StrictContractTests(unittest.TestCase):
    def test_all_classes(self):
        for c in ("RECOMPUTABLE","RESTORABLE","APPROXIMATE","IRREPLACEABLE","EXTERNAL_EFFECT"):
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
    def test_external_receipt_enum(self):
        d=base("EXTERNAL_EFFECT"); d["external_effect"]["receipt_state"]="SUCCESS"; self.rejects(d)
    def test_unknown_validity_is_allowed_but_not_valid(self):
        d=base(); d["validity"]["status"]="unknown"; self.assertTrue(validate_descriptor(d))
