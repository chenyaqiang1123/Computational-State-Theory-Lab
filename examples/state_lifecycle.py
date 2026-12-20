"""Local fixtures only: tiered bytes, durable intent, reconciliation, checkpoint.

Default artifacts are temporary. --work-dir retains a new private subdirectory;
it never reuses an existing demo database or invokes an external service.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from csm.registry import StateKey
from csm.tiered import TieredStore
from csm.trajectory import NeedsReconciliation, TrajectoryLog, verified_state_ref


def _payload():
    return b"session=42;input-version=1\n" * 2048


def _exercise(directory: Path) -> dict:
    key = StateKey("demo", "context", "state-v1", ("input-v1",))
    contract = dict(tenant="demo", dependencies=key.dependencies, now=1)
    scope = dict(tenant="demo", task="fixture-task")
    blob = directory / "context-v1.bin"
    roundtrips = []
    with TieredStore(directory / "runtime") as states:
        ephemeral = states.directory
        states.register(key, _payload(), recipe=_payload)
        for representation in ("ram", "raw", "zlib", "recipe"):
            if representation in ("raw", "zlib"):
                states.demote(key, codec=representation, **contract)
            elif representation == "recipe":
                states.drop_to_recipe(key, **contract)
            with states.acquire(key, **contract) as data:
                assert data == _payload()
                roundtrips.append(representation)
        # An independent blob outlives the temporary TieredStore instance.
        with states.acquire(key, **contract) as data:
            descriptor = os.open(blob, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            ref = verified_state_ref(**scope, identity=key.identity, version=key.version,
                                     producer_version="demo-worker-v1", data=data,
                                     dependencies=key.dependencies)
            ref["storage"] = {"kind": "independent-local-blob", "path": blob.name}
    assert not ephemeral.exists() and blob.exists()

    database = directory / "trajectory.sqlite"
    with TrajectoryLog(database) as log:
        intent = log.intent(**scope, step="fixture-action", attempt=1,
                            idempotency_key="fixture-action-1",
                            request={"kind": "local-demo-fixture", "external_call": False})
    with TrajectoryLog(database) as log:
        unknown = log.recover(**scope)
        assert unknown["status"] == "needs_reconciliation"
        try:
            log.checkpoint(**scope, name="premature", state_refs=[ref],
                           through_sequence=intent["intent_sequence"])
        except NeedsReconciliation:
            blocked_checkpoint = True
        else:
            raise AssertionError("unconfirmed intent did not block checkpoint")
        receipt = log.confirm(**scope, step="fixture-action", attempt=1,
                              receipt={"outcome": "succeeded", "source": "local-demo-fixture",
                                       "external_effect_performed": False})
        manifest = log.checkpoint(**scope, name="after-fixture", state_refs=[ref],
                                  through_sequence=receipt["receipt_sequence"])
    with TrajectoryLog(database) as log:
        recovered = log.recover(**scope)
        assert recovered["status"] == "ready" and recovered["checkpoint"] == manifest
        restored_blob = blob.read_bytes()
        assert hashlib.sha256(restored_blob).hexdigest() == ref["digest"]
        assert len(restored_blob) == ref["size_bytes"]
        event_count = len(log.events(**scope))
    return dict(status="ok", roundtrips=roundtrips,
                after_intent_reopen="needs_reconciliation",
                premature_checkpoint_blocked=blocked_checkpoint,
                after_receipt_reopen="ready", committed_events=event_count,
                checkpoint="after-fixture", independent_blob_verified=True,
                temporary_state_directory_removed=True, external_calls=0)


def run_demo(work_dir=None) -> dict:
    if work_dir is None:
        with tempfile.TemporaryDirectory(prefix="cst-lifecycle-") as temporary:
            result = _exercise(Path(temporary))
        return {**result, "artifacts_retained": False, "artifact_directory": None}
    parent = Path(work_dir)
    parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="cst-lifecycle-", dir=parent))
    return {**_exercise(directory), "artifacts_retained": True,
            "artifact_directory": str(directory.resolve())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", help="Retain artifacts in a new private child directory")
    print(json.dumps(run_demo(parser.parse_args().work_dir), indent=2, ensure_ascii=False))
