"""Reference coordinator for composing independently owned artifact managers.
It is deliberately in-memory and non-transactional; it demonstrates ordering and fail-closed behavior only.
"""
from dataclasses import dataclass
from typing import Protocol

@dataclass(frozen=True)
class ArtifactRef:
    manager: str
    state_id: str
    version: str
    dependencies: tuple[str,...] = ()

@dataclass(frozen=True)
class RecoveryPlan:
    plan_id: str
    tenant: str
    artifacts: tuple[ArtifactRef,...]
    effect_ids: tuple[str,...] = ()

class ArtifactManager(Protocol):
    def validate(self, ref: ArtifactRef, tenant: str) -> None: ...
    def acquire(self, ref: ArtifactRef, plan_id: str) -> str: ...
    def restore(self, ref: ArtifactRef, lease: str) -> object: ...
    def release(self, lease: str) -> None: ...

_BLOCKING_EFFECTS={"INTENT_RECORDED","DISPATCHED","OUTCOME_UNKNOWN","COMPENSATION_PENDING"}

def _order(refs):
    by_id={r.state_id:r for r in refs}
    if len(by_id)!=len(refs): raise ValueError("duplicate artifact state_id")
    visiting=set(); visited=set(); result=[]
    def visit(sid):
        if sid in visited: return
        if sid in visiting: raise ValueError("dependency cycle")
        if sid not in by_id: raise ValueError(f"missing dependency: {sid}")
        visiting.add(sid)
        for dep in by_id[sid].dependencies: visit(dep)
        visiting.remove(sid); visited.add(sid); result.append(by_id[sid])
    for ref in refs: visit(ref.state_id)
    return result

def recover(plan: RecoveryPlan, managers: dict[str,ArtifactManager], effect_ledger):
    ordered=_order(plan.artifacts)
    for ref in ordered:
        if ref.manager not in managers: raise ValueError(f"manager unavailable: {ref.manager}")
        managers[ref.manager].validate(ref,plan.tenant)
    effect_status={}
    for op in plan.effect_ids:
        record=effect_ledger.get(op)
        if record["tenant"]!=plan.tenant: raise PermissionError("effect tenant mismatch")
        effect_status[op]=record["status"]
        if record["status"] in _BLOCKING_EFFECTS:
            raise RuntimeError(f"effect requires reconciliation: {op}:{record['status']}")
    leases=[]
    restored={}
    try:
        for ref in ordered:
            lease=managers[ref.manager].acquire(ref,plan.plan_id)
            leases.append((managers[ref.manager],lease))
        for ref, (manager,lease) in zip(ordered,leases):
            restored[ref.state_id]=manager.restore(ref,lease)
        return {"plan_id":plan.plan_id,"status":"complete","restored":restored,"effect_status":effect_status}
    finally:
        for manager,lease in reversed(leases):
            manager.release(lease)
