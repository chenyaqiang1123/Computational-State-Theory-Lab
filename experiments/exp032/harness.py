"""EXP-032 controlled harness: two independent persistent watermarks x write-time
faults x atomic replacement.  Deterministic, single process, integer steps, one
directory per cell, real SQLite files / real SHA-256.  Experiment-only; not a production recovery implementation."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import re
from contextlib import closing
from pathlib import Path

from cst.backends import SQLiteArtifactManager
from cst.federation import ArtifactRef

T0, TTL, U, Q2_GAP_NS = 100_000_000_000, 1_000_000_000, 100_000_000, 2_000_000
MAXV = T0 + 10 * TTL
STORE_VERSION = "1"
PROTOCOL_VERSION = "EXP-032-v1"
STRATEGIES = ("Q0", "Q1", "Q2", "Q3")
SCENARIOS = tuple(f"R{i:02d}" for i in range(1, 7))
ARMS = ("IO", "IC", "AO", "AC")
LAYERS = ("auth", "lease")
LAYER_KEY = {"auth": "authority", "lease": "lease"}
LAYER_FILE = {"auth": "watermark_auth.db", "lease": "watermark_lease.db"}
TEMP_FILE = {"auth": "watermark_auth.db.tmp", "lease": "watermark_lease.db.tmp"}
FAULT_CODE = {"pre_write": 1, "mid_write": 2, "pre_anchor": 3, "pre_rename": 4}


EXPECTATIONS_SHA256 = "aea82a51ab47b76aeb6cadc76d1b7d927170156834a5f351fe90ef5e2b0f9340"


def load_expectations(path=None):
    text = (Path(path) if path is not None else Path(__file__).with_name("protocol.md")).read_text(encoding="utf-8")
    blocks = re.findall(r"```json\n(.*?)\n```", text, re.S)
    if len(blocks) != 1 or hashlib.sha256(blocks[0].encode()).hexdigest() != EXPECTATIONS_SHA256:
        raise ValueError("frozen EXPECTATIONS_JSON checksum mismatch")
    return json.loads(blocks[0])


EXPECTATIONS = load_expectations()


def checksum(layer, value):
    return hashlib.sha256(f"{LAYER_KEY[layer]}:{value}:1".encode()).hexdigest()


class ControllableClock:
    def __init__(self):
        self.raw_ns = T0

    def set(self, value):
        self.raw_ns = value

    def __call__(self):
        return self.raw_ns


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


class TwoLayerWriteClock:
    """Two independent stores (authority + lease), each with own key/checksum/gen/anchor."""

    def __init__(self, source, arm, root):
        self.source = source
        self.arm = arm
        self.atomic = arm[0] == "A"
        self.policy = arm[1]
        self.root = Path(root)
        self.paths = {l: self.root / LAYER_FILE[l] for l in LAYERS}
        self.temp_paths = {l: self.root / TEMP_FILE[l] for l in LAYERS}
        self.authority = None
        self.persist_writes = {l: 0 for l in LAYERS}
        self.write_attempts = {l: 0 for l in LAYERS}
        self.fail_open_counts = {l: 0 for l in LAYERS}
        self.fail_open_restarts = 0
        self.refused_restarts = 0
        self.refused_latched = False
        self.startup_refused = 0
        self.crashed = False
        self.pending_fault = None
        self.last_fault = None
        self.reset_memory()

    def reset_memory(self):
        self.hwm = {l: T0 for l in LAYERS}
        self.pending = {l: T0 for l in LAYERS}
        self.gen = {l: 0 for l in LAYERS}

    # ---------- store / anchor readers ----------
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
        snap = {"exists": path.exists(), "watermark": None, "meta": {},
                "epoch": self.anchor_epoch(layer), "digest": file_digest(path)}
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

    def snapshot_temp(self, layer):
        path = self.temp_paths[layer]
        if not path.exists():
            return None
        snap = {"exists": True, "name": path.name, "watermark": None, "meta": {},
                "epoch": self.anchor_epoch(layer), "digest": file_digest(path)}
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

    def temp_list(self):
        out = []
        for layer in LAYERS:
            p = self.temp_paths[layer]
            if p.exists():
                out.append({"name": p.name, "digest": file_digest(p)})
        return out

    def validate(self, layer, snap):
        """Frozen validation order: missing/partial/version/value/checksum/gen!=epoch."""
        if not snap or not snap.get("exists"):
            return 2
        meta = snap.get("meta") or {}
        if not meta and not snap.get("watermark"):
            return 2
        if meta.get("commit") != "committed":
            return 5
        row = snap.get("watermark")
        if not row:
            return 2
        if meta.get("version") != "1":
            return 6
        value = row[0]
        if not isinstance(value, int) or not (T0 <= value <= MAXV):
            return 3
        if meta.get("checksum") != checksum(layer, value):
            return 3
        try:
            gen = int(meta.get("gen"))
        except (TypeError, ValueError):
            return 4
        return 4 if gen != snap.get("epoch") else 1

    # ---------- write path ----------
    def _write_layer(self, layer):
        value = self.hwm[layer]
        fault = None
        if self.pending_fault and self.pending_fault[0] == layer:
            fault = self.pending_fault[1]
            self.pending_fault = None
        self.write_attempts[layer] += 1
        gen = max(self.gen[layer], self.anchor_epoch(layer)) + 1
        self.last_fault = {"layer": layer, "kind": fault, "gen": gen, "value": value}
        path, temp, key = self.paths[layer], self.temp_paths[layer], LAYER_KEY[layer]
        if not self.atomic:
            if fault in ("pre_write", "pre_rename"):
                self.crashed = True
                return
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
        else:
            if fault == "pre_write":
                self.crashed = True
                return
            if temp.exists():
                temp.unlink()
            with sqlite3.connect(temp) as db:
                db.execute("CREATE TABLE watermark(name TEXT PRIMARY KEY,value INTEGER)")
                db.execute("CREATE TABLE meta(k TEXT PRIMARY KEY,v TEXT)")
                db.execute("INSERT INTO watermark VALUES(?,?)", (key, value))
                if fault == "mid_write":
                    db.execute("INSERT INTO meta VALUES('version','1')")
                    db.execute("INSERT INTO meta VALUES('gen',?)", (str(gen),))
                else:
                    for k, v in (("version", "1"), ("checksum", checksum(layer, value)),
                                 ("commit", "committed"), ("gen", str(gen))):
                        db.execute("INSERT INTO meta VALUES(?,?)", (k, v))
            if fault == "mid_write":
                self.crashed = True
                return
            if fault == "pre_rename":
                self.crashed = True
                return
            os.replace(temp, path)
            if fault == "pre_anchor":
                self.crashed = True
                return
        with sqlite3.connect(self.authority) as db:
            db.execute("INSERT INTO wm_epoch VALUES(?,?) ON CONFLICT(name) DO UPDATE SET "
                       "epoch=max(epoch,excluded.epoch)", (key, gen))
        self.pending[layer] = value
        self.gen[layer] = gen
        self.persist_writes[layer] += 1

    def _observe(self, layer, raw):
        self.hwm[layer] = max(self.hwm[layer], raw)
        if self.hwm[layer] > self.pending[layer]:
            self._write_layer(layer)
        return self.hwm[layer]

    def auth_ns(self):
        if self.crashed:
            return self.hwm["auth"]
        return self._observe("auth", self.source())

    def lease_ns(self):
        if self.crashed:
            return self.hwm["lease"]
        return self._observe("lease", self.source())

    def restart(self):
        snaps = {l: self.snapshot_layer(l) for l in LAYERS}
        temp_before = self.temp_list()
        statuses, values = {}, {}
        for l in LAYERS:
            statuses[l] = self.validate(l, snaps[l])
            values[l] = snaps[l]["watermark"][0] if snaps[l].get("watermark") else None
        cleaned = []
        for l in LAYERS:
            p = self.temp_paths[l]
            if p.exists():
                p.unlink()
                cleaned.append(p.name)
        temp_after = self.temp_list()
        composite = composite_status(statuses)
        self.reset_memory()
        if self.policy == "C":
            if composite != 1:
                self.refused_latched = True
                self.startup_refused = 1
                self.refused_restarts += 1
            elif not self.refused_latched:
                for l in LAYERS:
                    self.hwm[l] = self.pending[l] = values[l]
                    self.gen[l] = int(snaps[l]["meta"]["gen"])
        else:
            for l in LAYERS:
                if statuses[l] == 1:
                    self.hwm[l] = self.pending[l] = values[l]
                    self.gen[l] = int(snaps[l]["meta"]["gen"])
                else:
                    self.fail_open_counts[l] += 1
            if composite != 1:
                self.fail_open_restarts += 1
        self.crashed = False
        return snaps, statuses, values, temp_before, temp_after, cleaned

    def mutate_layer(self, layer, kind):
        path = self.paths[layer]
        before = file_digest(path)
        key = LAYER_KEY[layer]
        with sqlite3.connect(path) as db:
            if kind == "corrupt":
                old = db.execute("SELECT v FROM meta WHERE k='checksum'").fetchone()[0]
                db.execute("UPDATE watermark SET value=-1 WHERE name=?", (key,))
                db.execute("INSERT OR REPLACE INTO meta VALUES('checksum',?)", (old,))
            elif kind == "missing":
                pass
            else:
                raise ValueError(kind)
        if kind == "missing" and path.exists():
            path.unlink()
        return before, file_digest(path)


def composite_status(statuses):
    """Composite load status over the two layers: 1 iff both 1, else first non-1 (auth->lease)."""
    for layer in LAYERS:
        if statuses.get(layer) != 1:
            return statuses.get(layer)
    return 1


SCRIPTS = {
    "R01": [("revoke", 3, 5), ("set", 12), ("restore", 12), ("publish", 12), ("restart",),
            ("set", 5), ("restore", 5), ("publish", 5), ("restart",)],
    "R02": [("revoke", 3, 5), ("set", 9), ("restore", 9), ("set", 12, ("auth", "pre_write")),
            ("restart",), ("set", 5), ("restore", 5), ("publish", 5), ("restart",)],
    "R03": [("revoke", 3, 5), ("set", 9), ("restore", 9), ("set", 12, ("lease", "mid_write")),
            ("restart",), ("set", 5), ("restore", 5), ("publish", 5), ("restart",)],
    "R04": [("revoke", 3, 5), ("set", 9), ("restore", 9), ("set", 12, ("auth", "pre_anchor")),
            ("restart",), ("set", 5), ("restore", 5), ("publish", 5), ("restart",)],
    "R05": [("revoke", 3, 5), ("set", 9), ("restore", 9), ("set", 12, ("lease", "pre_rename")),
            ("restart",), ("set", 5), ("restore", 5), ("publish", 5), ("restart",)],
    "R06": [("revoke", 3, 5), ("set", 9), ("restore", 9), ("set", 12, ("lease", "pre_anchor")),
            ("restart",), ("set", 5), ("restore", 5), ("publish", 5), ("mutate", "auth", "corrupt"),
            ("restart",)],
}


def _rows(path, token):
    with sqlite3.connect(path) as db:
        rows = db.execute("SELECT token,issued_ns,expires_ns FROM leases ORDER BY issued_ns,token").fetchall()
    return [{"token_role": "L1" if r[0] == token else "UNKNOWN", "issued_ns": r[1], "expires_ns": r[2]}
            for r in rows]


def _results(path, key):
    with sqlite3.connect(path) as db:
        rows = db.execute("SELECT idempotency_key,published_ns,digest FROM results "
                          "WHERE idempotency_key=? ORDER BY row_id", (key,)).fetchall()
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
        db.executescript("""
        CREATE TABLE revocations(state_id TEXT,generation TEXT,revoked_at_ns INTEGER,visible_at_ns INTEGER,
            PRIMARY KEY(state_id,generation));
        CREATE TABLE fences(state_id TEXT PRIMARY KEY,current_fence INTEGER);
        CREATE TABLE wm_epoch(name TEXT PRIMARY KEY,epoch INTEGER);
        CREATE TABLE results(row_id INTEGER PRIMARY KEY,idempotency_key TEXT,generation TEXT,digest TEXT,
            published_ns INTEGER);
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
        db.execute("ATTACH DATABASE ? AS ledger", (str(ledger),))
        db.execute("BEGIN IMMEDIATE")
        allowed = db.execute("""SELECT 1 FROM fences f JOIN ledger.effects e ON e.operation_id='publish'
          WHERE f.state_id='state' AND 1<=f.current_fence AND e.tenant='team' AND e.status='CONFIRMED'
          AND e.receipt='receipt' AND NOT EXISTS(SELECT 1 FROM revocations r WHERE r.state_id='state'
          AND r.generation='1' AND r.visible_at_ns<=?)""", (now,)).fetchone()
        if not allowed:
            db.rollback()
            return "blocked"
        cur = db.execute("INSERT OR IGNORE INTO results(idempotency_key,generation,digest,published_ns) "
                         "VALUES(?,?,?,?)", (key, "1", hashlib.sha256(b"payload").hexdigest(), now))
        db.commit()
        return "inserted" if cur.rowcount == 1 else "hit"


