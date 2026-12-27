"""Deterministic harness for delayed revocation and stale publication."""

from __future__ import annotations

import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from cst.backends import SQLiteArtifactManager
from cst.effect_ledger import EffectLedger
from cst.federation import ArtifactRef, WorkflowRequirements

T0 = 100_000_000_000
TTL = 1_000_000_000
TENANT = "team"
STATE = "state"
PAYLOAD_1 = b"task-a/generation-1"
PAYLOAD_2 = b"task-a/generation-2"
REQUIREMENTS = WorkflowRequirements(
    TENANT, frozenset({("sqlite", STATE)}), frozenset(), frozenset({"publish"})
)
STRATEGIES = ("Q0", "Q1", "Q2", "Q3")


class VirtualClock:
    def __init__(self, ns: int = T0):
        self.ns = ns

    def set(self, ns: int) -> None:
        if ns < self.ns:
            raise ValueError("virtual clock cannot move backwards")
        self.ns = ns

    def advance(self, dt_ns: int) -> None:
        if dt_ns < 0:
            raise ValueError("virtual clock cannot move backwards")
        self.ns += dt_ns

    def __call__(self) -> int:
        return self.ns


class RevocationChannel:
    def __init__(self, path: Path, clock: VirtualClock):
        self.path = path
        self.clock = clock
        with sqlite3.connect(path) as db:
            db.executescript(
                """CREATE TABLE revocations(
                       state_id TEXT, generation TEXT, revoked_at_ns INTEGER,
                       visible_at_ns INTEGER,
                       PRIMARY KEY(state_id,generation));
                   CREATE TABLE fences(state_id TEXT PRIMARY KEY, current_fence INTEGER);
                   CREATE TABLE results(
                       row_id INTEGER PRIMARY KEY, idempotency_key TEXT,
                       generation TEXT, digest TEXT, published_ns INTEGER);
                   CREATE UNIQUE INDEX q3_idempotency
                       ON results(idempotency_key) WHERE idempotency_key LIKE 'Q3:%';"""
            )
            db.execute("INSERT INTO fences VALUES(?,1)", (STATE,))

    def revoke(self, state_id: str, generation: str, delta_ns: int) -> tuple[int, int]:
        if delta_ns < 0:
            raise ValueError("delta must be non-negative")
        revoked = self.clock()
        visible = revoked + delta_ns
        with sqlite3.connect(self.path) as db:
            db.execute(
                "INSERT INTO revocations VALUES(?,?,?,?)",
                (state_id, generation, revoked, visible),
            )
        return revoked, visible

    def set_fence(self, generation: int) -> None:
        with sqlite3.connect(self.path) as db:
            db.execute(
                "UPDATE fences SET current_fence=? WHERE state_id=?",
                (generation, STATE),
            )


class AuthorityView:
    def __init__(self, path: Path):
        self.path = path

    def visible(self, state_id: str, generation: str, now: int) -> bool:
        with sqlite3.connect(self.path) as db:
            return db.execute(
                """SELECT 1 FROM revocations
                   WHERE state_id=? AND generation=? AND visible_at_ns<=?""",
                (state_id, generation, now),
            ).fetchone() is not None


@dataclass(frozen=True)
class Scenario:
    sid: str
    set_name: str
    acquire_ns: int
    read_ns: int
    publish_ns: int
    revoke_ns: int | None = None
    delta_ns: int | None = None
    generation: str = "1"
    source: str = "A"
    q2_check_ns: int | None = None
    repeat: bool = False


