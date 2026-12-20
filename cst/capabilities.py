"""Typed capability and validation evidence objects for manager adapters."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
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
    version: str
    generation: str
    tenant: str
    compatible: bool
    checked_dimensions: FrozenSet[str]
    dependency_versions: tuple[tuple[str, str, str, str], ...]
    integrity_verified: bool
    evidence_timestamp: datetime
    digest: str


def require_capabilities(
    cap: ManagerCapabilities,
    *,
    artifact_type: str,
    recovery_class: str,
    operations: set[str],
    dimensions: set[str],
):
    if artifact_type not in cap.artifact_types:
        raise ValueError("artifact type unsupported")
    if recovery_class not in cap.recovery_classes:
        raise ValueError("recovery class unsupported")
    if not operations.issubset(cap.operations):
        raise ValueError("required operation unsupported")
    if not dimensions.issubset(cap.compatibility_dimensions):
        raise ValueError("compatibility evidence unsupported")
    if cap.fencing_supported is not True:
        raise ValueError("manager cannot fence preflight-to-restore mutation")
    if "restore" in operations and cap.integrity_on_restore is not True:
        raise ValueError("manager must verify integrity on restore")
    return True


def require_evidence(
    evidence: ValidationEvidence,
    *,
    manager_id: str,
    api_version: str,
    plan_id: str,
    state_id: str,
    version: str,
    generation: str,
    tenant: str,
    dimensions: set[str],
    dependency_versions: tuple,
    now: datetime,
    max_age: timedelta,
):
    """Check a manager observation against the request and the caller's clock."""
    expected = (manager_id, api_version, plan_id, state_id, version, generation, tenant)
    actual = (
        evidence.manager_id,
        evidence.api_version,
        evidence.plan_id,
        evidence.state_id,
        evidence.version,
        evidence.generation,
        evidence.tenant,
    )
    if actual != expected or not all(
        isinstance(v, str) and v.strip() for v in expected
    ):
        raise PermissionError("validation evidence binding mismatch")
    if evidence.compatible is not True:
        raise ValueError("manager rejected compatibility")
    if evidence.integrity_verified is not True or not evidence.digest:
        raise ValueError("integrity not verified")
    if not dimensions.issubset(evidence.checked_dimensions):
        raise ValueError("required compatibility dimension not checked")
    if sorted(evidence.dependency_versions) != sorted(dependency_versions):
        raise ValueError("dependency evidence mismatch")
    stamp = evidence.evidence_timestamp
    if (
        not isinstance(stamp, datetime)
        or stamp.utcoffset() is None
        or now.utcoffset() is None
    ):
        raise ValueError("timezone-aware observations required")
    age = now.astimezone(timezone.utc) - stamp.astimezone(timezone.utc)
    if not timedelta(0) <= age <= max_age:
        raise ValueError("stale or future evidence")
    return True


def validate_plan_capabilities(requirements, capability_map):
    """A manager can serve multiple states with different requirements."""
    for req in requirements:
        mid = req["manager_id"]
        cap = capability_map.get(mid)
        if cap is None or cap.manager_id != mid:
            raise ValueError(f"manager capability missing or misbound: {mid}")
        if cap.api_version != req.get("api_version", "1"):
            raise ValueError(f"manager API version mismatch: {mid}")
        require_capabilities(
            cap,
            artifact_type=req["artifact_type"],
            recovery_class=req["recovery_class"],
            operations=set(req["operations"]),
            dimensions=set(req["dimensions"]),
        )
    return True
