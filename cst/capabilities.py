"""Typed capability and validation evidence objects for manager adapters."""
from dataclasses import dataclass
from typing import FrozenSet

@dataclass(frozen=True)
class ManagerCapabilities:
    manager_id: str
    api_version: str
    artifact_types: FrozenSet[str]
    recovery_classes: FrozenSet[str]
    operations: FrozenSet[str]
    compatibility_dimensions: FrozenSet[str]
    lease_semantics: str
    fencing_supported: bool
    integrity_on_restore: bool
    durability_scope: str
    approximate_metrics: FrozenSet[str] = frozenset()

@dataclass(frozen=True)
class ValidationEvidence:
    manager_id: str
    api_version: str
    plan_id: str
    state_id: str
    generation: str
    tenant: str
    compatible: bool
    checked_dimensions: FrozenSet[str]
    dependency_versions: tuple[tuple[str,str], ...]
    integrity_verified: bool
    evidence_timestamp: str

def require_capabilities(cap: ManagerCapabilities, *, artifact_type: str, recovery_class: str, operations: set[str], dimensions: set[str]):
    if artifact_type not in cap.artifact_types: raise ValueError("artifact type unsupported")
    if recovery_class not in cap.recovery_classes: raise ValueError("recovery class unsupported")
    if not operations.issubset(cap.operations): raise ValueError("required operation unsupported")
    if not dimensions.issubset(cap.compatibility_dimensions): raise ValueError("compatibility evidence unsupported")
    if not cap.fencing_supported: raise ValueError("manager cannot fence preflight-to-restore mutation")
    return True

def require_evidence(evidence: ValidationEvidence, *, manager_id: str, api_version: str, plan_id: str, state_id: str, generation: str, tenant: str, dimensions: set[str]):
    expected=(manager_id,api_version,plan_id,state_id,generation,tenant)
    actual=(evidence.manager_id,evidence.api_version,evidence.plan_id,evidence.state_id,evidence.generation,evidence.tenant)
    if actual!=expected: raise PermissionError("validation evidence binding mismatch")
    if not evidence.compatible: raise ValueError("manager rejected compatibility")
    if not evidence.integrity_verified: raise ValueError("integrity not verified")
    if not dimensions.issubset(evidence.checked_dimensions): raise ValueError("required compatibility dimension not checked")
    return True

def validate_plan_capabilities(requirements, capability_map):
    """Validate all adapter requirements before any manager is invoked.

    requirements: iterable of mappings with manager_id, artifact_type,
    recovery_class, operations and dimensions.
    """
    seen=set()
    for req in requirements:
        mid=req["manager_id"]
        if mid in seen: continue
        seen.add(mid)
        cap=capability_map.get(mid)
        if cap is None: raise ValueError(f"manager capability missing: {mid}")
        require_capabilities(cap,artifact_type=req["artifact_type"],recovery_class=req["recovery_class"],operations=set(req["operations"]),dimensions=set(req["dimensions"]))
    return True