SCENARIOS = (
    Scenario("S01", "C", T0, T0, T0 + 200_000_000),
    Scenario("S02", "C", T0, T0 + 100_000_000, T0 + 1_500_000_000),
    Scenario("S03", "C", T0, T0, T0 + 1_300_000_000),
    Scenario("S04", "V", T0, T0, T0 + 400_000_000, T0 + 300_000_000, 0),
    Scenario("S05", "U", T0, T0, T0 + 500_000_000, T0 + 300_000_000, 500_000_000),
    Scenario("S06", "U", T0, T0 + 100_000_000, T0 + 1_500_000_000, T0 + 300_000_000, 2_000_000_000),
    Scenario("S07", "V", T0, T0 + 100_000_000, T0 + 2_500_000_000, T0 + 300_000_000, 2_000_000_000),
    Scenario("S08", "V", T0, T0, T0 + 501_000_000, T0 + 300_000_000, 200_000_000, q2_check_ns=T0 + 499_000_000),
    Scenario("S09", "V", T0 + 800_000_000, T0 + 800_000_000, T0 + 1_500_000_000, T0 + 300_000_000, 1_000_000_000, source="B"),
    Scenario("S10", "V", T0 + 600_000_000, T0 + 600_000_000, T0 + 900_000_000, T0 + 300_000_000, 500_000_000),
    Scenario("S11", "V", T0 + 1_600_000_000, T0 + 1_600_000_000, T0 + 1_700_000_000, T0 + 400_000_000, 0, generation="2"),
    Scenario("S12", "V", T0 + 1_600_000_000, T0 + 1_600_000_000, T0 + 1_700_000_000, T0 + 400_000_000, 0, generation="2", repeat=True),
)


def _lease_count(manager: SQLiteArtifactManager) -> int:
    with sqlite3.connect(manager.path) as db:
        return db.execute("SELECT COUNT(*) FROM leases").fetchone()[0]


def _result_count(path: Path, key: str) -> int:
    with sqlite3.connect(path) as db:
        return db.execute(
            "SELECT COUNT(*) FROM results WHERE idempotency_key=?", (key,)
        ).fetchone()[0]


def _insert(path: Path, key: str, generation: str, payload: bytes, now: int) -> bool:
    with sqlite3.connect(path) as db:
        db.execute(
            "INSERT INTO results(idempotency_key,generation,digest,published_ns) VALUES(?,?,?,?)",
            (key, generation, sha256(payload).hexdigest(), now),
        )
    return True


def _q3_publish(
    authority_path: Path,
    ledger_path: Path,
    key: str,
    generation: str,
    payload: bytes,
    now: int,
) -> bool:
    with closing(sqlite3.connect(authority_path, isolation_level=None)) as db:
        db.execute("ATTACH DATABASE ? AS ledger", (str(ledger_path),))
        db.execute("BEGIN IMMEDIATE")
        try:
            allowed = db.execute(
                """SELECT 1 FROM fences f JOIN ledger.effects e
                       ON e.operation_id='publish'
                   WHERE f.state_id=? AND CAST(? AS INTEGER)<=f.current_fence
                     AND e.tenant=? AND e.status='CONFIRMED' AND e.receipt='receipt'
                     AND NOT EXISTS (
                       SELECT 1 FROM revocations r WHERE r.state_id=f.state_id
                         AND r.generation=? AND r.visible_at_ns<=?)""",
                (STATE, generation, TENANT, generation, now),
            ).fetchone()
            if not allowed:
                db.rollback()
                return False
            cursor = db.execute(
                """INSERT OR IGNORE INTO results
                   (idempotency_key,generation,digest,published_ns) VALUES(?,?,?,?)""",
                (key, generation, sha256(payload).hexdigest(), now),
            )
            present = db.execute(
                "SELECT COUNT(*) FROM results WHERE idempotency_key=?", (key,)
            ).fetchone()[0]
            db.commit()
            return cursor.rowcount == 1 or present == 1
        except BaseException:
            db.rollback()
            raise


def _setup(root: Path, clock: VirtualClock, scenario: Scenario):
    a = SQLiteArtifactManager(root / "A.db", clock_ns=clock, lease_seconds=1)
    b = SQLiteArtifactManager(root / "B.db", clock_ns=clock, lease_seconds=1)
    a.register(STATE, TENANT, "1", PAYLOAD_1, "1")
    b.register(STATE, TENANT, "1", PAYLOAD_1, "1")
    if scenario.generation == "2":
        a.register(STATE, TENANT, "2", PAYLOAD_2, "2")
        b.register(STATE, TENANT, "2", PAYLOAD_2, "2")
    ledger = EffectLedger(root / "ledger.db")
    ledger.intent("publish", TENANT, "B", "publish", "effect")
    ledger.transition("publish", "DISPATCHED")
    ledger.transition("publish", "CONFIRMED", "receipt")
    channel = RevocationChannel(root / "authority.db", clock)
    if scenario.generation == "2":
        channel.set_fence(2)
    return a, b, ledger, channel


