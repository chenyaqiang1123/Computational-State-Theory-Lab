"""Deterministic EXP-027 persistent-watermark execution with real CST SQLite."""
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
PROTOCOL_VERSION = "EXP-027-v1"
STRATEGIES = ("Q0", "Q1", "Q2", "Q3")
SCENARIOS = tuple(f"R{i:02d}" for i in range(1, 6))
ARMS = ("N", "M", "D", "W")
METRICS = ("rows","WP","WV","WVR","DP","DW","ESC_ns","blocked","MI","FR","hit")
LEASE_KEYS = ("restore_ok","rejected","revoked_delivered","lease_resurrected","effective_extension_ns","reaped","token_present_final","lease_valid_post_rollback","revocation_invisible_again")
COST_KEYS = ("auth_obs_push_ns","lease_obs_push_ns","pre_issuance_ok")
RESTART_KEY = ("restart_count",)
PERS_KEYS = ("persist_writes","persist_lost","loaded_ok")


def load_expectations():
    text = Path(__file__).with_name("protocol.md").read_text()
    match = re.search(r"```json\n(\{\"R01\".*\})\n```", text, re.S)
    if not match: raise RuntimeError("missing EXPECTATIONS_JSON")
    return json.loads(match.group(1))


EXPECTATIONS = load_expectations()
class ControllableClock:
    def __init__(self): self.raw_ns = T0
    def set(self, value): self.raw_ns = value
    def __call__(self): return self.raw_ns


class LayeredClock:
    def __init__(self, source, arm, path):
        self.source,self.arm,self.path,self.hwm,self.pending=source,arm,path,T0,T0
        if arm in ("D","W"):
            with sqlite3.connect(path) as db: db.execute("CREATE TABLE IF NOT EXISTS watermark(name TEXT PRIMARY KEY,value INTEGER)")
        self.persist_writes=self.persist_lost=self.loaded_ok=0
    def _write(self,value):
        with sqlite3.connect(self.path) as db:
            row=db.execute("SELECT value FROM watermark WHERE name='combined'").fetchone(); old=row[0] if row else T0
            if value>old: db.execute("INSERT OR REPLACE INTO watermark VALUES('combined',?)",(value,)); self.persist_writes+=1
    def _now(self):
        if self.arm=="N": return self.source()
        self.hwm=max(self.hwm,self.source())
        if self.arm=="D": self._write(self.hwm)
        if self.arm=="W": self.pending=max(self.pending,self.hwm)
        return self.hwm
    auth_ns=_now
    lease_ns=_now
    def restart(self, crash=False):
        if self.arm=="W":
            if crash: self.persist_lost+=int(self.pending>T0); self.pending=T0
            else: self._write(self.pending)
        if self.arm=="M": self.hwm=T0
        if self.arm in ("D","W"):
            with sqlite3.connect(self.path) as db: row=db.execute("SELECT value FROM watermark WHERE name='combined'").fetchone()
            self.loaded_ok=int(row is not None); self.hwm=row[0] if row else T0; self.pending=self.hwm


