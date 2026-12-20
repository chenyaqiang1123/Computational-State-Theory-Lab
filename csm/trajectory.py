"""Local transactional execution records, not an external-action executor.

Callers attest receipts and verify state bytes. SQLite commit cannot guarantee
exactly-once effects in an external system. Unconfirmed intents require review.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3


class TrajectoryConflict(ValueError):
    """An immutable action or checkpoint identity has different contents."""


class NeedsReconciliation(RuntimeError):
    """An external action has an intent but no confirmed receipt."""


def _text(*values):
    if any(not isinstance(value, str) or not value for value in values):
        raise ValueError("identifiers must be nonempty strings")


def _json(value):
    def check(item):
        if isinstance(item, dict):
            if any(not isinstance(key, str) for key in item):
                raise TypeError("JSON object keys must be strings")
            for child in item.values():
                check(child)
        elif isinstance(item, list):
            for child in item:
                check(child)
        elif item is not None and type(item) not in (str, bool, int, float):
            raise TypeError("only JSON values are supported")
    check(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def verified_state_ref(*, tenant, task, identity, version, producer_version,
                       data: bytes, dependencies=()):
    """Describe bytes verified now; their future availability is not guaranteed."""
    _text(tenant, task, identity, version, producer_version)
    if not isinstance(data, bytes):
        raise TypeError("immutable bytes required")
    if not isinstance(dependencies, (tuple, list)):
        raise TypeError("dependency version identifiers required")
    for item in dependencies:
        _text(item)
    return dict(tenant=tenant, task=task, identity=identity, version=version,
                producer_version=producer_version, dependencies=list(dependencies),
                digest=hashlib.sha256(data).hexdigest(), size_bytes=len(data), verified=True)


class TrajectoryLog:
    """Single-process SQLite log. Each mutation is one local transaction."""

    def __init__(self, db_path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant TEXT NOT NULL, task TEXT NOT NULL,
                kind TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS actions (
                tenant TEXT NOT NULL, task TEXT NOT NULL, step TEXT NOT NULL,
                attempt INTEGER NOT NULL, idempotency_key TEXT NOT NULL,
                request TEXT NOT NULL, parent_sequence INTEGER,
                intent_sequence INTEGER NOT NULL REFERENCES events(seq),
                receipt_sequence INTEGER REFERENCES events(seq), receipt TEXT,
                PRIMARY KEY(tenant, task, step, attempt),
                UNIQUE(tenant, task, idempotency_key));
            CREATE TABLE IF NOT EXISTS checkpoints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant TEXT NOT NULL, task TEXT NOT NULL, name TEXT NOT NULL,
                manifest TEXT NOT NULL, UNIQUE(tenant, task, name));
        """)

    def _event(self, tenant, task, kind, payload):
        return self._db.execute(
            "INSERT INTO events(tenant,task,kind,payload) VALUES(?,?,?,?)",
            (tenant, task, kind, _json(payload))).lastrowid

    @staticmethod
    def _action(row):
        result = dict(row)
        result["request"] = json.loads(result["request"])
        result["receipt"] = json.loads(result["receipt"]) if result["receipt"] else None
        result["status"] = "confirmed" if result["receipt_sequence"] is not None else "pending"
        return result

    def _get(self, tenant, task, step, attempt):
        row = self._db.execute(
            "SELECT * FROM actions WHERE tenant=? AND task=? AND step=? AND attempt=?",
            (tenant, task, step, attempt)).fetchone()
        if row is None:
            raise KeyError("action not found in requested scope")
        return row

    def intent(self, *, tenant, task, step, attempt, idempotency_key, request,
               parent_sequence=None):
        _text(tenant, task, step, idempotency_key)
        if type(attempt) is not int or attempt < 1:
            raise ValueError("attempt must be a positive integer")
        if parent_sequence is not None and (type(parent_sequence) is not int or parent_sequence < 1):
            raise ValueError("parent event sequence must be a positive integer")
        if not isinstance(request, dict):
            raise TypeError("request must be a JSON object")
        encoded = _json(request)
        with self._db:
            old = self._db.execute("""SELECT * FROM actions WHERE tenant=? AND task=?
                AND (idempotency_key=? OR (step=? AND attempt=?))""",
                (tenant, task, idempotency_key, step, attempt)).fetchone()
            if old is not None:
                same = (old["step"], old["attempt"], old["idempotency_key"],
                        old["request"], old["parent_sequence"])
                if same != (step, attempt, idempotency_key, encoded, parent_sequence):
                    raise TrajectoryConflict("action identity reused with different contents")
                return self._action(old)
            if parent_sequence is not None:
                self._boundary(tenant, task, parent_sequence)
            seq = self._event(tenant, task, "intent", dict(step=step, attempt=attempt,
                             idempotency_key=idempotency_key, request=request,
                             parent_sequence=parent_sequence))
            self._db.execute("""INSERT INTO actions
                (tenant,task,step,attempt,idempotency_key,request,parent_sequence,intent_sequence)
                VALUES(?,?,?,?,?,?,?,?)""",
                (tenant, task, step, attempt, idempotency_key, encoded, parent_sequence, seq))
            return self._action(self._get(tenant, task, step, attempt))

    def confirm(self, *, tenant, task, step, attempt, receipt):
        _text(tenant, task, step)
        if type(attempt) is not int or attempt < 1:
            raise ValueError("attempt must be a positive integer")
        if not isinstance(receipt, dict) or not receipt:
            raise ValueError("receipt must be a nonempty JSON object")
        if receipt.get("outcome") not in ("succeeded", "failed"):
            raise ValueError("confirmed receipt requires a terminal outcome: succeeded or failed")
        encoded = _json(receipt)
        with self._db:
            old = self._get(tenant, task, step, attempt)
            if old["receipt_sequence"] is not None:
                if old["receipt"] != encoded:
                    raise TrajectoryConflict("confirmed receipt is immutable")
                return self._action(old)
            seq = self._event(tenant, task, "receipt",
                              dict(intent_sequence=old["intent_sequence"], receipt=receipt))
            self._db.execute("""UPDATE actions SET receipt_sequence=?, receipt=?
                WHERE tenant=? AND task=? AND step=? AND attempt=?""",
                (seq, encoded, tenant, task, step, attempt))
            return self._action(self._get(tenant, task, step, attempt))

    def _boundary(self, tenant, task, sequence):
        if type(sequence) is not int or sequence < 1:
            raise ValueError("event sequence must be a positive integer")
        row = self._db.execute("SELECT * FROM events WHERE seq=? AND tenant=? AND task=?",
                               (sequence, tenant, task)).fetchone()
        if row is None:
            raise ValueError("event is not committed in the requested scope")
        return row

    def checkpoint(self, *, tenant, task, name, state_refs, through_sequence):
        _text(tenant, task, name)
        if not isinstance(state_refs, list) or not state_refs:
            raise ValueError("checkpoint requires verified state references")
        identities = set()
        for ref in state_refs:
            if not isinstance(ref, dict):
                raise TypeError("state references must be JSON objects")
            _text(*(ref.get(k) for k in ("tenant", "task", "identity", "version", "producer_version")))
            if ref["tenant"] != tenant or ref["task"] != task or ref.get("verified") is not True:
                raise ValueError("state reference is unverified or outside task scope")
            digest = ref.get("digest", "")
            if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                raise ValueError("state reference requires a SHA-256 content digest")
            if type(ref.get("size_bytes")) is not int or ref["size_bytes"] < 0:
                raise ValueError("state byte length required")
            if not isinstance(ref.get("dependencies"), list):
                raise ValueError("explicit dependency versions required")
            for dependency in ref["dependencies"]:
                _text(dependency)
            if ref["identity"] in identities:
                raise ValueError("checkpoint has ambiguous state versions")
            identities.add(ref["identity"])
        manifest = dict(name=name, through_sequence=through_sequence, state_refs=state_refs)
        encoded = _json(manifest)
        with self._db:
            old = self._db.execute("SELECT manifest FROM checkpoints WHERE tenant=? AND task=? AND name=?",
                                   (tenant, task, name)).fetchone()
            if old is not None:
                if old["manifest"] != encoded:
                    raise TrajectoryConflict("checkpoint identity reused with different contents")
                return json.loads(old["manifest"])
            boundary = self._boundary(tenant, task, through_sequence)
            pending = self._db.execute("SELECT 1 FROM actions WHERE tenant=? AND task=? AND receipt_sequence IS NULL",
                                       (tenant, task)).fetchone()
            if pending is not None:
                raise NeedsReconciliation("unconfirmed external intents block checkpoints")
            last = self._db.execute("SELECT MAX(seq) FROM events WHERE tenant=? AND task=?", (tenant, task)).fetchone()[0]
            if boundary["kind"] != "receipt" or through_sequence != last:
                raise ValueError("checkpoint must bind the current confirmed task boundary")
            self._db.execute("INSERT INTO checkpoints(tenant,task,name,manifest) VALUES(?,?,?,?)",
                             (tenant, task, name, encoded))
        return json.loads(encoded)

    def events(self, *, tenant, task):
        _text(tenant, task)
        rows = self._db.execute("SELECT * FROM events WHERE tenant=? AND task=? ORDER BY seq", (tenant, task))
        return [{**dict(row), "payload": json.loads(row["payload"])} for row in rows]

    def recover(self, *, tenant, task):
        _text(tenant, task)
        rows = self._db.execute("SELECT * FROM actions WHERE tenant=? AND task=? ORDER BY intent_sequence", (tenant, task))
        actions = [self._action(row) for row in rows]
        pending = [a for a in actions if a["status"] == "pending"]
        checkpoint = self._db.execute("SELECT manifest FROM checkpoints WHERE tenant=? AND task=? ORDER BY id DESC LIMIT 1",
                                      (tenant, task)).fetchone()
        return dict(status="needs_reconciliation" if pending else "ready", pending=pending,
                    confirmed=[a for a in actions if a["status"] == "confirmed"],
                    checkpoint=json.loads(checkpoint["manifest"]) if checkpoint else None)

    def close(self):
        self._db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()