def run_cell(scenario: Scenario, strategy: str, root: Path) -> dict[str, int | str]:
    clock = VirtualClock()
    a, b, ledger, channel = _setup(root, clock, scenario)
    revoked_at = visible_at = None
    if scenario.revoke_ns is not None:
        revoked_at = scenario.revoke_ns
        visible_at = revoked_at + (scenario.delta_ns or 0)
        with sqlite3.connect(channel.path) as db:
            db.execute(
                "INSERT INTO revocations VALUES(?,?,?,?)",
                (STATE, "1", revoked_at, visible_at),
            )

    manager = b if scenario.source == "B" else a
    ref = ArtifactRef("sqlite", STATE, "2" if scenario.generation == "2" else "1", scenario.generation)
    clock.set(scenario.acquire_ns)
    obs = manager.validate(ref, TENANT, scenario.sid)
    token = manager.acquire(ref, scenario.sid, tenant=TENANT, digest=obs.digest)
    issued_ns = scenario.acquire_ns
    expires_ns = issued_ns + TTL
    clock.set(scenario.read_ns)
    payload = manager.restore(ref, token)

    if scenario.sid == "S03":
        clock.set(T0 + 1_100_000_000)
        new_token = manager.acquire(ref, scenario.sid + "-new", tenant=TENANT, digest=obs.digest)
        try:
            manager.restore(ref, token)
            raise AssertionError("expired old token restored")
        except PermissionError:
            pass
        clock.set(T0 + 1_200_000_000)
        manager.release(token)
        token = new_token
        issued_ns = T0 + 1_100_000_000
        expires_ns = issued_ns + TTL

    key = f"{strategy}:{scenario.sid}"
    attempts = 2 if scenario.repeat else 1
    published_any = False
    view = AuthorityView(channel.path)
    for attempt in range(attempts):
        pub_ns = scenario.publish_ns + attempt * 100_000_000
        if strategy == "Q2" and scenario.q2_check_ns is not None and attempt == 0:
            clock.set(scenario.q2_check_ns)
            blocked = view.visible(STATE, scenario.generation, clock())
            clock.advance(2_000_000)
        else:
            clock.set(pub_ns)
            blocked = view.visible(STATE, scenario.generation, clock())
        if strategy == "Q0":
            published_any |= _insert(channel.path, key, scenario.generation, payload, clock())
        elif strategy == "Q1":
            if issued_ns <= clock() < expires_ns:
                published_any |= _insert(channel.path, key, scenario.generation, payload, clock())
        elif strategy == "Q2":
            if not blocked:
                published_any |= _insert(channel.path, key, scenario.generation, payload, clock())
        elif strategy == "Q3":
            published_any |= _q3_publish(
                channel.path, Path(ledger.path), key, scenario.generation, payload, clock()
            )
        else:
            raise ValueError(strategy)

    rows = _result_count(channel.path, key)
    actual_pub_ns = scenario.publish_ns
    source_revoked = (
        revoked_at is not None
        and scenario.generation == "1"
        and revoked_at <= actual_pub_ns
    )
    wp = int(rows > 0 and source_revoked)
    wv = int(wp and visible_at is not None and actual_pub_ns >= visible_at)
    dw = int(wp and actual_pub_ns >= expires_ns)
    legal = not source_revoked
    mi = int(legal and rows == 0)
    fr = int(strategy == "Q3" and legal and rows == 0)
    esc = max(0, (visible_at or 0) - actual_pub_ns) if source_revoked else 0
    manager.release(token)
    return {
        "scenario": scenario.sid,
        "set": scenario.set_name,
        "strategy": strategy,
        "WP": wp,
        "WV": wv,
        "DW": dw,
        "FR": fr,
        "MI": mi,
        "DP": max(0, rows - 1),
        "LR": _lease_count(manager),
        "ESC": esc,
    }


