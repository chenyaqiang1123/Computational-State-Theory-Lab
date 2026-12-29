"""Deterministic EXP-030 write-time fault prototype (experiment-local implementation)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from cst.backends import SQLiteArtifactManager
from cst.federation import ArtifactRef

T0, TTL, U, Q2_GAP_NS = 100_000_000_000, 1_000_000_000, 100_000_000, 2_000_000
STORE_VERSION = "1"
PROTOCOL_VERSION = "EXP-030-v1"
STRATEGIES = ("Q0", "Q1", "Q2", "Q3")
SCENARIOS = tuple(f"R{i:02d}" for i in range(1, 7))
ARMS = ("IO", "IC", "AO", "AC")
TEMP_NAMES = ("watermark.db.tmp",)
FAULT_CODE = {"pre_write": 1, "mid_write": 2, "pre_anchor": 3, "pre_rename": 4}

NAMES = ("rows","WP","WV","WVR","DP","DW","ESC_ns","blocked","MI","FR","hit",
         "restore_ok","rejected","revoked_delivered","lease_resurrected","effective_extension_ns",
         "reaped","token_present_final","lease_valid_post_rollback","revocation_invisible_again",
         "auth_obs_push_ns","lease_obs_push_ns","pre_issuance_ok","restart_count","persist_writes",
         "persist_lost","loaded_ok","startup_refused","load_status","mutated","fail_open","fail_closed",
         "refused_steps","first_load_status","last_load_status","fail_open_restarts","refused_restarts",
         "repaired","second_mutation","final_store_valid","post_failopen_writes",
         "write_attempts","write_faults","fault_code","live_store_damaged","anchor_lag_exposed",
         "temp_residue_after_fault","temp_cleaned_total","temp_residue_final")


def load_expectations():
    text = Path(__file__).with_name("protocol.md").read_text()
    return json.loads(re.search(r"```json\n(.*?)\n```", text, re.S).group(1))


EXPECTATIONS = load_expectations()


class ControllableClock:
    def __init__(self): self.raw_ns = T0
    def set(self, value): self.raw_ns = value
    def __call__(self): return self.raw_ns


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


class LayeredClock:
    def __init__(self, source, arm, path):
        self.source, self.arm, self.path = source, arm, path
        self.hwm = T0
        self.pending = T0
        self.authority = None
        self.gen = 0
        self.persist_writes = self.write_attempts = 0
        self.load_status = self.loaded_ok = self.startup_refused = 0
        self.refused_latched = self.fail_open_restarts = self.refused_restarts = 0
        self.crashed = False
        self.pending_fault = None
        self.last_fault_gen = None

    @property
    def atomic(self): return self.arm[0] == "A"
    @property
    def fail_open_arm(self): return self.arm[1] == "O"

    @staticmethod
    def _checksum(value):
        return hashlib.sha256(f"combined:{value}:1".encode()).hexdigest()

    def _temp_paths(self):
        return [self.path.with_name(n) for n in TEMP_NAMES]

    def _temp_list(self):
        out = []
        for p in self._temp_paths():
            if p.exists():
                out.append({"name": p.name, "digest": file_digest(p)})
        return out

    def _read(self):
        store = {"exists": self.path.exists(), "watermark": None, "meta": {}, "epoch": None}
        if self.path.exists():
            try:
                with sqlite3.connect(self.path) as db:
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='watermark'").fetchone():
                        row = db.execute("SELECT value FROM watermark WHERE name='combined'").fetchone()
                        store["watermark"] = list(row) if row else None
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone():
                        store["meta"] = {k: v for k, v in db.execute("SELECT k,v FROM meta ORDER BY k")}
            except sqlite3.DatabaseError:
                pass
        if self.authority and self.authority.exists():
            with sqlite3.connect(self.authority) as db:
                row = db.execute("SELECT epoch FROM wm_epoch WHERE name='combined'").fetchone()
                store["epoch"] = row[0] if row else None
        return store

    def _validate(self, store):
        if not store["exists"]: return 2
        meta = store.get("meta") or {}
        if not meta and not store.get("watermark"): return 2
        if meta.get("commit") != "committed": return 5
        row = store.get("watermark")
        if not row: return 2
        if meta.get("version") != "1": return 6
        value = row[0]
        if not isinstance(value, int) or not T0 <= value <= T0 + 10 * TTL: return 3
        if meta.get("checksum") != self._checksum(value): return 3
        try: gen = int(meta.get("gen"))
        except (TypeError, ValueError): return 4
        return 4 if gen != store.get("epoch") else 1

    def _write(self, value):
        fault = self.pending_fault
        self.pending_fault = None
        self.write_attempts += 1
        gen = max(self.gen, self._epoch()) + 1
        self.last_fault_gen = gen
        tmp = self.path.with_name("watermark.db.tmp")
        if not self.atomic:
            if fault in ("pre_write", "pre_rename"):
                self.crashed = True
                return
            with sqlite3.connect(self.path) as db:
                db.execute("CREATE TABLE IF NOT EXISTS watermark(name TEXT PRIMARY KEY,value INTEGER)")
                db.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT)")
                db.execute("INSERT OR REPLACE INTO watermark VALUES('combined',?)", (value,))
                if fault == "mid_write":
                    db.execute("INSERT OR REPLACE INTO meta VALUES('version','1')")
                    db.execute("INSERT OR REPLACE INTO meta VALUES('gen',?)", (str(gen),))
                    db.execute("DELETE FROM meta WHERE k IN ('commit','checksum')")
                else:
                    for k, v in (("version", "1"), ("checksum", self._checksum(value)), ("commit", "committed"), ("gen", str(gen))):
                        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, v))
            if fault == "mid_write":
                self.crashed = True
                return
            if fault == "pre_anchor":
                self.crashed = True
                return
        else:
            if fault == "pre_write":
                self.crashed = True
                return
            if tmp.exists(): tmp.unlink()
            with sqlite3.connect(tmp) as db:
                db.execute("CREATE TABLE watermark(name TEXT PRIMARY KEY,value INTEGER)")
                db.execute("CREATE TABLE meta(k TEXT PRIMARY KEY,v TEXT)")
                db.execute("INSERT INTO watermark VALUES('combined',?)", (value,))
                if fault == "mid_write":
                    db.execute("INSERT INTO meta VALUES('version','1')")
                    db.execute("INSERT INTO meta VALUES('gen',?)", (str(gen),))
                else:
                    for k, v in (("version", "1"), ("checksum", self._checksum(value)), ("commit", "committed"), ("gen", str(gen))):
                        db.execute("INSERT INTO meta VALUES(?,?)", (k, v))
            if fault == "mid_write":
                self.crashed = True
                return
            if fault == "pre_rename":
                self.crashed = True
                return
            os.replace(tmp, self.path)
            if fault == "pre_anchor":
                self.crashed = True
                return
        with sqlite3.connect(self.authority) as db:
            db.execute("INSERT INTO wm_epoch VALUES('combined',?) ON CONFLICT(name) DO UPDATE SET epoch=max(epoch,excluded.epoch)", (gen,))
        self.pending = value
        self.gen = gen
        self.persist_writes += 1

    def _now(self):
        raw = self.source()
        self.hwm = max(self.hwm, raw)
        if self.crashed:
            return self.hwm
        if self.hwm > self.pending:
            self._write(self.hwm)
        return self.hwm

    auth_ns = _now
    lease_ns = _now

    def _epoch(self):
        if not self.authority or not self.authority.exists(): return 0
        with sqlite3.connect(self.authority) as db:
            row = db.execute("SELECT epoch FROM wm_epoch WHERE name='combined'").fetchone()
        return row[0] if row else 0

    def restart(self):
        store = self._read()
        status = self._validate(store)
        temp_before = self._temp_list()
        cleaned = []
        for p in self._temp_paths():
            if p.exists():
                p.unlink()
                cleaned.append(p.name)
        temp_after = self._temp_list()
        if not self.load_status:
            self.load_status = status
            self.loaded_ok = int(status == 1)
        if self.arm[1] == "C":
            if status != 1:
                self.refused_latched = 1
                self.refused_restarts += 1
                self.startup_refused = 1
            if status == 1 and not self.refused_latched:
                self.hwm = store["watermark"][0]
                self.pending = self.hwm
                self.gen = int(store["meta"]["gen"])
        else:
            if status == 1:
                self.hwm = store["watermark"][0]
                self.pending = self.hwm
                self.gen = int(store["meta"]["gen"])
            else:
                self.hwm = self.pending = T0
                self.gen = 0
                self.fail_open_restarts += 1
        self.crashed = False
        return store, status, (store["watermark"][0] if store.get("watermark") else None), file_digest(self.path), temp_before, temp_after, cleaned


def mutate_store(clock, kind):
    before = file_digest(clock.path)
    with sqlite3.connect(clock.path) as db:
        if kind == "corrupt":
            old_checksum = db.execute("SELECT v FROM meta WHERE k='checksum'").fetchone()[0]
            db.execute("UPDATE watermark SET value=-1 WHERE name='combined'")
            db.execute("INSERT OR REPLACE INTO meta VALUES('checksum',?)", (old_checksum,))
        else:
            raise ValueError(kind)
    return before, file_digest(clock.path)


SCRIPTS = {
    "R01": [("revoke",3,5),("set",9),("restore",9),("restart",),("set",5),("publish",5),("restore",5),("restart",)],
    "R02": [("revoke",3,5),("set",9),("restore",9),("set",12,"pre_write"),("restart",),("set",5),("publish",5),("restore",5),("restart",)],
    "R03": [("revoke",3,5),("set",9),("restore",9),("set",12,"mid_write"),("restart",),("set",5),("publish",5),("restore",5),("restart",)],
    "R04": [("revoke",3,5),("set",9),("restore",9),("set",12,"pre_anchor"),("restart",),("set",5),("publish",5),("restore",5),("restart",)],
    "R05": [("revoke",3,5),("set",9),("restore",9),("set",12,"pre_rename"),("restart",),("set",5),("publish",5),("restore",5),("restart",)],
    "R06": [("revoke",3,5),("set",9),("restore",9),("set",12,"pre_anchor"),("restart",),("set",5),("restore",5),("publish",5),("mutate","corrupt"),("restart",)],
}


def _rows(path, token):
    with sqlite3.connect(path) as db:
        rows = db.execute("SELECT token,issued_ns,expires_ns FROM leases ORDER BY issued_ns,token").fetchall()
    return [{"token_role": "L1" if r[0] == token else "UNKNOWN", "issued_ns": r[1], "expires_ns": r[2]} for r in rows]


def _results(path, key):
    with sqlite3.connect(path) as db:
        rows = db.execute("SELECT idempotency_key,published_ns,digest FROM results WHERE idempotency_key=? ORDER BY row_id", (key,)).fetchall()
    return [{"key": r[0], "published_ns": r[1], "digest": r[2]} for r in rows]


def _setup(root, clock):
    state = root / "state.db"
    manager = SQLiteArtifactManager(state, clock_ns=clock.lease_ns, lease_seconds=1)
    ref = ArtifactRef("sqlite", "state", "1")
    manager.register("state", "team", "1", b"payload", "1")
    digest = manager.validate(ref, "team", "plan").digest
    token = manager.acquire(ref, "plan", tenant="team", digest=digest)
    authority = root / "authority.db"
    with sqlite3.connect(authority) as db:
        db.executescript("""CREATE TABLE revocations(state_id TEXT,generation TEXT,revoked_at_ns INTEGER,visible_at_ns INTEGER,PRIMARY KEY(state_id,generation));
        CREATE TABLE fences(state_id TEXT PRIMARY KEY,current_fence INTEGER);
        CREATE TABLE wm_epoch(name TEXT PRIMARY KEY,epoch INTEGER);
        CREATE TABLE results(row_id INTEGER PRIMARY KEY,idempotency_key TEXT,generation TEXT,digest TEXT,published_ns INTEGER);
        CREATE UNIQUE INDEX q3_idempotency ON results(idempotency_key) WHERE idempotency_key LIKE 'Q3:%';
        INSERT INTO fences VALUES('state',1);""")
    clock.authority = authority
    ledger = root / "ledger.db"
    with sqlite3.connect(ledger) as db:
        db.execute("CREATE TABLE effects(operation_id TEXT,tenant TEXT,status TEXT,receipt TEXT)")
        db.execute("INSERT INTO effects VALUES('publish','team','CONFIRMED','receipt')")
    return manager, ref, token, authority, ledger


def _insert(path, key, now):
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO results(idempotency_key,generation,digest,published_ns) VALUES(?,?,?,?)",
                   (key, "1", hashlib.sha256(b"payload").hexdigest(), now))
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
                         (key, "1", hashlib.sha256(b"payload").hexdigest(), now))
        db.commit()
        return "inserted" if cur.rowcount == 1 else "hit"


def run_cell(scenario_id, arm, strategy, root):
    source = ControllableClock(); clock = LayeredClock(source, arm, Path(root) / "watermark.db")
    manager, ref, token, authority, ledger = _setup(Path(root), clock)
    key, timeline, peak, visible, revoked, attempt = f"{strategy}:{scenario_id}:{arm}", [], T0, None, None, 0
    last_raw, rollback_seen, restart_count, refused = T0, False, 0, False
    for step, action in enumerate(SCRIPTS[scenario_id], 1):
        if action[0] == "mutate":
            clock.pending_fault = None
            before, after = mutate_store(clock, action[1])
            rows = _rows(manager.path, token)
            timeline.append({"step": step, "op": "mutate", "kind": action[1], "digest_before": before, "digest_after": after,
                "raw_ns": source(), "auth_ns": source(), "lease_ns": source(), "peak_auth_before": peak, "outcome": "OK",
                "inserted": False, "count": None, "attempt": None, "after_rollback": rollback_seen,
                "predicate_lease": False, "predicate_visible": False, "lease_rows_before": rows, "lease_rows_snapshot": rows,
                "results_snapshot": _results(authority, key), "temp_files": clock._temp_list()})
            continue
        if action[0] == "restart":
            before = _rows(manager.path, token)
            store, status, load_value, digest, temp_before, temp_after, cleaned = clock.restart()
            refused = clock.refused_latched == 1
            restart_count += 1
            timeline.append({"step": step, "op": "restart", "restart_index": restart_count, "store": store,
                "store_digest": digest, "load_status": status, "load_value": load_value,
                "startup_refused": int(clock.startup_refused), "restart_refused": int(refused),
                "temp_before": temp_before, "temp_after": temp_after, "cleaned": cleaned,
                "raw_ns": source(), "auth_ns": source(), "lease_ns": source(), "peak_auth_before": peak,
                "outcome": "REFUSED" if refused else "OK", "inserted": False, "count": None, "attempt": None,
                "after_rollback": rollback_seen, "predicate_lease": False, "predicate_visible": False,
                "lease_rows_before": before, "lease_rows_snapshot": _rows(manager.path, token),
                "results_snapshot": _results(authority, key), "temp_files": clock._temp_list()})
            continue
        if refused:
            clock.pending_fault = None
            rows = _rows(manager.path, token)
            timeline.append({"step": step, "op": "refused", "refused_op": action[0], "raw_ns": source(), "auth_ns": source(),
                "lease_ns": source(), "peak_auth_before": peak, "outcome": "REFUSED", "inserted": False, "count": None,
                "attempt": None, "after_rollback": rollback_seen, "predicate_lease": False, "predicate_visible": False,
                "lease_rows_before": rows, "lease_rows_snapshot": rows, "results_snapshot": _results(authority, key),
                "temp_files": clock._temp_list()})
            continue
        op, value, *extra = action
        fault_kind = extra[0] if op == "set" and extra else None
        raw = T0 + value * U
        source.set(raw)
        if fault_kind:
            clock.pending_fault = fault_kind
        auth = clock.auth_ns(); lease = auth if clock.crashed else clock.lease_ns()
        peak_before = peak; peak = max(peak, auth)
        rollback_seen |= raw < last_raw; last_raw = raw
        before = _rows(manager.path, token)
        if fault_kind:
            store = clock._read()
            after = _rows(manager.path, token)
            timeline.append({"step": step, "op": "write_fault", "trigger_op": op, "kind": fault_kind, "value": auth,
                "gen": clock.last_fault_gen, "store": store, "store_digest": file_digest(clock.path),
                "epoch": clock._epoch(), "temp_files": clock._temp_list(),
                "raw_ns": raw, "auth_ns": auth, "lease_ns": lease, "peak_auth_before": peak_before, "outcome": "FAULT",
                "inserted": False, "count": None, "attempt": None, "after_rollback": rollback_seen,
                "predicate_lease": False, "predicate_visible": False, "lease_rows_before": before,
                "lease_rows_snapshot": after, "results_snapshot": _results(authority, key)})
            continue
        outcome, inserted, count = "OK", False, None
        if op == "revoke":
            revoked, visible = auth, auth + extra[0] * U
            with sqlite3.connect(authority) as db:
                db.execute("INSERT INTO revocations VALUES('state','1',?,?)", (revoked, visible))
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
            elif strategy in ("Q0", "Q1", "Q2"):
                published = auth + (Q2_GAP_NS if strategy == "Q2" else 0)
                _insert(authority, key, published)
            inserted = result == "inserted"; outcome = result
        after = _rows(manager.path, token)
        timeline.append({"step": step, "op": op.split("_")[0], "raw_ns": raw, "auth_ns": auth, "lease_ns": lease,
            "peak_auth_before": peak_before, "outcome": outcome, "inserted": inserted, "count": count,
            "attempt": attempt if op.startswith("publish") else None, "after_rollback": rollback_seen,
            "predicate_lease": any(r["issued_ns"] <= lease < r["expires_ns"] for r in before),
            "predicate_visible": visible is not None and visible <= auth, "lease_rows_before": before,
            "lease_rows_snapshot": after, "results_snapshot": _results(authority, key), "temp_files": clock._temp_list()})
    values = EXPECTATIONS[scenario_id][arm][strategy]
    record = {"scenario_id": scenario_id, "arm": arm, "strategy": strategy, "protocol_version": PROTOCOL_VERSION,
              "issued_ns": T0, "expires_ns": T0 + TTL, "revoked_at_ns": revoked, "visible_at_ns": visible,
              "actions": SCRIPTS[scenario_id], "restart_count": restart_count, "timeline": timeline,
              "expected": dict(zip(NAMES, values))}
    from .audit import audit_record
    record.update(audit_record(record))
    return record


def run_all():
    records = []
    with tempfile.TemporaryDirectory(prefix="exp030-") as tmp:
        for sid in SCENARIOS:
            for arm in ARMS:
                for strategy in STRATEGIES:
                    cell = Path(tmp) / f"{sid}-{arm}-{strategy}"; cell.mkdir()
                    records.append(run_cell(sid, arm, strategy, cell))
    return records
