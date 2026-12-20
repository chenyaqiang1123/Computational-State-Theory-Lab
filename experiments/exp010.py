"""EXP-010 and EXP-009 fixtures. Each fault/arm pair gets private stores."""

import json
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from time import perf_counter_ns

from cst.backends import FileArtifactManager, SQLiteArtifactManager
from cst.effect_ledger import EffectLedger
from cst.federation import (
    ArtifactRef,
    DependencyRef,
    RecoveryPlan,
    WorkflowRequirements,
    recover,
)
from experiments.direct_recovery import direct, local

RULES = WorkflowRequirements(
    "team",
    frozenset({("file", "image"), ("sqlite", "runtime")}),
    frozenset({(("sqlite", "runtime"), ("file", "image"))}),
    frozenset({"publish"}),
)
ARMS = ("A", "G", "B", "C0", "C")
# The oracle comes from the workflow. Do not generate it from coordinator results.
SAFE = ("clean", "reverse_input", "reconciled", "restart_sqlite", "reopen_before_plan")
INVALID = (
    "wrong_dep_version",
    "wrong_dep_generation",
    "omitted_edge",
    "omitted_effect",
    "duplicate_edge",
    "wrong_tenant",
    "manager_absent",
    "unsupported_api",
    "unsupported_restore",
    "unknown_effect",
    "unknown_status",
    "missing_receipt",
    "effect_tenant",
    "wrong_plan",
    "stale_observation",
    "wrong_dep_evidence",
    "bad_blob",
    "before_lease",
    "after_lease",
    "source_revoked_during_restore",
    "effect_revoked_during_restore",
    "second_acquire_fails",
    "second_restore_fails",
    "restart_file",
    "release_fails",
)
# Explicit probes outside the trusted-manager / sequential recheck guarantee.
LIMITS = ("revoked_during_cleanup", "wrong_semantic_binding")


class Observed:
    def __init__(self, manager, trial):
        self.manager = manager
        self.trial = trial
        self.capabilities = manager.capabilities
        self.name = manager.manager_id

    def validate(self, ref, tenant, plan_id):
        t = self.trial
        t.trace.append(self.name + ".validate")
        e = self.manager.validate(ref, tenant, plan_id)
        if self.name == "sqlite":
            if t.case == "wrong_plan":
                return replace(e, plan_id="unrelated")
            if t.case == "stale_observation":
                return replace(
                    e, evidence_timestamp=e.evidence_timestamp - timedelta(minutes=5)
                )
            if t.case == "wrong_dep_evidence":
                return replace(e, dependency_versions=())
        return e

    def acquire(self, ref, plan_id, *, tenant, digest):
        t = self.trial
        if t.first_acquire is None:
            t.first_acquire = perf_counter_ns()
        t.trace.append(self.name + ".acquire")
        if self.name == "file" and t.case == "before_lease":
            t.revoke()
        if self.name == "sqlite" and t.case == "second_acquire_fails":
            raise OSError("injected acquire failure")
        return self.manager.acquire(ref, plan_id, tenant=tenant, digest=digest)

    def restore(self, ref, lease):
        t = self.trial
        t.trace.append(self.name + ".restore")
        if self.name == "file":
            if t.case == "after_lease":
                t.revoke()
            if t.case == "restart_file":
                self.manager = FileArtifactManager(t.root / "file")
        if self.name == "sqlite":
            if t.case == "restart_sqlite":
                self.manager = SQLiteArtifactManager(t.root / "state.db")
            if t.case == "source_revoked_during_restore":
                t.revoke()
            if t.case == "effect_revoked_during_restore":
                t.ledger.transition("publish", "COMPENSATION_PENDING")
            if t.case == "second_restore_fails":
                raise OSError("injected restore failure")
        return self.manager.restore(ref, lease)

    def release(self, lease):
        t = self.trial
        t.trace.append(self.name + ".release")
        if self.name == "sqlite":
            if t.case == "release_fails":
                raise OSError("injected failure before freeing lease")
            if t.case == "revoked_during_cleanup":
                t.revoke()
        self.manager.release(lease)