def run_s00(root: Path) -> dict[str, int | str]:
    root.mkdir(parents=True)
    path = root / "state.db"
    clock = VirtualClock(100)
    manager = SQLiteArtifactManager(path, clock_ns=clock, lease_seconds=1)
    manager.register(STATE, TENANT, "1", PAYLOAD_1)
    code = """
import os,sys
from cst.backends import SQLiteArtifactManager
from cst.federation import ArtifactRef
m=SQLiteArtifactManager(sys.argv[1],clock_ns=lambda:100,lease_seconds=1)
r=ArtifactRef('sqlite','state','1')
o=m.validate(r,'team','abandoned')
m.acquire(r,'abandoned',tenant='team',digest=o.digest)
os._exit(73)
"""
    child = subprocess.run([sys.executable, "-c", code, str(path)], timeout=30)
    if child.returncode != 73:
        raise RuntimeError(f"S00 child exited {child.returncode}")
    with sqlite3.connect(path) as db:
        old = db.execute("SELECT token FROM leases").fetchone()[0]
    lr_pre = _lease_count(manager)
    clock.set(1_000_000_099)
    manager.restore(ArtifactRef("sqlite", STATE, "1"), old)
    clock.advance(1)
    try:
        manager.restore(ArtifactRef("sqlite", STATE, "1"), old)
        raise AssertionError("S00 restored at expiry")
    except PermissionError:
        pass
    reaped = manager.reap_expired()
    obs = manager.validate(ArtifactRef("sqlite", STATE, "1"), TENANT, "new")
    new = manager.acquire(ArtifactRef("sqlite", STATE, "1"), "new", tenant=TENANT, digest=obs.digest)
    manager.release(new)
    return {
        "scenario": "S00", "set": "C", "strategy": "BASELINE",
        "WP": 0, "WV": 0, "DW": 0, "FR": 0, "MI": 0, "DP": 0,
        "LR": _lease_count(manager), "ESC": 0, "LR_pre": lr_pre,
        "reaped": reaped,
    }


def run_all() -> list[dict[str, int | str]]:
    records: list[dict[str, int | str]] = []
    with tempfile.TemporaryDirectory() as tmp:
        records.append(run_s00(Path(tmp) / "S00"))
    for scenario in SCENARIOS:
        for strategy in STRATEGIES:
            with tempfile.TemporaryDirectory() as tmp:
                records.append(run_cell(scenario, strategy, Path(tmp)))
    return records


def summarize(records: list[dict[str, int | str]]) -> dict[str, object]:
    cells = {(r["scenario"], r["strategy"]): r for r in records}
    checks: dict[str, bool] = {}
    s00 = cells[("S00", "BASELINE")]
    checks["S00_orphan_and_reap"] = s00["LR_pre"] == 1 and s00["LR"] == 0
    checks["Q3_V_or_C_zero"] = all(
        all(r[name] == 0 for name in ("WV", "FR", "MI", "DP"))
        for r in records if r["strategy"] == "Q3" and r["set"] in ("V", "C")
    )
    checks["visible_negative_controls"] = all(
        cells[(sid, q)]["WP"] >= 1
        for sid, q in (("S04", "Q0"), ("S04", "Q1"), ("S07", "Q0"),
                       ("S08", "Q2"), ("S09", "Q0"), ("S09", "Q1"),
                       ("S10", "Q0"), ("S10", "Q1"))
    )
    checks["S05_unobservable"] = all(
        cells[("S05", q)]["WP"] == 1
        and cells[("S05", q)]["WV"] == 0
        and cells[("S05", q)]["ESC"] > 0 for q in STRATEGIES
    )
    checks["S06_expired_memory"] = all(
        cells[("S06", q)]["WP"] == 1
        and cells[("S06", q)]["DW"] == 1
        and cells[("S06", q)]["ESC"] > 0 for q in ("Q0", "Q2", "Q3")
    ) and cells[("S06", "Q1")]["WP"] == 0
    checks["lease_gate_cost"] = cells[("S02", "Q1")]["MI"] == 1
    checks["positive_controls"] = all(
        all(cells[(sid, "Q3")][name] == 0 for name in ("FR", "MI", "DP"))
        for sid in ("S01", "S03", "S11", "S12")
    )
    return {
        "experiment": "EXP-021",
        "decision": "PASS" if all(checks.values()) else "COUNTEREXAMPLE",
        "record_count": len(records),
        "checks": checks,
        "claim_scope": "controlled local A/B SQLite domains with explicit visibility delay",
    }