SCRIPTS = {
    "R01": [("revoke",3,5),("set",9),("restore",9),("set",5),("publish",5),("restore",5)],
    "R02": [("revoke",3,5),("set",9),("restore",9),("restart",),("set",5),("publish",5),("restore",5)],
    "R03": [("revoke",3,5),("set",12),("restore",12),("publish",12),("restart",),("set",5),("restore",5),("publish",5)],
    "R04": [("revoke",3,5),("set",9),("crash_before_persist",),("set",5),("publish",5),("restore",5)],
    "R05": [("set",5),("restore",5),("restart",),("publish",5)],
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


def run_cell(scenario_id, arm, strategy, root):
    source = ControllableClock(); clock = LayeredClock(source, arm, Path(root)/"watermark.db")
    manager, ref, token, authority, ledger = _setup(Path(root), clock.lease_ns)
    key, timeline, peak, visible, revoked, attempt = f"{strategy}:{scenario_id}:{arm}", [], T0, None, None, 0
    last_raw, rollback_seen, restart_count = T0, False, 0
    for step, action in enumerate(SCRIPTS[scenario_id], 1):
        if action[0] in ("restart","crash_before_persist"):
            crash=action[0]=="crash_before_persist"; before=_rows(manager.path,token); clock.restart(crash)
            restart_count += 1
            timeline.append({"step":step,"op":"crash" if crash else "restart","raw_ns":source(),"auth_ns":source(),"lease_ns":source(),"peak_auth_before":peak,"outcome":"OK","inserted":False,"count":None,"attempt":None,"after_rollback":rollback_seen,"predicate_lease":False,"predicate_visible":False,"lease_rows_before":before,"lease_rows_snapshot":_rows(manager.path,token),"results_snapshot":_results(authority,key),"persist_lost":int(crash and arm=="W")})
            continue
        op, value, *extra = action
        raw = T0 + value if op.endswith("ns") else T0 + value * U
        source.set(raw); auth = clock.auth_ns(); lease = clock.lease_ns(); peak_before = peak; peak = max(peak, auth)
        rollback_seen |= raw < last_raw; last_raw = raw
        before = _rows(manager.path, token); outcome, inserted, count = "OK", False, None
        if op == "revoke":
            revoked, visible = auth, auth + extra[0] * U
            with sqlite3.connect(authority) as db: db.execute("INSERT INTO revocations VALUES('state','1',?,?)", (revoked,visible))
        elif op.startswith("restore"):
            try: manager.restore(ref, token)
            except PermissionError: outcome = "REJ"
        elif op == "release": manager.release(token)
        elif op == "reap": count = manager.reap_expired()
        elif op.startswith("publish"):
            attempt += 1
            lease_ok = any(r["issued_ns"] <= lease < r["expires_ns"] for r in before)
            vis = visible is not None and visible <= auth
            result = "inserted"
            if strategy == "Q1" and not lease_ok: result = "blocked"
            elif strategy == "Q2" and vis: result = "blocked"
            elif strategy == "Q3": result = _q3(authority, ledger, key, auth)
            elif strategy in ("Q0","Q1","Q2"):
                published = auth + (Q2_GAP_NS if strategy == "Q2" else 0)
                _insert(authority, key, published)
            inserted = result == "inserted"; outcome = result
        after = _rows(manager.path, token)
        timeline.append({"step":step,"op":op.split("_")[0],"raw_ns":raw,"auth_ns":auth,"lease_ns":lease,
            "peak_auth_before":peak_before,"outcome":outcome,"inserted":inserted,"count":count,
            "attempt":attempt if op.startswith("publish") else None,"after_rollback":rollback_seen,
            "predicate_lease":any(r["issued_ns"] <= lease < r["expires_ns"] for r in before),
            "predicate_visible":visible is not None and visible <= auth,"lease_rows_before":before,
            "lease_rows_snapshot":after,"results_snapshot":_results(authority,key)})
    values = EXPECTATIONS[scenario_id][arm][strategy]
    record = {"scenario_id":scenario_id,"arm":arm,"strategy":strategy,"protocol_version":PROTOCOL_VERSION,
              "issued_ns":T0,"expires_ns":T0+TTL,"revoked_at_ns":revoked,"visible_at_ns":visible,
              "actions":SCRIPTS[scenario_id],"restart_count":restart_count,
              "timeline":timeline,"persistence":{"persist_writes":clock.persist_writes,"persist_lost":clock.persist_lost,"loaded_ok":clock.loaded_ok},"expected":dict(zip(METRICS + LEASE_KEYS + COST_KEYS + RESTART_KEY + PERS_KEYS, values))}
    from .audit import audit_record
    record.update(audit_record(record))
    return record


def run_all():
    records = []
    with tempfile.TemporaryDirectory(prefix="exp027-") as tmp:
        for sid in SCENARIOS:
            for arm in ARMS:
                for strategy in STRATEGIES:
                    cell = Path(tmp) / f"{sid}-{arm}-{strategy}"; cell.mkdir()
                    records.append(run_cell(sid, arm, strategy, cell))
    return records
