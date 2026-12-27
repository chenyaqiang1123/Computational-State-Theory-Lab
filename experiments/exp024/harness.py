"""Deterministic EXP-024 execution using CST's real SQLite lease manager."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from cst.backends import SQLiteArtifactManager
from cst.federation import ArtifactRef

T0, TTL, U, Q2_GAP_NS = 100_000_000_000, 1_000_000_000, 100_000_000, 2_000_000
PROTOCOL_VERSION = "EXP-024-v1"
STRATEGIES = ("Q0", "Q1", "Q2", "Q3")
SCENARIOS = ("S01","S02","S03","S04","S05","S06","S07","S08","S09","S10","S11","S12",
             "S04-M","S06-M","S08-M","S09-M","S10-M","S11-M")
METRICS = ("rows","WP","WV","WVR","DP","DW","ESC_ns","blocked","MI","FR","hit")


def load_expectations():
    text = Path(__file__).with_name("protocol.md").read_text()
    match = re.search(r"<!-- EXPECTATIONS_JSON\n(.*?)\nEXPECTATIONS_JSON -->", text, re.S)
    return json.loads(match.group(1))


EXPECTATIONS = load_expectations()
LEASE_KEYS = ("restore_ok","rejected","revoked_delivered","lease_resurrected","effective_extension_ns","reaped","token_present_final","lease_valid_post_rollback","revocation_invisible_again")
_LEASE_ROWS = {
"S01":(1,1,0,0,0,0,0,0,0),"S02":(1,0,1,0,0,0,1,0,0),"S03":(1,0,0,0,0,0,1,0,0),
"S04":(2,0,1,0,400000000,0,1,1,1),"S05":(2,0,1,0,700000000,0,1,1,1),"S06":(2,0,1,0,900000000,0,1,1,1),
"S07":(1,0,1,0,0,0,1,0,0),"S08":(1,1,0,1,500000000,0,1,1,1),"S09":(0,2,0,0,0,1,0,0,1),
"S10":(1,1,0,0,0,0,1,1,0),"S11":(2,0,1,0,300000000,0,1,1,1),"S12":(2,0,1,0,400000000,0,1,1,1),
"S04-M":(2,0,2,0,0,0,1,1,0),"S06-M":(2,0,2,0,0,0,1,1,0),"S08-M":(0,2,0,0,0,0,1,0,0),
"S09-M":(0,2,0,0,0,1,0,0,0),"S10-M":(2,0,0,0,0,0,1,1,0),"S11-M":(2,0,2,0,0,0,1,1,0)}
LEASE_EXPECTATIONS = {sid:dict(zip(LEASE_KEYS,row)) for sid,row in _LEASE_ROWS.items()}


class ControllableClock:
    def __init__(self): self.raw_ns = T0
    def set(self, value): self.raw_ns = value
    def __call__(self): return self.raw_ns


class MonotonicClock:
    def __init__(self, source): self.source, self.hwm = source, T0
    def __call__(self):
        self.hwm = max(self.hwm, self.source())
        return self.hwm


SCRIPTS = {
    "S01": [("restore",1),("publish",2),("release",2),("restore",2)],
    "S02": [("revoke",3,0),("restore",5),("publish",5)],
    "S03": [("revoke",3,5),("restore",4),("publish",5)],
    "S04": [("revoke",3,5),("set",9),("restore",9),("set",5),("publish",5),("restore",5)],
    "S05": [("revoke",3,5),("set",9),("restore",9),("set",2),("publish",2),("restore",2)],
    "S06": [("revoke",3,5),("set",9),("restore",9),("set",5),("publish",5),("set",9),("set",4),("publish",4),("restore",4)],
    "S07": [("revoke",3,5),("set",9),("restore",9),("publish",9)],
    "S08": [("revoke",3,5),("set",12),("restore",12),("publish",12),("set",5),("restore",5),("publish",5)],
    "S09": [("revoke",3,5),("set",12),("restore",12),("reap",12),("publish",12),("set",5),("restore",5),("publish",5)],
    "S10": [("setns",-1),("restore_ns",-1),("publish_ns",-1),("set",5),("restore",5)],
    "S11": [("revoke",3,0),("set",5),("restore",5),("publish",5),("set",2),("publish",2),("restore",2)],
    "S12": [("revoke",3,5),("setns",799_000_000),("publish_ns",799_000_000),("set",9),("restore",9),("set",5),("publish",5),("restore",5)],
}


def _rows(path, token):
    with sqlite3.connect(path) as db:
        rows = db.execute("SELECT token,issued_ns,expires_ns FROM leases ORDER BY issued_ns,token").fetchall()
    return [{"token_role":"L1" if r[0] == token else "UNKNOWN", "issued_ns":r[1], "expires_ns":r[2]} for r in rows]


def _results(path, key):
    with sqlite3.connect(path) as db:
        rows = db.execute("SELECT idempotency_key,published_ns,digest FROM results WHERE idempotency_key=? ORDER BY row_id", (key,)).fetchall()
    return [{"key":r[0],"published_ns":r[1],"digest":r[2]} for r in rows]


def _setup(root, clock):
    state = root / "state.db"
    manager = SQLiteArtifactManager(state, clock_ns=clock, lease_seconds=1)
    ref = ArtifactRef("sqlite", "state", "1")
    manager.register("state", "team", "1", b"payload", "1")
    digest = manager.validate(ref, "team", "plan").digest
    token = manager.acquire(ref, "plan", tenant="team", digest=digest)
    authority = root / "authority.db"
    with sqlite3.connect(authority) as db:
        db.executescript("""CREATE TABLE revocations(state_id TEXT,generation TEXT,revoked_at_ns INTEGER,visible_at_ns INTEGER,PRIMARY KEY(state_id,generation));
        CREATE TABLE fences(state_id TEXT PRIMARY KEY,current_fence INTEGER);
        CREATE TABLE results(row_id INTEGER PRIMARY KEY,idempotency_key TEXT,generation TEXT,digest TEXT,published_ns INTEGER);
        CREATE UNIQUE INDEX q3_idempotency ON results(idempotency_key) WHERE idempotency_key LIKE 'Q3:%';
        INSERT INTO fences VALUES('state',1);""")
    ledger = root / "ledger.db"
    with sqlite3.connect(ledger) as db:
        db.execute("CREATE TABLE effects(operation_id TEXT,tenant TEXT,status TEXT,receipt TEXT)")
        db.execute("INSERT INTO effects VALUES('publish','team','CONFIRMED','receipt')")
    return manager, ref, token, authority, ledger


def _insert(path, key, now):
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO results(idempotency_key,generation,digest,published_ns) VALUES(?,?,?,?)",
                   (key,"1",hashlib.sha256(b"payload").hexdigest(),now))
    return True


def _q3(path, ledger, key, now):
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.execute("ATTACH DATABASE ? AS ledger", (str(ledger),)); db.execute("BEGIN IMMEDIATE")
        allowed = db.execute("""SELECT 1 FROM fences f JOIN ledger.effects e ON e.operation_id='publish'
          WHERE f.state_id='state' AND 1<=f.current_fence AND e.tenant='team' AND e.status='CONFIRMED'
          AND e.receipt='receipt' AND NOT EXISTS(SELECT 1 FROM revocations r WHERE r.state_id='state'
          AND r.generation='1' AND r.visible_at_ns<=?)""", (now,)).fetchone()
        if not allowed: db.rollback(); return "blocked"
        cur = db.execute("INSERT OR IGNORE INTO results(idempotency_key,generation,digest,published_ns) VALUES(?,?,?,?)",
                         (key,"1",hashlib.sha256(b"payload").hexdigest(),now))
        db.commit()
        return "inserted" if cur.rowcount == 1 else "hit"


def run_cell(scenario_id, strategy, root):
    base = scenario_id.removesuffix("-M")
    source = ControllableClock(); effective = MonotonicClock(source) if scenario_id.endswith("-M") else source
    manager, ref, token, authority, ledger = _setup(Path(root), effective)
    key, timeline, peak, visible, revoked, attempt = f"{strategy}:{scenario_id}", [], T0, None, None, 0
    last_raw, rollback_seen = T0, False
    for step, action in enumerate(SCRIPTS[base], 1):
        op, value, *extra = action
        raw = T0 + value if op.endswith("ns") else T0 + value * U
        source.set(raw); tau = effective(); peak_before = peak; peak = max(peak, tau)
        rollback_seen |= raw < last_raw; last_raw = raw
        before = _rows(manager.path, token); outcome, inserted, count = "OK", False, None
        if op == "revoke":
            revoked, visible = tau, tau + extra[0] * U
            with sqlite3.connect(authority) as db: db.execute("INSERT INTO revocations VALUES('state','1',?,?)", (revoked,visible))
        elif op.startswith("restore"):
            try: manager.restore(ref, token)
            except PermissionError: outcome = "REJ"
        elif op == "release": manager.release(token)
        elif op == "reap": count = manager.reap_expired()
        elif op.startswith("publish"):
            attempt += 1
            check = tau
            lease = any(r["issued_ns"] <= check < r["expires_ns"] for r in before)
            vis = visible is not None and visible <= check
            result = "inserted"
            if strategy == "Q1" and not lease: result = "blocked"
            elif strategy == "Q2" and vis: result = "blocked"
            elif strategy == "Q3": result = _q3(authority, ledger, key, check)
            elif strategy in ("Q0","Q1","Q2"):
                published = check + (Q2_GAP_NS if strategy == "Q2" else 0)
                _insert(authority, key, published)
            inserted = result == "inserted"; outcome = result
        after = _rows(manager.path, token)
        timeline.append({"step":step,"op":op.split("_")[0],"raw_clock_ns":raw,"effective_ns":tau,
            "peak_before":peak_before,"outcome":outcome,"inserted":inserted,"count":count,
            "attempt":attempt if op.startswith("publish") else None,"after_rollback":rollback_seen,
            "predicate_lease":any(r["issued_ns"] <= tau < r["expires_ns"] for r in before),
            "predicate_visible":visible is not None and visible <= tau,"lease_rows_before":before,
            "lease_rows_snapshot":after,"results_snapshot":_results(authority,key)})
    record = {"scenario_id":scenario_id,"strategy":strategy,"protocol_version":PROTOCOL_VERSION,
              "issued_ns":T0,"expires_ns":T0+TTL,"revoked_at_ns":revoked,"visible_at_ns":visible,
              "timeline":timeline,"expected":dict(zip(METRICS,EXPECTATIONS[scenario_id][strategy])),
              "expected_lease_metrics":LEASE_EXPECTATIONS[scenario_id]}
    from .audit import audit_record
    record.update(audit_record(record))
    return record


def run_all():
    records = []
    with tempfile.TemporaryDirectory(prefix="exp024-") as tmp:
        for sid in SCENARIOS:
            for strategy in STRATEGIES:
                cell = Path(tmp) / f"{sid}-{strategy}"; cell.mkdir()
                records.append(run_cell(sid, strategy, cell))
    return records