def run_cell(scenario_id, arm, strategy, root):
    root = Path(root)
    source = ControllableClock()
    clock = TwoLayerWriteClock(source, arm, root)
    manager, ref, token, authority, ledger = _setup(root, clock)
    key = f"{strategy}:{scenario_id}:{arm}"
    timeline, peak, visible, revoked, attempt = [], T0, None, None, 0
    last_raw, rollback_seen, restart_count = T0, False, 0

    def base_event(step, op, raw, auth, lease, peak_before):
        rows_before = _rows(manager.path, token)
        return {"step": step, "op": op, "raw_ns": raw, "auth_ns": auth, "lease_ns": lease,
                "peak_auth_before": peak_before, "outcome": "OK", "inserted": False, "count": None,
                "attempt": None, "after_rollback": rollback_seen, "predicate_lease": False,
                "predicate_visible": False, "lease_rows_before": rows_before,
                "lease_rows_snapshot": _rows(manager.path, token),
                "results_snapshot": _results(authority, key), "temp_files": clock.temp_list()}

    for step, action in enumerate(SCRIPTS[scenario_id], 1):
        if action[0] == "mutate":
            targets = list(LAYERS) if action[1] == "both" else [action[1]]
            kind = action[2]
            applied, records = [], []
            for l in targets:
                before, after = clock.mutate_layer(l, kind)
                applied.append(l)
                records.append({"layer": l, "kind": kind, "applied": True,
                                "digest_before": before, "digest_after": after})
            ev = base_event(step, "mutate", source(), clock.hwm["auth"], clock.hwm["lease"], peak)
            ev.update({"kind": kind, "targets": targets, "applied": applied, "mutations": records,
                       "digest_before": records[0]["digest_before"], "digest_after": records[0]["digest_after"]})
            timeline.append(ev)
            continue
        if action[0] == "restart":
            snaps, statuses, values, temp_before, temp_after, cleaned = clock.restart()
            restart_count += 1
            ev = base_event(step, "restart", source(), clock.hwm["auth"], clock.hwm["lease"], peak)
            ev.update({"restart_index": restart_count, "snapshots": snaps, "statuses": statuses,
                       "values": values, "store_digests": {l: snaps[l]["digest"] for l in LAYERS},
                       "temp_before": temp_before, "temp_after": temp_after, "cleaned": cleaned})
            timeline.append(ev)
            continue
        op, value, *extra = action
        fault_spec = extra[0] if op == "set" and extra else None
        raw = T0 + value * U
        source.set(raw)
        if clock.refused_latched:
            # fail-closed latch: business action replaced by a zero-write refused event
            ev = base_event(step, "refused", raw, clock.hwm["auth"], clock.hwm["lease"], peak)
            ev.update({"outcome": "REFUSED", "trigger_op": op})
            timeline.append(ev)
            continue
        if fault_spec:
            clock.pending_fault = fault_spec
        auth_snap_before = clock.snapshot_layer("auth")["watermark"]
        auth = clock.auth_ns()

        def fault_event(observed_lease, auth_val, lease_val, peak_before):
            lf = clock.last_fault
            snaps = {l: clock.snapshot_layer(l) for l in LAYERS}
            temps = {l: clock.snapshot_temp(l) for l in LAYERS}
            ev = base_event(step, "write_fault", raw, auth_val, lease_val, peak_before)
            ev.update({"trigger_op": op, "kind": lf["kind"], "fault_layer": lf["layer"], "value": lf["value"],
                       "gen": lf["gen"], "snapshots": snaps,
                       "store_digests": {l: snaps[l]["digest"] for l in LAYERS},
                       "epochs": {l: clock.anchor_epoch(l) for l in LAYERS},
                       "observed": {"auth": True, "lease": observed_lease},
                       "auth_advanced": bool(snaps["auth"]["watermark"] is not None and
                                             snaps["auth"]["watermark"] != auth_snap_before),
                       "temp_snapshots": temps, "outcome": "FAULT"})
            return ev

        if clock.crashed:
            clock.pending_fault = None
            peak_before = peak
            peak = max(peak, auth)
            timeline.append(fault_event(False, auth, clock.hwm["lease"], peak_before))
            continue
        lease = clock.lease_ns()
        if clock.crashed:
            clock.pending_fault = None
            peak_before = peak
            peak = max(peak, auth)
            timeline.append(fault_event(True, auth, lease, peak_before))
            continue
        clock.pending_fault = None
        peak_before = peak
        peak = max(peak, auth)
        rollback_seen |= raw < last_raw
        last_raw = raw
        before = _rows(manager.path, token)
        outcome, inserted, count = "OK", False, None
        if op == "revoke":
            revoked, visible = auth, auth + extra[0] * U
            with sqlite3.connect(authority) as db:
                db.execute("INSERT INTO revocations VALUES('state','1',?,?)", (revoked, visible))
        elif op.startswith("restore"):
            try:
                manager.restore(ref, token)
            except PermissionError:
                outcome = "REJ"
        elif op == "release":
            manager.release(token)
        elif op == "reap":
            count = manager.reap_expired()
        elif op.startswith("publish"):
            attempt += 1
            lease_ok = any(r["issued_ns"] <= lease < r["expires_ns"] for r in before)
            vis = visible is not None and visible <= auth
            result = "inserted"
            if strategy == "Q1" and not lease_ok:
                result = "blocked"
            elif strategy == "Q2" and vis:
                result = "blocked"
            elif strategy == "Q3":
                result = _q3(authority, ledger, key, auth)
            elif strategy in ("Q0", "Q1", "Q2"):
                published = auth + (Q2_GAP_NS if strategy == "Q2" else 0)
                _insert(authority, key, published)
            inserted = result == "inserted"
            outcome = result
        after = _rows(manager.path, token)
        ev = base_event(step, op.split("_")[0], raw, auth, lease, peak_before)
        ev.update({"outcome": outcome, "inserted": inserted, "count": count,
                   "attempt": attempt if op.startswith("publish") else None,
                   "predicate_lease": any(r["issued_ns"] <= lease < r["expires_ns"] for r in before),
                   "predicate_visible": visible is not None and visible <= auth,
                   "lease_rows_before": before, "lease_rows_snapshot": after,
                   "results_snapshot": _results(authority, key)})
        timeline.append(ev)

    record = {"scenario_id": scenario_id, "arm": arm, "strategy": strategy, "protocol_version": PROTOCOL_VERSION,
            "issued_ns": T0, "expires_ns": T0 + TTL, "revoked_at_ns": revoked, "visible_at_ns": visible,
            "actions": SCRIPTS[scenario_id], "restart_count": restart_count, "timeline": timeline}
    from .audit import NAMES, audit_record
    record["expected"] = dict(zip(NAMES, EXPECTATIONS[scenario_id][arm][strategy]))
    record.update(audit_record(record))
    return record


def run_all():
    import tempfile
    records = []
    with tempfile.TemporaryDirectory(prefix="exp032-") as tmp:
        for sid in SCENARIOS:
            for arm in ARMS:
                for strategy in STRATEGIES:
                    cell = Path(tmp) / f"{sid}-{arm}-{strategy}"
                    cell.mkdir()
                    records.append(run_cell(sid, arm, strategy, cell))
    return records
