"""Reference coordinator with version-pinned dependency closure.
Non-atomic across managers; managers must enforce generation fencing themselves.
"""
from dataclasses import dataclass
from typing import Protocol

@dataclass(frozen=True)
class DependencyRef:
    manager: str
    state_id: str
    version: str
    generation: str

@dataclass(frozen=True)
class ArtifactRef:
    manager: str
    state_id: str
    version: str
    generation: str = "1"
    dependencies: tuple[DependencyRef,...] = ()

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
    by_key={(r.manager,r.state_id):r for r in refs}
    if len(by_key)!=len(refs): raise ValueError("duplicate manager/state identity")
    visiting=set(); visited=set(); result=[]
    def visit(key):
        if key in visited: return
        if key in visiting: raise ValueError("dependency cycle")
        if key not in by_key: raise ValueError(f"missing dependency: {key}")
        visiting.add(key); ref=by_key[key]
        for dep in ref.dependencies:
            dep_key=(dep.manager,dep.state_id)
            actual=by_key.get(dep_key)
            if actual is None: raise ValueError(f"missing dependency: {dep_key}")
            if (actual.version,actual.generation)!=(dep.version,dep.generation):
                raise ValueError(f"dependency version/generation mismatch: {dep_key}")
            visit(dep_key)
        visiting.remove(key); visited.add(key); result.append(ref)
    for ref in refs: visit((ref.manager,ref.state_id))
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
        if record["status"] in _BLOCKING_EFFECTS: raise RuntimeError(f"effect requires reconciliation: {op}:{record['status']}")
    leases=[]; restored={}
    try:
        for ref in ordered:
            lease=managers[ref.manager].acquire(ref,plan.plan_id)
            leases.append((managers[ref.manager],lease))
        for ref,(manager,lease) in zip(ordered,leases):
            restored[ref.state_id]=manager.restore(ref,lease)
        return {"plan_id":plan.plan_id,"status":"complete","restored":restored,"effect_status":effect_status}
    finally:
        for manager,lease in reversed(leases): manager.release(lease)
