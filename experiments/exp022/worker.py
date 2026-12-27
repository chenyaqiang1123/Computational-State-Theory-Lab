"""Child roles for EXP-022.  Invoked only through ``python -m``."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sqlite3
import time
from hashlib import sha256
from pathlib import Path

from cst.backends import SQLiteArtifactManager
from cst.federation import ArtifactRef


def _wait(path: Path, timeout: float) -> None:
    end = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() >= end:
            raise TimeoutError(str(path))
        time.sleep(0.002)


def _locked(exc: BaseException) -> bool:
    text = str(exc).lower()
    return isinstance(exc, sqlite3.OperationalError) and (
        "locked" in text or "busy" in text
    )


def writer(ns: argparse.Namespace) -> int:
    root = Path(ns.root)
    ready = root / f"{ns.worker}.ready"
    ready.write_text("ready")
    _wait(root / "go", ns.timeout)
    checked = False
    allowed = True
    lock_errors = 0
    started = time.monotonic_ns()
    if ns.strategy == "Q2":
        with sqlite3.connect(ns.authority, timeout=5.0) as db:
            allowed = db.execute(
                "SELECT 1 FROM revocations WHERE generation='1' AND visible_at_ns<=?",
                (ns.check_ns,),
            ).fetchone() is None
        checked = True
        (root / f"{ns.worker}.checked").write_text("checked")
        _wait(root / "publish", ns.timeout)

    inserted = False
    if ns.strategy == "Q0" or (ns.strategy == "Q2" and allowed):
        for attempt in range(3):
            try:
                with sqlite3.connect(ns.authority, timeout=5.0) as db:
                    db.execute(
                        "INSERT INTO results(idempotency_key,generation,digest,published_ns,worker) VALUES(?,?,?,?,?)",
                        (ns.key, "1", sha256(b"payload").hexdigest(), ns.publish_ns, ns.worker),
                    )
                inserted = True
                break
            except BaseException as exc:
                if not _locked(exc):
                    raise
                lock_errors += 1
    elif ns.strategy == "Q3":
        for attempt in range(3):
            db = sqlite3.connect(ns.authority, timeout=5.0, isolation_level=None)
            try:
                if ns.attach:
                    db.execute("ATTACH DATABASE ? AS ledger", (ns.ledger,))
                db.execute("BEGIN IMMEDIATE")
                receipt = (
                    "EXISTS(SELECT 1 FROM ledger.effects WHERE operation_id='publish' "
                    "AND status='CONFIRMED' AND receipt='receipt')"
                    if ns.attach
                    else "EXISTS(SELECT 1 FROM receipts WHERE operation_id='publish' "
                    "AND status='CONFIRMED' AND receipt='receipt')"
                )
                ok = db.execute(
                    "SELECT 1 FROM fences WHERE state_id='state' AND current_fence>=1 "
                    f"AND {receipt} AND NOT EXISTS(SELECT 1 FROM revocations "
                    "WHERE generation='1' AND visible_at_ns<=?)",
                    (ns.publish_ns,),
                ).fetchone()
                if ok:
                    cur = db.execute(
                        "INSERT OR IGNORE INTO results(idempotency_key,generation,digest,published_ns,worker) VALUES(?,?,?,?,?)",
                        (ns.key, "1", sha256(b"payload").hexdigest(), ns.publish_ns, ns.worker),
                    )
                    inserted = cur.rowcount == 1
                db.commit()
                break
            except BaseException as exc:
                db.rollback()
                if not _locked(exc):
                    raise
                lock_errors += 1
            finally:
                db.close()
    elapsed = (time.monotonic_ns() - started) / 1_000_000
    (root / f"{ns.worker}.json").write_text(json.dumps({
        "inserted": inserted, "checked": checked, "allowed": allowed,
        "lock_error": lock_errors, "wait_ms": elapsed,
    }, sort_keys=True))
    (root / f"{ns.worker}.done").write_text("done")
    return 0


def crasher(ns: argparse.Namespace) -> int:
    root = Path(ns.root)
    clock = time.time_ns if ns.clock == "real" else (lambda: ns.now_ns)
    manager = SQLiteArtifactManager(ns.state, clock_ns=clock, lease_seconds=1)
    ref = ArtifactRef("sqlite", "state", "1")
    obs = manager.validate(ref, "team", "dead")
    token = manager.acquire(ref, "dead", tenant="team", digest=obs.digest)
    (root / "token").write_text(token)
    (root / "crash.ready").write_text("ready")
    if ns.death == "release":
        manager.release(token)
        return 0
    if ns.death == "exit":
        os._exit(73)
    signal.pause()
    return 1


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("role", choices=("writer", "crasher"))
    p.add_argument("--root", required=True)
    p.add_argument("--worker", default="0")
    p.add_argument("--strategy", default="Q0")
    p.add_argument("--authority")
    p.add_argument("--ledger", default="")
    p.add_argument("--state", default="")
    p.add_argument("--key", default="key")
    p.add_argument("--publish-ns", type=int, default=0)
    p.add_argument("--check-ns", type=int, default=0)
    p.add_argument("--now-ns", type=int, default=0)
    p.add_argument("--timeout", type=float, default=15)
    p.add_argument("--attach", action="store_true")
    p.add_argument("--clock", choices=("controlled", "real"), default="controlled")
    p.add_argument("--death", choices=("exit", "kill", "release"), default="exit")
    ns = p.parse_args()
    return writer(ns) if ns.role == "writer" else crasher(ns)


if __name__ == "__main__":
    raise SystemExit(main())
