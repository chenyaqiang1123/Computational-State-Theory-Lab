import hashlib, json, pathlib, unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
SCHEMA=json.loads((ROOT/"schemas/state-descriptor-v0.1.schema.json").read_text())
REQUIRED=set(SCHEMA["required"])
CLASSES=set(SCHEMA["properties"]["recovery_class"]["enum"])
def validate(d):
    if set(d)-set(SCHEMA["properties"]): raise ValueError("unknown fields")
    if REQUIRED-set(d): raise ValueError("missing fields")
    if d["schema_version"]!="0.1": raise ValueError("unsupported schema")
    if d["recovery_class"] not in CLASSES: raise ValueError("unknown recovery class")
    if d["integrity"]["algorithm"]!="sha256": raise ValueError("unsupported digest")
    if len(d["integrity"]["digest"])!=64: raise ValueError("invalid digest")
    if d["recovery_class"]=="APPROXIMATE" and not all(k in d.get("quality",{}) for k in ("metric","epsilon","validator")): raise ValueError("approximate state needs quality contract")
    if d["recovery_class"]=="RECOMPUTABLE" and not all(k in d.get("reconstruction",{}) for k in ("recipe","version")): raise ValueError("reconstruction recipe required")
    if d["recovery_class"]=="IRREPLACEABLE" and not d.get("durability",{}).get("policy"): raise ValueError("durability policy required")
    if d["recovery_class"]=="EXTERNAL_EFFECT" and not all(k in d.get("external_effect",{}) for k in ("idempotency_key","target","operation")): raise ValueError("external effect contract required")
    return True
def sample(cls="RESTORABLE"):
    p=b"payload"
    d={"schema_version":"0.1","state_id":"s1","state_type":"kv","producer":"engine","producer_version":"1","tenant":"t1","recovery_class":cls,"created_at":"2026-12-20T00:00:00Z","dependencies":[],"payload_ref":{"backend":"test","uri":"mem://s1"},"integrity":{"algorithm":"sha256","digest":hashlib.sha256(p).hexdigest()},"validity":{"status":"valid"},"security_domain":"tenant:t1"}
    if cls=="RECOMPUTABLE": d["reconstruction"]={"recipe":"r","version":"1"}
    if cls=="APPROXIMATE": d["quality"]={"metric":"task_loss","epsilon":0.01,"validator":"v1"}
    if cls=="IRREPLACEABLE": d["durability"]={"policy":"replicated"}
    if cls=="EXTERNAL_EFFECT": d["external_effect"]={"idempotency_key":"k1","target":"service","operation":"charge"}
    return d
class ContractTests(unittest.TestCase):
    def test_all_classes(self):
        for c in CLASSES: self.assertTrue(validate(sample(c)))
    def test_missing_field(self):
        d=sample(); del d["tenant"]
        with self.assertRaises(ValueError): validate(d)
    def test_unknown_field(self):
        d=sample(); d["heat_score"]=1
        with self.assertRaises(ValueError): validate(d)
    def test_approx_requires_metric(self):
        d=sample("APPROXIMATE"); del d["quality"]
        with self.assertRaises(ValueError): validate(d)
    def test_irreplaceable_requires_durability(self):
        d=sample("IRREPLACEABLE"); del d["durability"]
        with self.assertRaises(ValueError): validate(d)
    def test_external_effect_requires_idempotency(self):
        d=sample("EXTERNAL_EFFECT"); del d["external_effect"]["idempotency_key"]
        with self.assertRaises(ValueError): validate(d)
