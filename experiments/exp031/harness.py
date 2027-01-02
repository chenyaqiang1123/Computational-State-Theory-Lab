"""EXP-031 controlled harness: two independent persistent watermarks (authority + lease)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import re
from contextlib import closing
from pathlib import Path

from cst.backends import SQLiteArtifactManager
from cst.federation import ArtifactRef
from .audit import NAMES, audit_record

T0, TTL, U, Q2_GAP_NS = 100_000_000_000, 1_000_000_000, 100_000_000, 2_000_000
MAXV = T0 + 10 * TTL
STORE_VERSION = "1"
PROTOCOL_VERSION = "EXP-031-v1"
STRATEGIES = ("Q0", "Q1", "Q2", "Q3")
SCENARIOS = tuple(f"R{i:02d}" for i in range(1, 7))
ARMS = ("N", "A", "L", "B")
PERSIST = {"N": (), "A": ("auth",), "L": ("lease",), "B": ("auth", "lease")}
LAYER_KEY = {"auth": "authority", "lease": "lease"}
LAYER_FILE = {"auth": "watermark_auth.db", "lease": "watermark_lease.db"}
FAULT_CODE = {"pre_write": 1, "mid_write": 2, "pre_anchor": 3, "pre_rename": 4}


def load_expectations():
    text = Path(__file__).with_name("protocol.md").read_text(encoding="utf-8")
    section = text.split("## 预注册期望（EXPECTATIONS_JSON）", 1)[1]
    return json.loads(re.search(r"```json\s*\n(.*?)\n```", section, re.S).group(1))


EXPECTATIONS = load_expectations()


def checksum(layer, value):
    return hashlib.sha256(f"{LAYER_KEY[layer]}:{value}:1".encode()).hexdigest()


class ControllableClock:
    def __init__(self): self.raw_ns = T0
    def set(self, value): self.raw_ns = value
    def __call__(self): return self.raw_ns


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


class TwoLayerClock:
    def __init__(self, source, arm, root):
        self.source, self.arm = source, arm
        self.root = Path(root)
        self.persist = PERSIST[arm]
        self.paths = {l: self.root / LAYER_FILE[l] for l in ("auth", "lease")}
        self.hwm = {"auth": T0, "lease": T0}
        self.pending = {"auth": T0, "lease": T0}
        self.gen = {"auth": 0, "lease": 0}
        self.persist_writes = {"auth": 0, "lease": 0}
        self.write_attempts = {"auth": 0, "lease": 0}
        self.fail_open_counts = {"auth": 0, "lease": 0}
        self.authority = None
        self.crashed = False
        self.pending_fault = None
        self.last_fault = None

    def anchor_epoch(self, layer):
        if not self.authority or not Path(self.authority).exists():
            return 0
        with sqlite3.connect(self.authority) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='wm_epoch'").fetchone():
                return 0
            row = db.execute("SELECT epoch FROM wm_epoch WHERE name=?", (LAYER_KEY[layer],)).fetchone()
        return int(row[0]) if row else 0

    def snapshot_layer(self, layer):
        path = self.paths[layer]
        snap = {"exists": path.exists(), "watermark": None, "meta": {}, "epoch": self.anchor_epoch(layer), "digest": file_digest(path)}
        if path.exists():
            try:
                with sqlite3.connect(path) as db:
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='watermark'").fetchone():
                        row = db.execute("SELECT value FROM watermark WHERE name=?", (LAYER_KEY[layer],)).fetchone()
                        snap["watermark"] = list(row) if row else None
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone():
                        snap["meta"] = {k: v for k, v in db.execute("SELECT k,v FROM meta ORDER BY k")}
            except sqlite3.DatabaseError:
                pass
        return snap

    def validate_layer_snapshot(self, layer, snap):
        if not snap or not snap.get("exists"): return 2
        meta = snap.get("meta") or {}
        if not meta and not snap.get("watermark"): return 2
        if meta.get("commit") != "committed": return 5
        row = snap.get("watermark")
        if not row: return 2
        if meta.get("version") != "1": return 6
        value = row[0]
        if not isinstance(value, int) or not (T0 <= value <= MAXV): return 3
        if meta.get("checksum") != checksum(layer, value): return 3
        try:
            gen = int(meta.get("gen"))
        except (TypeError, ValueError):
            return 4
        return 4 if gen != snap.get("epoch") else 1

    def _write_layer(self, layer):
        value = self.hwm[layer]
        fault = None
        if self.pending_fault and self.pending_fault[0] == layer:
            fault = self.pending_fault[1]
            self.pending_fault = None
        self.write_attempts[layer] += 1
        gen = max(self.gen[layer], self.anchor_epoch(layer)) + 1
        self.last_fault = {"layer": layer, "kind": fault, "gen": gen, "value": value}
        if fault in ("pre_write", "pre_rename"):
            self.crashed = True
            return
        path = self.paths[layer]
        key = LAYER_KEY[layer]
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS watermark(name TEXT PRIMARY KEY,value INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT)")
            db.execute("INSERT OR REPLACE INTO watermark VALUES(?,?)", (key, value))
            if fault == "mid_write":
                db.execute("INSERT OR REPLACE INTO meta VALUES('version','1')")
                db.execute("INSERT OR REPLACE INTO meta VALUES('gen',?)", (str(gen),))
                db.execute("DELETE FROM meta WHERE k IN ('commit','checksum')")
            else:
                for k, v in (("version", "1"), ("checksum", checksum(layer, value)),
                             ("commit", "committed"), ("gen", str(gen))):
                    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, v))
        if fault == "mid_write":
            self.crashed = True
            return
        if fault == "pre_anchor":
            self.crashed = True
            return
        with sqlite3.connect(self.authority) as db:
            db.execute("INSERT INTO wm_epoch VALUES(?,?) ON CONFLICT(name) DO UPDATE SET epoch=max(epoch,excluded.epoch)", (key, gen))
        self.pending[layer] = value
        self.gen[layer] = gen
        self.persist_writes[layer] += 1

    def _observe(self, layer, raw):
        self.hwm[layer] = max(self.hwm[layer], raw)
        if layer in self.persist and self.hwm[layer] > self.pending[layer]:
            self._write_layer(layer)
        return self.hwm[layer]

    def auth_ns(self):
        if self.crashed: return self.hwm["auth"]
        return self._observe("auth", self.source())

    def lease_ns(self):
        if self.crashed: return self.hwm["lease"]
        return self._observe("lease", self.source())

    def restart(self):
        snaps = {l: self.snapshot_layer(l) for l in ("auth", "lease")}
        statuses, values = {}, {}
        for l in ("auth", "lease"):
            if l in self.persist:
                st = self.validate_layer_snapshot(l, snaps[l])
                statuses[l] = st
                values[l] = snaps[l]["watermark"][0] if snaps[l].get("watermark") else None
                if st == 1:
                    self.hwm[l] = self.pending[l] = values[l]
                    self.gen[l] = int(snaps[l]["meta"]["gen"])
                else:
                    self.hwm[l] = self.pending[l] = T0
                    self.gen[l] = 0
                    self.fail_open_counts[l] += 1
            else:
                statuses[l] = 0
                values[l] = None
                self.hwm[l] = self.pending[l] = T0
                self.gen[l] = 0
        self.crashed = False
        return snaps, statuses, values

    def mutate_layer(self, layer, kind):
        path = self.paths[layer]
        before = file_digest(path)
        key = LAYER_KEY[layer]
        if kind == "missing":
            if path.exists():
                path.unlink()
        else:
            with sqlite3.connect(path) as db:
                if kind == "corrupt":
                    old = db.execute("SELECT v FROM meta WHERE k='checksum'").fetchone()[0]
                    db.execute("UPDATE watermark SET value=-1 WHERE name=?", (key,))
                    db.execute("INSERT OR REPLACE INTO meta VALUES('checksum',?)", (old,))
                elif kind == "stale":
                    db.execute("INSERT OR REPLACE INTO watermark VALUES(?,?)", (key, T0))
                    for k, v in (("version", "1"), ("checksum", checksum(layer, T0)),
                                 ("commit", "committed"), ("gen", "0")):
                        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (k, v))
                elif kind == "partial":
                    db.execute("DELETE FROM watermark WHERE name=?", (key,))
                    db.execute("DELETE FROM meta WHERE k IN ('commit','checksum')")
                elif kind == "unknown_version":
                    db.execute("INSERT OR REPLACE INTO meta VALUES('version','99')")
                else:
                    raise ValueError(kind)
        return before, file_digest(path)


SCRIPTS = {
    "R01": [("revoke", 3, 5), ("set", 12), ("restore", 12), ("publish", 12), ("restart",), ("set", 5), ("restore", 5), ("publish", 5), ("restart",)],
    "R02": [("revoke", 3, 5), ("set", 9), ("restore", 9), ("set", 12, ("lease", "mid_write")), ("restart",), ("set", 5), ("publish", 5), ("restore", 5), ("restart",)],
    "R03": [("revoke", 3, 5), ("set", 9), ("restore", 9), ("set", 12, ("auth", "pre_anchor")), ("restart",), ("set", 5), ("publish", 5), ("restore", 5), ("restart",)],
    "R04": [("revoke", 3, 5), ("set", 9), ("restore", 9), ("mutate", "auth", "missing"), ("restart",), ("set", 5), ("publish", 5), ("restore", 5), ("restart",)],
    "R05": [("revoke", 3, 5), ("set", 9), ("restore", 9), ("mutate", "both", "corrupt"), ("restart",), ("set", 5), ("publish", 5), ("restore", 5), ("restart",)],
    "R06": [("revoke", 3, 5), ("set", 12), ("restore", 12), ("publish", 12), ("mutate", "lease", "stale"), ("restart",), ("set", 5), ("restore", 5), ("publish", 5), ("mutate", "auth", "corrupt"), ("restart",)],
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
    root = Path(root)
    source = ControllableClock()
    clock = TwoLayerClock(source, arm, root)
    manager, ref, token, authority, ledger = _setup(root, clock)
    key, timeline, peak, visible, revoked, attempt = f"{strategy}:{scenario_id}:{arm}", [], T0, None, None, 0
    last_raw, rollback_seen, restart_count = T0, False, 0

    for step, action in enumerate(SCRIPTS[scenario_id], 1):
        if action[0] == "mutate":
            targets = ("auth", "lease") if action[1] == "both" else (action[1],)
            kind = action[2]
            applied, records = [], []
            for l in targets:
                if l in clock.persist:
                    before, after = clock.mutate_layer(l, kind)
                    applied.append(l)
                else:
                    before, after = None, None
                records.append({"layer": l, "kind": kind, "applied": l in clock.persist,
                                "digest_before": before, "digest_after": after})
            rows = _rows(manager.path, token)
            timeline.append({"step": step, "op": "mutate", "kind": kind, "targets": list(targets),
                "applied": applied, "mutations": records, "digest_before": records[0]["digest_before"] if len(records) == 1 else None,
                "digest_after": records[0]["digest_after"] if len(records) == 1 else None,
                "raw_ns": source(), "auth_ns": clock.hwm["auth"], "lease_ns": clock.hwm["lease"],
                "peak_auth_before": peak, "outcome": "OK", "inserted": False, "count": None, "attempt": None,
                "after_rollback": rollback_seen, "predicate_lease": False, "predicate_visible": False,
                "lease_rows_before": rows, "lease_rows_snapshot": rows,
                "results_snapshot": _results(authority, key)})
            continue
        if action[0] == "restart":
            before = _rows(manager.path, token)
            snaps, statuses, values = clock.restart()
            restart_count += 1
            timeline.append({"step": step, "op": "restart", "restart_index": restart_count,
                "snapshots": snaps, "statuses": statuses, "values": values,
                "store_digests": {l: snaps[l]["digest"] for l in snaps},
                "raw_ns": source(), "auth_ns": clock.hwm["auth"], "lease_ns": clock.hwm["lease"],
                "peak_auth_before": peak, "outcome": "OK", "inserted": False, "count": None, "attempt": None,
                "after_rollback": rollback_seen, "predicate_lease": False, "predicate_visible": False,
                "lease_rows_before": before, "lease_rows_snapshot": _rows(manager.path, token),
                "results_snapshot": _results(authority, key)})
            continue
        op, value, *extra = action
        fault_spec = extra[0] if op == "set" and extra else None
        raw = T0 + value * U
        source.set(raw)
        if fault_spec:
            clock.pending_fault = fault_spec
        auth = clock.auth_ns()
        if clock.crashed:
            lease = clock.hwm["lease"]
            clock.pending_fault = None
            peak_before = peak; peak = max(peak, auth)
            lf = clock.last_fault
            snaps = {l: clock.snapshot_layer(l) for l in ("auth", "lease")}
            timeline.append({"step": step, "op": "write_fault", "trigger_op": op, "kind": lf["kind"],
                "fault_layer": lf["layer"], "value": lf["value"], "gen": lf["gen"],
                "snapshots": snaps, "store_digests": {l: snaps[l]["digest"] for l in snaps},
                "epochs": {"auth": clock.anchor_epoch("auth"), "lease": clock.anchor_epoch("lease")},
                "observed": {"auth": True, "lease": False},
                "raw_ns": raw, "auth_ns": auth, "lease_ns": lease, "peak_auth_before": peak_before,
                "outcome": "FAULT", "inserted": False, "count": None, "attempt": None,
                "after_rollback": rollback_seen, "predicate_lease": False, "predicate_visible": False,
                "lease_rows_before": _rows(manager.path, token),
                "lease_rows_snapshot": _rows(manager.path, token),
                "results_snapshot": _results(authority, key)})
            continue
        lease = clock.lease_ns()
        if clock.crashed:
            clock.pending_fault = None
            peak_before = peak; peak = max(peak, auth)
            lf = clock.last_fault
            snaps = {l: clock.snapshot_layer(l) for l in ("auth", "lease")}
            timeline.append({"step": step, "op": "write_fault", "trigger_op": op, "kind": lf["kind"],
                "fault_layer": lf["layer"], "value": lf["value"], "gen": lf["gen"],
                "snapshots": snaps, "store_digests": {l: snaps[l]["digest"] for l in snaps},
                "epochs": {"auth": clock.anchor_epoch("auth"), "lease": clock.anchor_epoch("lease")},
                "observed": {"auth": True, "lease": True},
                "raw_ns": raw, "auth_ns": auth, "lease_ns": lease, "peak_auth_before": peak_before,
                "outcome": "FAULT", "inserted": False, "count": None, "attempt": None,
                "after_rollback": rollback_seen, "predicate_lease": False, "predicate_visible": False,
                "lease_rows_before": _rows(manager.path, token),
                "lease_rows_snapshot": _rows(manager.path, token),
                "results_snapshot": _results(authority, key)})
            continue
        clock.pending_fault = None
        peak_before = peak; peak = max(peak, auth)
        rollback_seen |= raw < last_raw; last_raw = raw
        before = _rows(manager.path, token)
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
            "lease_rows_snapshot": after, "results_snapshot": _results(authority, key)})
    record = {"scenario_id": scenario_id, "arm": arm, "strategy": strategy, "protocol_version": PROTOCOL_VERSION,
              "issued_ns": T0, "expires_ns": T0 + TTL, "revoked_at_ns": revoked, "visible_at_ns": visible,
              "actions": SCRIPTS[scenario_id], "restart_count": restart_count, "timeline": timeline}
    record["expected"] = dict(zip(NAMES, EXPECTATIONS[scenario_id][arm][strategy]))
    record.update(audit_record(record))
    return record


def run_all():
    import tempfile
    records = []
    with tempfile.TemporaryDirectory(prefix="exp031-") as tmp:
        for sid in SCENARIOS:
            for arm in ARMS:
                for strategy in STRATEGIES:
                    cell = Path(tmp) / f"{sid}-{arm}-{strategy}"; cell.mkdir()
                    records.append(run_cell(sid, arm, strategy, cell))
    return records