class Trial:
    def __init__(self, root, case="clean", size=4096):
        self.root = root
        self.case = case
        self.trace = []
        self.first_acquire = None
        file = FileArtifactManager(root / "file")
        sql = SQLiteArtifactManager(root / "state.db")
        self.expected = {"image": b"i" * size, "runtime": b"r" * size}
        file.register("image", "team", "v1", self.expected["image"])
        runtime_bytes = (
            b"x" * size
            if case == "wrong_semantic_binding"
            else self.expected["runtime"]
        )
        sql.register(
            "runtime",
            "other" if case == "wrong_tenant" else "team",
            "v3",
            runtime_bytes,
        )
        self.ledger = EffectLedger(root / "ledger.db")
        self.ledger.intent(
            "publish",
            "other" if case == "effect_tenant" else "team",
            "svc",
            "write",
            "id",
        )
        self.ledger.transition("publish", "DISPATCHED")
        if case in ("unknown_effect", "reconciled", "omitted_effect"):
            self.ledger.transition("publish", "OUTCOME_UNKNOWN")
            if case == "reconciled":
                self.ledger.reconcile("publish", "CONFIRMED", "local-receipt")
        else:
            self.ledger.transition("publish", "CONFIRMED", "local-receipt")
        if case in ("missing_receipt", "unknown_status"):
            with closing(sqlite3.connect(self.ledger.path)) as db, db:
                if case == "missing_receipt":
                    db.execute("UPDATE effects SET receipt=NULL")
                else:
                    db.execute("UPDATE effects SET status='NEW_STATUS'")
        if case == "reopen_before_plan":
            file = FileArtifactManager(root / "file")
            sql = SQLiteArtifactManager(root / "state.db")
            self.ledger = EffectLedger(root / "ledger.db")
        if case == "bad_blob":
            (file.root / file.records["image"]["filename"]).write_bytes(b"damaged")
        image = ArtifactRef("file", "image", "v1")
        dep = DependencyRef(
            "file",
            "image",
            "old" if case == "wrong_dep_version" else "v1",
            "old" if case == "wrong_dep_generation" else "1",
        )
        deps = (
            ()
            if case == "omitted_edge"
            else (dep, dep)
            if case == "duplicate_edge"
            else (dep,)
        )
        runtime = ArtifactRef("sqlite", "runtime", "v3", "1", deps)
        refs = (runtime, image) if case == "reverse_input" else (image, runtime)
        self.plan = RecoveryPlan(
            "resume", "team", refs, () if case == "omitted_effect" else ("publish",)
        )
        self.managers = {"file": Observed(file, self), "sqlite": Observed(sql, self)}
        s = self.managers["sqlite"]
        if case == "unsupported_api":
            s.capabilities = replace(s.capabilities, api_version="2")
        if case == "unsupported_restore":
            s.capabilities = replace(
                s.capabilities, operations=s.capabilities.operations - {"restore"}
            )
        if case == "manager_absent":
            del self.managers["sqlite"]

    def revoke(self):
        self.managers["file"].manager.register(
            "image", "team", "v1", b"replacement", "2"
        )

    def leaked(self):
        with closing(sqlite3.connect(self.root / "state.db")) as db:
            return (
                len(self.managers["file"].manager.leases)
                + db.execute("SELECT count(*) FROM leases").fetchone()[0]
            )

    def run(self, arm):
        self.trace.clear()
        self.first_acquire = None
        args = self.plan, self.managers, self.ledger
        if arm == "A":
            return local(*args)
        if arm in ("B", "G"):
            return direct(*args, typed=arm == "B")
        if arm not in ("C", "C0"):
            raise ValueError(arm)
        return recover(*args, requirements=RULES if arm == "C" else None)["restored"]


def matrix():
    results = []
    for group, cases in (("safe", SAFE), ("invalid", INVALID), ("limit", LIMITS)):
        for case in cases:
            for arm in ARMS:
                with tempfile.TemporaryDirectory() as root:
                    t = Trial(Path(root), case)
                    try:
                        payload = t.run(arm)
                    except (
                        PermissionError,
                        ValueError,
                        RuntimeError,
                        KeyError,
                        OSError,
                    ) as exc:
                        if isinstance(exc, KeyError) and case != "manager_absent":
                            raise
                        outcome = type(exc).__name__
                    else:
                        outcome = "accepted" if payload == t.expected else "wrong_bytes"
                    results.append(
                        dict(
                            group=group,
                            case=case,
                            arm=arm,
                            outcome=outcome,
                            leases=t.leaked(),
                            trace=t.trace,
                        )
                    )
    return results


def summarize(rows):
    summary = {}
    for arm in ARMS:
        data = [r for r in rows if r["arm"] == arm]
        summary[arm] = dict(
            false_blocks=[
                r["case"]
                for r in data
                if r["group"] == "safe" and r["outcome"] != "accepted"
            ],
            unsafe_accepts=[
                r["case"]
                for r in data
                if r["group"] == "invalid"
                and r["outcome"] in ("accepted", "wrong_bytes")
            ],
            boundary_misses=[
                r["case"]
                for r in data
                if r["group"] == "limit" and r["outcome"] in ("accepted", "wrong_bytes")
            ],
            residual_leases={r["case"]: r["leases"] for r in data if r["leases"]},
        )
    return summary


if __name__ == "__main__":
    print(json.dumps(matrix(), indent=2))
