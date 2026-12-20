"""Strict reference validator for CST artifact descriptors v0.1."""
from datetime import datetime
import re

CLASSES={"RECOMPUTABLE","RESTORABLE","APPROXIMATE","IRREPLACEABLE"}
TOP={"schema_version","state_id","state_type","producer","producer_version","tenant","recovery_class","created_at","dependencies","payload_ref","integrity","validity","security_domain","reconstruction","quality","restore_compatibility","durability","effect_refs"}

def _keys(obj, required, allowed, label):
    if not isinstance(obj,dict): raise ValueError(f"{label} must be an object")
    missing=set(required)-set(obj); extra=set(obj)-set(allowed)
    if missing: raise ValueError(f"{label} missing: {sorted(missing)}")
    if extra: raise ValueError(f"{label} unknown: {sorted(extra)}")

def validate_descriptor(d):
    _keys(d,{"schema_version","state_id","state_type","producer","producer_version","tenant","recovery_class","created_at","dependencies","payload_ref","integrity","validity","security_domain"},TOP,"descriptor")
    for k in ("schema_version","state_id","state_type","producer","producer_version","tenant","security_domain"):
        if not isinstance(d[k],str) or not d[k]: raise ValueError(f"{k} must be non-empty string")
    if d["schema_version"]!="0.1": raise ValueError("unsupported schema version")
    cls=d["recovery_class"]
    if cls not in CLASSES: raise ValueError("unknown artifact recovery class")
    try: datetime.fromisoformat(d["created_at"].replace("Z","+00:00"))
    except (ValueError,AttributeError): raise ValueError("created_at must be ISO-8601")
    if not isinstance(d["dependencies"],list): raise ValueError("dependencies must be a list")
    seen=set()
    for dep in d["dependencies"]:
        _keys(dep,{"state_id","version","edge"},{"state_id","version","edge"},"dependency")
        if not all(isinstance(dep[k],str) and dep[k] for k in ("state_id","version")): raise ValueError("invalid dependency identity")
        if dep["edge"] not in {"hard","soft","derived_from","invalidated_by"}: raise ValueError("invalid dependency edge")
        ident=(dep["state_id"],dep["version"])
        if ident in seen: raise ValueError("duplicate dependency")
        seen.add(ident)
    _keys(d["payload_ref"],{"backend","uri"},{"backend","uri"},"payload_ref")
    if not all(isinstance(d["payload_ref"][k],str) and d["payload_ref"][k] for k in ("backend","uri")): raise ValueError("invalid payload reference")
    _keys(d["integrity"],{"algorithm","digest"},{"algorithm","digest"},"integrity")
    if d["integrity"]["algorithm"]!="sha256" or not re.fullmatch(r"[0-9a-fA-F]{64}",d["integrity"]["digest"]): raise ValueError("invalid SHA-256 integrity descriptor")
    _keys(d["validity"],{"status"},{"status","expires_at"},"validity")
    if d["validity"]["status"] not in {"valid","expired","unknown"}: raise ValueError("invalid validity status")
    if "expires_at" in d["validity"]:
        try: datetime.fromisoformat(d["validity"]["expires_at"].replace("Z","+00:00"))
        except (ValueError,AttributeError): raise ValueError("expires_at must be ISO-8601")
    if cls=="RECOMPUTABLE": _keys(d.get("reconstruction"),{"recipe","version"},{"recipe","version"},"reconstruction")
    if cls=="APPROXIMATE":
        _keys(d.get("quality"),{"metric","epsilon","validator"},{"metric","epsilon","validator"},"quality")
        if not isinstance(d["quality"]["epsilon"],(int,float)) or d["quality"]["epsilon"]<0: raise ValueError("epsilon must be non-negative")
    if cls=="IRREPLACEABLE": _keys(d.get("durability"),{"policy"},{"policy"},"durability")
    refs=d.get("effect_refs",[])
    if not isinstance(refs,list): raise ValueError("effect_refs must be a list")
    for ref in refs: _keys(ref,{"operation_id","ledger_ref"},{"operation_id","ledger_ref"},"effect_ref")
    return True
