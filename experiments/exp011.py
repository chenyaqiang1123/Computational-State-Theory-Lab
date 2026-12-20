"""Native RocksDB checkpoint and local conditional consumption. No network calls."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from rocksdict import Checkpoint, Options, Rdict

from cst.backends import FileArtifactManager, SQLiteArtifactManager
from cst.effect_ledger import EffectLedger
from cst.federation import (
    ArtifactRef,
    DependencyRef,
    RecoveryPlan,
    WorkflowRequirements,
    recover,
)
from cst.rocks_checkpoint import (
    CheckpointBinding,
    RocksCheckpointManager,
    inspect_checkpoint,
)

EXPECTED = b"task-a/result"
OTHER = b"task-b/result"
PLAN = RecoveryPlan(
    "resume",
    "team",
    (
        ArtifactRef(
            "rocks", "runtime", "3", "1", (DependencyRef("file", "image", "1", "1"),)
        ),
        ArtifactRef("file", "image", "1"),
    ),
    ("write",),
)
REQUIRED = WorkflowRequirements(
    "team",
    frozenset({("rocks", "runtime"), ("file", "image")}),
    frozenset({(("rocks", "runtime"), ("file", "image"))}),
    frozenset({"write"}),
)


def _writer(root):
    """Child process. Flush both stores, then exit without closing live handles."""
    live = []
    for name, value in (("good", EXPECTED), ("other", OTHER)):
        options = Options(raw_mode=True)
        options.create_if_missing(True)
        db = Rdict(str(root / (name + "-live")), options)
        live.append(db)
        for k, v in [
            (b"tenant", b"team"),
            (b"state_id", b"runtime"),
            (b"version", b"3"),
            (b"generation", b"1"),
            (b"payload", value),
            (b"digest", sha256(value).hexdigest().encode()),
        ]:
            db[k] = v
        db.flush()
        Checkpoint(db).create_checkpoint(str(root / name))
        db[b"payload"] = b"newer-live-value"
        db.flush()
    sql = SQLiteArtifactManager(root / "orphan.db")
    sql.register("s", "team", "1", b"value")
    ref = ArtifactRef("sqlite", "s", "1")
    observation = sql.validate(ref, "team", "abandoned")
    sql.acquire(ref, "abandoned", tenant="team", digest=observation.digest)
    os._exit(73)


def _ledger(root):
    ledger = EffectLedger(root / "ledger.db")
    ledger.intent("write", "team", "local", "record", "example")
    ledger.transition("write", "DISPATCHED")
    ledger.transition("write", "CONFIRMED", "local-receipt")
    with closing(sqlite3.connect(ledger.path)) as db, db:
        db.execute("CREATE TABLE accepted(plan TEXT PRIMARY KEY, digest TEXT NOT NULL)")
        db.execute(
            "CREATE TABLE authority(plan TEXT PRIMARY KEY, generation TEXT, digest TEXT, active INTEGER)"
        )
        db.execute(
            "INSERT INTO authority VALUES(?,?,?,1)",
            (PLAN.plan_id, "1", sha256(EXPECTED).hexdigest()),
        )
    return ledger


def _publish(ledger, result):
    """One SQLite statement. Authorization and result share one transaction domain."""
    digest = sha256(result["restored"]["runtime"]).hexdigest()
    with closing(sqlite3.connect(ledger.path)) as db, db:
        cursor = db.execute(
            """INSERT INTO accepted(plan,digest)
            SELECT a.plan,a.digest FROM authority a JOIN effects e ON e.operation_id='write'
            WHERE a.plan=? AND a.generation=? AND a.digest=? AND a.active=1
                AND e.tenant=? AND e.status='CONFIRMED' AND e.receipt='local-receipt'
            ON CONFLICT(plan) DO NOTHING""",
            (result["plan_id"], "1", digest, PLAN.tenant),
        )
        return cursor.rowcount == 1


def run():
    # Six independent writes in the prescribed producer fixture. No fields read
    # from the candidate database to build the workflow expectation.
    pin = CheckpointBinding(
        "team", "runtime", "3", "1", 6, sha256(EXPECTED).hexdigest()
    )
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        child = subprocess.run(
            [sys.executable, "-m", "experiments.exp011", "--writer", tmp], timeout=40
        )
        if child.returncode != 73:
            raise RuntimeError(f"child unexpectedly exited with {child.returncode}")
        correct, payload = inspect_checkpoint(root / "good")
        other, other_bytes = inspect_checkpoint(root / "other")
        with closing(Rdict(str(root / "good-live"), Options(raw_mode=True))) as db:
            live_value = db[b"payload"]
        with closing(sqlite3.connect(root / "orphan.db")) as db:
            orphan_count = db.execute("SELECT COUNT(*) FROM leases").fetchone()[0]
        output = {
            "writer_exit": child.returncode,
            "native_sequence": correct.sequence,
            "snapshot_survived": correct == pin
            and payload == EXPECTED
            and live_value == b"newer-live-value",
            "alternate_locally_valid": other_bytes == OTHER
            and other.digest == sha256(OTHER).hexdigest(),
            "same_identity_and_sequence": correct
            == CheckpointBinding(
                other.tenant,
                other.state_id,
                other.version,
                other.generation,
                other.sequence,
                correct.digest,
            ),
            "orphan_sqlite_leases": orphan_count,
            "cases": {},
        }
        for case in (
            "normal",
            "wrong_checkpoint",
            "swap_after_acquire",
            "revoke_source",
            "revoke_effect",
        ):
            folder = root / case
            file = FileArtifactManager(folder / "files")
            file.register("image", "team", "1", b"image")
            ledger = _ledger(folder)

            class Probe(RocksCheckpointManager):
                def restore(self, ref, lease):
                    if case == "swap_after_acquire":
                        self.path = root / "other"
                    return super().restore(ref, lease)

                def release(self, lease):
                    super().release(lease)
                    if case == "revoke_source":
                        with closing(sqlite3.connect(ledger.path)) as db, db:
                            db.execute(
                                "UPDATE authority SET active=0 WHERE plan=?",
                                (PLAN.plan_id,),
                            )
                    if case == "revoke_effect":
                        ledger.transition("write", "COMPENSATION_PENDING")

            manager = Probe(
                root / ("other" if case == "wrong_checkpoint" else "good"), pin
            )
            try:
                recovered = recover(
                    PLAN,
                    {"file": file, "rocks": manager},
                    ledger,
                    requirements=REQUIRED,
                )
            except ValueError as exc:
                if str(exc) != "checkpoint differs from workflow binding":
                    raise
                restored = accepted = repeat = False
            else:
                if recovered["restored"] != {"image": b"image", "runtime": EXPECTED}:
                    raise AssertionError("unexpected payload")
                restored = True
                accepted = _publish(ledger, recovered)
                repeat = _publish(ledger, recovered)
            with closing(sqlite3.connect(ledger.path)) as db:
                rows = db.execute("SELECT COUNT(*) FROM accepted").fetchone()[0]
            output["cases"][case] = dict(
                restored=restored,
                published=accepted,
                repeat_inserted=repeat,
                published_rows=rows,
                leases=len(manager.leases) + len(file.leases),
            )
        return output


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--writer":
        _writer(Path(sys.argv[2]))
    elif len(sys.argv) == 1:
        print(json.dumps(run(), indent=2))
    else:
        raise SystemExit("run without arguments")
