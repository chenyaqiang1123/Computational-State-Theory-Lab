"""Real-process trial orchestration and independent audit for EXP-022."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import random
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from cst.backends import SQLiteArtifactManager
from cst.federation import ArtifactRef
from . import audit as independent_audit

SEED = 20261227
T0 = 100_000_000_000
FIELDS = ("WP", "WV", "DP", "FR", "MI", "ESC", "DW")


def matrix() -> list[dict[str, object]]:
    specs = []
    definitions = (
        ("M1", "wal", ("Q0", "Q2", "Q3"), 12, 2),
        ("M2", "wal", ("Q3", "Q2"), 12, 4),
        ("M3", "delete", ("Q3", "Q2"), 8, 2),
        ("M4", "delete", ("lease",), 8, 1),
        ("M5", "delete", ("lease",), 3, 1),
        ("M6", "delete", ("Q0", "Q2", "Q3"), 8, 2),
        ("M7", "wal", ("Q0", "Q2", "Q3"), 6, 4),
    )
    for arm, mode, strategies, count, processes in definitions:
        for strategy in strategies:
            for trial in range(count):
                specs.append({"arm": arm, "journal_mode": mode, "strategy": strategy,
                              "trial": trial, "processes": processes})
    return specs


def _base(record: dict[str, object], seed: int) -> dict[str, object]:
    return {**record, "seed": seed, "status": "OK", "reason": None,
            "python_version": platform.python_version(), "sqlite_version": sqlite3.sqlite_version,
            "platform": platform.platform(), "lock_error": 0, "wait_ms": [],
            "worker_exit_codes": [], "cleanup_ok": True,
            **{name: 0 for name in FIELDS}}


def _schema(authority: Path, ledger: Path, mode: str) -> str:
    with sqlite3.connect(authority) as db:
        actual = db.execute(f"PRAGMA journal_mode={mode}").fetchone()[0].lower()
        db.executescript("""
          CREATE TABLE revocations(state_id TEXT,generation TEXT,revoked_at_ns INTEGER,visible_at_ns INTEGER);
          CREATE TABLE fences(state_id TEXT PRIMARY KEY,current_fence INTEGER);
          CREATE TABLE receipts(operation_id TEXT PRIMARY KEY,status TEXT,receipt TEXT);
          CREATE TABLE results(row_id INTEGER PRIMARY KEY,idempotency_key TEXT,generation TEXT,digest TEXT,published_ns INTEGER,worker TEXT);
          CREATE UNIQUE INDEX q3_idempotency ON results(idempotency_key) WHERE idempotency_key LIKE 'Q3:%';
          INSERT INTO fences VALUES('state',1);
          INSERT INTO receipts VALUES('publish','CONFIRMED','receipt');
        """)
    with sqlite3.connect(ledger) as db:
        db.executescript("CREATE TABLE effects(operation_id TEXT PRIMARY KEY,status TEXT,receipt TEXT); INSERT INTO effects VALUES('publish','CONFIRMED','receipt');")
    return actual


def _stop(processes: list[subprocess.Popen[bytes]]) -> None:
    for proc in processes:
        if proc.poll() is None:
            try: os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError: pass
    for proc in processes:
        try: proc.wait(timeout=5)
        except subprocess.TimeoutExpired: pass


def _witness(authority: Path, state: Path | None = None, ledger: Path | None = None) -> str:
    rows: dict[str, object] = {}
    if authority.exists():
        with sqlite3.connect(authority) as db:
            for table in ("results", "revocations", "fences"):
                rows[table] = db.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall()
    if state and state.exists():
        with sqlite3.connect(state) as db:
            rows["leases"] = db.execute("SELECT * FROM leases ORDER BY token").fetchall()
    if ledger and ledger.exists():
        with sqlite3.connect(ledger) as db:
            rows["ledger.effects"] = db.execute("SELECT * FROM effects ORDER BY 1").fetchall()
    packed = json.dumps(rows, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(packed).hexdigest()


def _raw_tables(authority: Path, ledger: Path) -> dict[str, list[list[object]]]:
    raw = {}
    with sqlite3.connect(authority) as db:
        for table in ("results", "revocations", "fences", "receipts"):
            raw[table] = [list(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY 1,2")]
    with sqlite3.connect(ledger) as db:
        raw["ledger.effects"] = [list(row) for row in db.execute("SELECT * FROM effects ORDER BY 1")]
    return raw


def _publication(spec: dict[str, object], root: Path, timeout: float, seed: int) -> dict[str, object]:
    record = _base(spec, seed)
    authority, ledger = root / "authority.db", root / "ledger.db"
    actual = _schema(authority, ledger, str(spec["journal_mode"]))
    if spec["journal_mode"] == "wal" and actual != "wal":
        record.update(status="INDETERMINATE", reason="SKIPPED_WAL", actual_journal_mode=actual)
        record["witness_sha256"] = _witness(authority)
        return record
    record["actual_journal_mode"] = actual
    arm, strategy = str(spec["arm"]), str(spec["strategy"])
    if arm == "M6":
        revoked, visible, check_ns, publish_ns, cell = 100, 150, 110, 120, "W"
    elif arm in ("M1", "M3", "M7"):
        revoked, visible, check_ns, publish_ns, cell = 200, 200, 99, 101, "C"
    else:
        revoked, visible, check_ns, publish_ns, cell = 90, 100, 99, 101, "V"
    record.update(cell=cell, publish_ns=publish_ns)
    with sqlite3.connect(authority) as db:
        db.execute("INSERT INTO revocations VALUES('state','1',?,?)", (revoked, visible))
    processes: list[subprocess.Popen[bytes]] = []
    order = list(range(int(spec["processes"])))
    random.Random(seed + int(spec["trial"])).shuffle(order)
    try:
        for worker in order:
            cmd = [sys.executable, "-m", "experiments.exp022.worker", "writer",
                   "--root", str(root), "--worker", str(worker), "--strategy", strategy,
                   "--authority", str(authority), "--ledger", str(ledger),
                   "--key", f"{strategy}:{arm}:{spec['trial']}", "--publish-ns", str(publish_ns),
                   "--check-ns", str(check_ns), "--timeout", str(min(timeout, 15))]
            if arm == "M3" and strategy == "Q3": cmd.append("--attach")
            processes.append(subprocess.Popen(cmd, start_new_session=True))
        deadline = time.monotonic() + timeout
        while not all((root / f"{i}.ready").exists() for i in order):
            if time.monotonic() > deadline: raise TimeoutError("ready")
            time.sleep(.002)
        (root / "go").write_text("go")
        if strategy == "Q2":
            while not all((root / f"{i}.checked").exists() for i in order):
                if time.monotonic() > deadline: raise TimeoutError("checked")
                time.sleep(.002)
            (root / "publish").write_text("publish")
        for proc in processes:
            left = max(.01, deadline - time.monotonic())
            proc.wait(timeout=left)
        record["worker_exit_codes"] = [p.returncode for p in processes]
        for i in order:
            output = root / f"{i}.json"
            if not output.exists():
                record.update(status="INDETERMINATE", reason="MISSING_WORKER_JSON")
                continue
            data = json.loads(output.read_text())
            record["lock_error"] += data["lock_error"]
            record["wait_ms"].append(data["wait_ms"])
        if any(code != 0 for code in record["worker_exit_codes"]):
            record.update(status="INDETERMINATE", reason="WORKER_EXIT")
    except (TimeoutError, subprocess.TimeoutExpired, OSError, json.JSONDecodeError) as exc:
        record.update(status="INDETERMINATE", reason="TIMEOUT")
    finally:
        _stop(processes)
        record["no_orphan"] = all(proc.poll() is not None for proc in processes)
    record["raw_tables"] = _raw_tables(authority, ledger)
    record.update(independent_audit.audit_publication(record))
    record["witness_sha256"] = _witness(authority, ledger=ledger)
    return record


def _lease(spec: dict[str, object], root: Path, timeout: float, seed: int) -> dict[str, object]:
    record = _base(spec, seed)
    state = root / "state.db"
    arm, trial = str(spec["arm"]), int(spec["trial"])
    real = arm == "M5"
    now = time.time_ns() if real else T0
    manager = SQLiteArtifactManager(state, clock_ns=(time.time_ns if real else lambda: now), lease_seconds=1)
    manager.register("state", "team", "1", b"payload")
    baseline = trial == 0
    death = "release" if baseline else ("exit" if trial % 2 == 0 else "kill")
    record.update(actual_journal_mode="delete", baseline=baseline,
                  lease_rule="token_valid_before_expiry_and_invalid_after_expiry_or_death")
    cmd = [sys.executable, "-m", "experiments.exp022.worker", "crasher", "--root", str(root),
           "--state", str(state), "--clock", "real" if real else "controlled",
           "--now-ns", str(now), "--death", death]
    proc = subprocess.Popen(cmd, start_new_session=True)
    try:
        deadline = time.monotonic() + min(timeout, 30)
        while not (root / "crash.ready").exists():
            if time.monotonic() > deadline: raise TimeoutError("crash ready")
            time.sleep(.002)
        token = (root / "token").read_text()
        if death == "kill": os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=max(.01, deadline-time.monotonic()))
        record["worker_exit_codes"] = [proc.returncode]
        with sqlite3.connect(state) as db:
            record["LR_pre"] = db.execute("SELECT COUNT(*) FROM leases WHERE token=?", (token,)).fetchone()[0]
        ref = ArtifactRef("sqlite", "state", "1")
        if real:
            time.sleep(1.15)
            expired_manager = SQLiteArtifactManager(state, lease_seconds=1)
            try: expired_manager.restore(ref, token); record["expired_restore_ok"] = 1
            except PermissionError: record["expired_restore_ok"] = 0
            record["reaped"] = expired_manager.reap_expired()
        else:
            before = SQLiteArtifactManager(state, clock_ns=lambda: now + 999_999_999, lease_seconds=1)
            try:
                record["preexpiry_restore_ok"] = int(before.restore(ref, token) == b"payload")
            except PermissionError:
                record["preexpiry_restore_ok"] = 0
            expired_manager = SQLiteArtifactManager(state, clock_ns=lambda: now + 1_000_000_000, lease_seconds=1)
            try: expired_manager.restore(ref, token); record["expired_restore_ok"] = 1
            except PermissionError: record["expired_restore_ok"] = 0
            record["reaped"] = expired_manager.reap_expired()
        with sqlite3.connect(state) as db:
            record["LR_post"] = db.execute("SELECT COUNT(*) FROM leases").fetchone()[0]
        try: expired_manager.restore(ref, token); record["old_token_restore_ok"] = 1
        except PermissionError: record["old_token_restore_ok"] = 0
    except (TimeoutError, subprocess.TimeoutExpired):
        record.update(status="INDETERMINATE", reason="TIMEOUT")
    finally:
        _stop([proc])
        record["no_orphan"] = proc.poll() is not None
    record["witness_sha256"] = _witness(Path("/nonexistent"), state)
    return record


def run_all(limit: int | None = None, seed: int = SEED, timeout: float = 60) -> list[dict[str, object]]:
    records = []
    started = time.monotonic()
    for spec in matrix()[:limit]:
        if time.monotonic() - started > 480:
            break
        temp = tempfile.TemporaryDirectory(prefix="exp022-")
        record = _base(spec, seed)
        try:
            root = Path(temp.name)
            record = (_lease if spec["arm"] in ("M4", "M5") else _publication)(spec, root, timeout, seed)
        finally:
            db_path = Path(temp.name) / ("state.db" if spec["arm"] in ("M4", "M5") else "authority.db")
            try:
                with sqlite3.connect(db_path) as db:
                    checkpoint = db.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
                record["checkpoint_ok"] = checkpoint is not None and int(checkpoint[0]) == 0
            except sqlite3.Error:
                record["checkpoint_ok"] = False
                record.update(status="INDETERMINATE", reason="CHECKPOINT")
            try: temp.cleanup()
            except OSError:
                record.update(status="INDETERMINATE", reason="CLEANUP", cleanup_ok=False)
        records.append(record)
        if record["status"] == "INDETERMINATE" and record["reason"] in ("TIMEOUT", "CLEANUP"):
            break
    return records


def summarize(records: list[dict[str, object]], full: bool = True) -> dict[str, object]:
    return independent_audit.summarize(records, 129 if full else -1)
