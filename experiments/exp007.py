"""EXP-007: descriptor validation and effect-ledger microbenchmark.
Synthetic descriptors and local SQLite only; no external service or production claim.
"""
import hashlib,json,statistics,tempfile,time
from pathlib import Path
from cst.contracts import validate_descriptor
from cst.effect_ledger import EffectLedger

def descriptor(cls):
    d={"schema_version":"0.1","state_id":"s","state_type":"tensor","producer":"adapter","producer_version":"1","tenant":"t","recovery_class":cls,"created_at":"2026-12-20T00:00:00Z","dependencies":[],"payload_ref":{"backend":"test","uri":"mem://s"},"integrity":{"algorithm":"sha256","digest":hashlib.sha256(b"x").hexdigest()},"validity":{"status":"valid"},"security_domain":"t"}
    if cls=="RECOMPUTABLE": d["reconstruction"]={"recipe":"r","version":"1"}
    if cls=="APPROXIMATE": d["quality"]={"metric":"loss","epsilon":0.1,"validator":"v"}
    if cls=="IRREPLACEABLE": d["durability"]={"policy":"replicated"}
    return d

def run(iterations=10000):
    samples=[]
    for cls in ("RECOMPUTABLE","RESTORABLE","APPROXIMATE","IRREPLACEABLE"):
        d=descriptor(cls); start=time.perf_counter_ns()
        for _ in range(iterations): validate_descriptor(d)
        elapsed=(time.perf_counter_ns()-start)/iterations
        samples.append({"class":cls,"validation_ns_per_op":round(elapsed,1)})
    with tempfile.TemporaryDirectory() as td:
        l=EffectLedger(Path(td)/"ledger.db"); start=time.perf_counter_ns()
        for i in range(1000):
            op=f"op{i}"; l.intent(op,"tenant","service","write",f"key{i}")
            l.transition(op,"DISPATCHED"); l.transition(op,"OUTCOME_UNKNOWN")
        ledger_ns=(time.perf_counter_ns()-start)/1000
    return {"iterations_per_artifact_class":iterations,"artifact_validation":samples,"sqlite_effect_intent_dispatch_unknown_ns_per_op":round(ledger_ns,1),"note":"microbenchmark only; local temp filesystem, no external side effects"}
if __name__=="__main__": print(json.dumps(run(),indent=2))
