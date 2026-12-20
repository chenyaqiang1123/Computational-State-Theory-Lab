"""Local composition of RESTORABLE byte artifacts. No distributed commit."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

from cst.capabilities import (
    ManagerCapabilities,
    ValidationEvidence,
    require_evidence,
    validate_plan_capabilities,
)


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
    dependencies: tuple[DependencyRef, ...] = ()


@dataclass(frozen=True)
class RecoveryPlan:
    plan_id: str
    tenant: str
    artifacts: tuple[ArtifactRef, ...]
    effect_ids: tuple[str, ...] = ()


class ArtifactManager(Protocol):
    capabilities: ManagerCapabilities

    def validate(
        self, ref: ArtifactRef, tenant: str, plan_id: str
    ) -> ValidationEvidence: ...
    def acquire(
        self, ref: ArtifactRef, plan_id: str, *, tenant: str, digest: str
    ) -> str: ...
    def restore(self, ref: ArtifactRef, lease: str) -> bytes: ...
    def release(self, lease: str) -> None: ...


def _order(refs):
    """Order a closed graph. The legacy result is keyed by unqualified state ID."""
    if len({r.state_id for r in refs}) != len(refs):
        raise ValueError("duplicate or ambiguous output state ID")
    by_key = {(r.manager, r.state_id): r for r in refs}
    visiting = set()
    visited = set()
    result = []

    def visit(key):
        if key in visited:
            return
        if key in visiting:
            raise ValueError("dependency cycle")
        visiting.add(key)
        ref = by_key[key]
        if not all(
            isinstance(x, str) and x.strip()
            for x in (ref.manager, ref.state_id, ref.version, ref.generation)
        ):
            raise ValueError("invalid artifact identity")
        edges = set()
        for dep in ref.dependencies:
            dep_key = (dep.manager, dep.state_id)
            if dep_key in edges:
                raise ValueError("duplicate dependency")
            edges.add(dep_key)
            actual = by_key.get(dep_key)
            if actual is None:
                raise ValueError(f"missing dependency: {dep_key}")
            if (actual.version, actual.generation) != (dep.version, dep.generation):
                raise ValueError(f"dependency version/generation mismatch: {dep_key}")
            visit(dep_key)
        visiting.remove(key)
        visited.add(key)
        result.append(ref)

    for ref in refs:
        visit((ref.manager, ref.state_id))
    return result


def _effects(plan, ledger):
    observations = {}
    for op in plan.effect_ids:
        record = ledger.get(op)
        if record["tenant"] != plan.tenant or record["operation_id"] != op:
            raise PermissionError("effect binding mismatch")
        receipt = record.get("receipt")
        if (
            record["status"] not in {"CONFIRMED", "REJECTED", "COMPENSATED"}
            or not isinstance(receipt, str)
            or not receipt.strip()
        ):
            raise RuntimeError(f"effect requires reconciliation: {op}")
        observations[op] = (record["status"], receipt)
    return observations


@contextmanager
def _lease_scope():
    held = []
    try:
        yield held
    except BaseException as primary:
        errors = _release_all(held)
        if errors:
            primary.cleanup_errors = errors
        raise
    else:
        errors = _release_all(held)
        if errors:
            failure = RuntimeError("lease cleanup incomplete")
            failure.cleanup_errors = errors
            raise failure from errors[0]


def _release_all(held):
    errors = []
    for manager, lease in reversed(held):
        try:
            manager.release(lease)
        except Exception as exc:
            errors.append(exc)
    return errors


def _check(plan, ref, observation, max_age):
    require_evidence(
        observation,
        manager_id=ref.manager,
        api_version="1",
        plan_id=plan.plan_id,
        state_id=ref.state_id,
        version=ref.version,
        generation=ref.generation,
        tenant=plan.tenant,
        dimensions={"tenant", "version", "generation"},
        dependency_versions=tuple(
            (d.manager, d.state_id, d.version, d.generation) for d in ref.dependencies
        ),
        now=datetime.now(timezone.utc),
        max_age=max_age,
    )


@dataclass(frozen=True)
class WorkflowRequirements:
    """Independent workflow input, never derived from the plan under review."""

    tenant: str
    states: frozenset[tuple[str, str]]
    # Each edge runs from dependent to prerequisite.
    edges: frozenset[tuple[tuple[str, str], tuple[str, str]]]
    effect_ids: frozenset[str]

    def check(self, plan: RecoveryPlan) -> None:
        states = frozenset((r.manager, r.state_id) for r in plan.artifacts)
        edges = frozenset(
            ((r.manager, r.state_id), (dep.manager, dep.state_id))
            for r in plan.artifacts
            for dep in r.dependencies
        )
        if (
            plan.tenant != self.tenant
            or states != self.states
            or edges != self.edges
            or frozenset(plan.effect_ids) != self.effect_ids
        ):
            raise PermissionError("plan does not meet workflow requirements")


def recover(
    plan: RecoveryPlan,
    managers: dict[str, ArtifactManager],
    effect_ledger,
    *,
    max_age=timedelta(seconds=30),
    requirements: WorkflowRequirements | None = None,
):
    """Validate declared relationships only. The workflow owns plan completeness."""
    if not plan.artifacts or not plan.plan_id or not plan.tenant:
        raise ValueError("incomplete recovery plan")
    if len(set(plan.effect_ids)) != len(plan.effect_ids):
        raise ValueError("duplicate effect reference")
    if requirements is not None:
        requirements.check(plan)
    ordered = _order(plan.artifacts)
    owners = {}
    for ref in ordered:
        if ref.manager not in managers:
            raise ValueError(f"manager unavailable: {ref.manager}")
        owners[ref.manager] = managers[ref.manager]
    validate_plan_capabilities(
        (
            dict(
                manager_id=r.manager,
                artifact_type="bytes",
                recovery_class="RESTORABLE",
                operations={"validate", "acquire", "restore", "release"},
                dimensions={"tenant", "version", "generation"},
            )
            for r in ordered
        ),
        {mid: getattr(owner, "capabilities", None) for mid, owner in owners.items()},
    )
    observations = []
    for ref in ordered:
        obs = owners[ref.manager].validate(ref, plan.tenant, plan.plan_id)
        _check(plan, ref, obs, max_age)
        observations.append(obs)
    effects = _effects(plan, effect_ledger)
    with _lease_scope() as held:
        for ref, obs in zip(ordered, observations):
            _check(plan, ref, obs, max_age)
            manager = owners[ref.manager]
            token = manager.acquire(
                ref, plan.plan_id, tenant=plan.tenant, digest=obs.digest
            )
            held.append((manager, token))
        restored = {}
        for ref, (manager, token) in zip(ordered, held):
            restored[ref.state_id] = manager.restore(ref, token)
        # An earlier dependency may have changed while its consumer was restoring.
        for ref, original in zip(ordered, observations):
            latest = owners[ref.manager].validate(ref, plan.tenant, plan.plan_id)
            _check(plan, ref, latest, max_age)
            if latest.digest != original.digest:
                raise ValueError("artifact changed during recovery")
        if _effects(plan, effect_ledger) != effects:
            raise RuntimeError("effect changed during recovery")
    return {
        "plan_id": plan.plan_id,
        "status": "complete",
        "restored": restored,
        "effect_status": {op: pair[0] for op, pair in effects.items()},
    }
