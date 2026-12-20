"""Application-specific baselines, independent of the CST coordinator and validators."""

from contextlib import ExitStack
from datetime import datetime, timedelta, timezone


def local(plan, managers, ledger):
    """A. Each store validates and restores its own item in workflow order."""
    result = {}
    for ref in sorted(plan.artifacts, key=lambda r: r.state_id != "image"):
        manager = managers[ref.manager]
        obs = manager.validate(ref, plan.tenant, plan.plan_id)
        token = manager.acquire(
            ref, plan.plan_id, tenant=plan.tenant, digest=obs.digest
        )
        try:
            result[ref.state_id] = manager.restore(ref, token)
        finally:
            manager.release(token)
    return result


def _effects(plan, ledger):
    outcomes = {}
    for op in plan.effect_ids:
        r = ledger.get(op)
        if (
            r["operation_id"] != op
            or r["tenant"] != plan.tenant
            or r["status"] not in ("CONFIRMED", "COMPENSATED", "REJECTED")
            or not isinstance(r["receipt"], str)
            or not r["receipt"].strip()
        ):
            raise RuntimeError("unreconciled operation")
        outcomes[op] = (r["status"], r["receipt"])
    return outcomes


def _check_observation(obs, plan, ref, *, typed):
    if (
        (
            obs.manager_id,
            obs.api_version,
            obs.plan_id,
            obs.state_id,
            obs.tenant,
            obs.version,
            obs.generation,
        )
        != (
            ref.manager,
            "1",
            plan.plan_id,
            ref.state_id,
            plan.tenant,
            ref.version,
            ref.generation,
        )
        or obs.compatible is not True
        or obs.integrity_verified is not True
        or not obs.digest
        or not {"tenant", "version", "generation"} <= obs.checked_dimensions
        or not timedelta(0)
        <= datetime.now(timezone.utc) - obs.evidence_timestamp
        <= timedelta(seconds=30)
    ):
        raise ValueError("invalid observation")
    if typed and obs.dependency_versions != tuple(
        (d.manager, d.state_id, d.version, d.generation) for d in ref.dependencies
    ):
        raise ValueError("wrong dependencies in observation")


def _workflow(plan):
    """B knows the two roles, their prerequisite and required effect independently."""
    by_role = {(r.manager, r.state_id): r for r in plan.artifacts}
    if (
        len(plan.artifacts) != 2
        or plan.tenant != "team"
        or plan.effect_ids != ("publish",)
    ):
        raise ValueError("workflow incomplete")
    image = by_role["file", "image"]
    runtime = by_role["sqlite", "runtime"]
    if image.dependencies or len(runtime.dependencies) != 1:
        raise ValueError("unexpected workflow graph")
    dep = runtime.dependencies[0]
    if (dep.manager, dep.state_id, dep.version, dep.generation) != (
        "file",
        "image",
        image.version,
        image.generation,
    ):
        raise ValueError("wrong image dependency")
    return (image, runtime)


def direct(plan, managers, ledger, *, typed=True):
    """B uses the workflow contract. G ablates the task graph and required operation list."""
    refs = (
        _workflow(plan)
        if typed
        else sorted(plan.artifacts, key=lambda r: r.state_id != "image")
    )
    observations = []
    for ref in refs:
        cap = managers[ref.manager].capabilities
        if (
            cap.manager_id != ref.manager
            or cap.api_version != "1"
            or "bytes" not in cap.artifact_types
            or "RESTORABLE" not in cap.recovery_classes
            or not {"validate", "acquire", "restore", "release"} <= cap.operations
            or not {"tenant", "version", "generation"} <= cap.compatibility_dimensions
            or cap.fencing_supported is not True
            or cap.integrity_on_restore is not True
        ):
            raise ValueError("unsupported manager")
    for ref in refs:
        obs = managers[ref.manager].validate(ref, plan.tenant, plan.plan_id)
        _check_observation(obs, plan, ref, typed=typed)
        observations.append(obs)
    effects = _effects(plan, ledger)
    with ExitStack() as cleanup:
        leases = []
        for ref, obs in zip(refs, observations):
            _check_observation(obs, plan, ref, typed=typed)
            manager = managers[ref.manager]
            token = manager.acquire(
                ref, plan.plan_id, tenant=plan.tenant, digest=obs.digest
            )
            cleanup.callback(manager.release, token)
            leases.append((manager, token))
        result = {
            ref.state_id: manager.restore(ref, token)
            for ref, (manager, token) in zip(refs, leases)
        }
        for ref, original in zip(refs, observations):
            latest = managers[ref.manager].validate(ref, plan.tenant, plan.plan_id)
            _check_observation(latest, plan, ref, typed=typed)
            if latest.digest != original.digest:
                raise ValueError("artifact drift")
        if _effects(plan, ledger) != effects:
            raise RuntimeError("effect drift")
    return result
