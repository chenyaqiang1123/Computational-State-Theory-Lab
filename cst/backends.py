"""Local byte managers. Trusted storage, one writer for the JSON manifest."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import time
from threading import RLock
import uuid

from cst.capabilities import ManagerCapabilities, ValidationEvidence


def _check(ref, tenant, record, digest=None):
    if not record or (record["tenant"], record["version"], record["generation"]) != (
        tenant,
        ref.version,
        ref.generation,
    ):
        raise ValueError("artifact tenant/version/generation mismatch")
    if digest is not None and digest != record["digest"]:
        raise ValueError("artifact changed after validation")


def _verify(payload, digest):
    if sha256(payload).hexdigest() != digest:
        raise ValueError("artifact digest mismatch")
    return payload


def _identity(state_id, tenant, version, generation):
    if not all(
        isinstance(value, str) and value.strip()
        for value in (state_id, tenant, version, generation)
    ):
        raise ValueError("missing artifact identity")


class _LocalManager:
    def __init__(self, manager_id, scope):
        self.manager_id = manager_id
        self.capabilities = ManagerCapabilities(
            manager_id,
            "1",
            frozenset({"bytes"}),
            frozenset({"RESTORABLE"}),
            frozenset({"validate", "acquire", "restore", "release"}),
            frozenset({"tenant", "version", "generation"}),
            "generation and digest checked on acquire and read",
            True,
            True,
            scope,
        )

    def validate(self, ref, tenant, plan_id):
        if ref.manager != self.manager_id:
            raise ValueError("wrong manager")
        digest = self._validated_digest(ref, tenant)
        return ValidationEvidence(
            self.manager_id,
            "1",
            plan_id,
            ref.state_id,
            ref.version,
            ref.generation,
            tenant,
            True,
            frozenset({"tenant", "version", "generation"}),
            tuple(
                (d.manager, d.state_id, d.version, d.generation)
                for d in ref.dependencies
            ),
            True,
            datetime.now(timezone.utc),
            digest,
        )


class FileArtifactManager(_LocalManager):
    """One writer instance per directory. In-memory leases die on restart."""

    def __init__(self, root, manager_id="file"):
        super().__init__(manager_id, "single writer, process-local leases")
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest = self.root / "manifest.json"
        self.leases = {}
        self._lock = RLock()

    @property
    def records(self):
        return json.loads(self.manifest.read_text()) if self.manifest.exists() else {}

    def _publish(self, path, data):
        tmp = path.with_name(uuid.uuid4().hex + ".tmp")
        try:
            tmp.write_bytes(data)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)

    def register(self, state_id, tenant, version, payload, generation="1"):
        _identity(state_id, tenant, version, generation)
        digest = sha256(payload).hexdigest()
        filename = digest + ".blob"
        with self._lock:
            records = self.records
            previous = records.get(state_id)
            retired = []
            if previous:
                old = previous.get("generation", "1")
                retired = previous.get("retired", [])
                if old == generation and (
                    previous["tenant"],
                    previous["version"],
                    previous["digest"],
                ) == (tenant, version, digest):
                    _verify((self.root / filename).read_bytes(), digest)
                    return
                if generation == old or generation in retired:
                    raise ValueError("generation reuse")
                retired = [*retired, old]
            self._publish(self.root / filename, payload)
            records[state_id] = dict(
                tenant=tenant,
                version=version,
                generation=generation,
                digest=digest,
                filename=filename,
                retired=retired,
            )
            self._publish(self.manifest, json.dumps(records, sort_keys=True).encode())

    def _read(self, ref, tenant, digest=None):
        if ref.manager != self.manager_id:
            raise ValueError("wrong manager")
        record = self.records.get(ref.state_id)
        if record:
            record.setdefault("generation", "1")
        _check(ref, tenant, record, digest)
        # Return exactly the bytes that passed the integrity check.
        data = (self.root / record["filename"]).read_bytes()
        return _verify(data, record["digest"]), record["digest"]

    def _validated_digest(self, ref, tenant):
        with self._lock:
            return self._read(ref, tenant)[1]

    def acquire(self, ref, plan_id, *, tenant, digest):
        with self._lock:
            self._read(ref, tenant, digest)
            token = uuid.uuid4().hex
            self.leases[token] = (ref, tenant, digest, plan_id)
            return token

    def restore(self, ref, lease):
        with self._lock:
            held = self.leases.get(lease)
            if held is None or held[0] != ref:
                raise PermissionError("invalid file lease")
            return self._read(ref, held[1], held[2])[0]

    def release(self, lease):
        with self._lock:
            self.leases.pop(lease, None)


class SQLiteArtifactManager(_LocalManager):
    def __init__(
        self, path, manager_id="sqlite", *, lease_seconds=30, clock_ns=time.time_ns
    ):
        if type(lease_seconds) is not int or lease_seconds <= 0:
            raise ValueError("lease_seconds must be a positive integer")
        super().__init__(manager_id, "local SQLite, persistent leases")
        self.capabilities = replace(
            self.capabilities,
            lease_semantics=self.capabilities.lease_semantics
            + f", read lease TTL {lease_seconds}s",
        )
        self._clock_ns = clock_ns
        self._ttl_ns = lease_seconds * 1_000_000_000
        self.path = str(path)
        with self._db(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS artifacts(state_id TEXT PRIMARY KEY,
                tenant TEXT,version TEXT,generation TEXT NOT NULL,payload BLOB,digest TEXT)""")
            db.execute("""CREATE TABLE IF NOT EXISTS leases(token TEXT PRIMARY KEY,
                state_id TEXT,version TEXT,generation TEXT,plan_id TEXT,tenant TEXT,digest TEXT)""")
            # Old leases without a tenant/digest cannot pass the restore join.
            for table, columns in (
                ("artifacts", {"generation": "TEXT NOT NULL DEFAULT '1'"}),
                (
                    "leases",
                    {
                        "generation": "TEXT",
                        "tenant": "TEXT",
                        "digest": "TEXT",
                        "issued_ns": "INTEGER",
                        "expires_ns": "INTEGER",
                    },
                ),
            ):
                names = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
                for name, kind in columns.items():
                    if name not in names:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
            db.execute("CREATE INDEX IF NOT EXISTS lease_expiry ON leases(expires_ns)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS generations(state_id TEXT, generation TEXT, PRIMARY KEY(state_id,generation))"
            )
            db.execute(
                "INSERT OR IGNORE INTO generations SELECT state_id,generation FROM artifacts"
            )

    @contextmanager
    def _db(self, *, write=False):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db

    def register(self, state_id, tenant, version, payload, generation="1"):
        _identity(state_id, tenant, version, generation)
        digest = sha256(payload).hexdigest()
        with self._db(write=True) as db:
            prev = db.execute(
                "SELECT tenant,version,generation,digest,payload FROM artifacts WHERE state_id=?",
                (state_id,),
            ).fetchone()
            if prev and tuple(prev)[:4] == (tenant, version, generation, digest):
                _verify(prev["payload"], digest)
                return
            try:
                db.execute(
                    "INSERT INTO generations VALUES(?,?)", (state_id, generation)
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError("generation reuse") from exc
            db.execute(
                """INSERT OR REPLACE INTO artifacts(state_id,tenant,version,generation,payload,digest)
                VALUES(?,?,?,?,?,?)""",
                (state_id, tenant, version, generation, payload, digest),
            )

    def _validated_digest(self, ref, tenant):
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM artifacts WHERE state_id=?", (ref.state_id,)
            ).fetchone()
            _check(ref, tenant, row)
            _verify(row["payload"], row["digest"])
            return row["digest"]

    @staticmethod
    def _reap(db, now):
        # Legacy tokens have no verifiable lifetime. They cannot be restored.
        return db.execute(
            "DELETE FROM leases WHERE expires_ns IS NULL OR issued_ns IS NULL OR expires_ns<=?",
            (now,),
        ).rowcount

    def reap_expired(self):
        """Explicit maintenance for an idle database. Never drops a live lease."""
        with self._db(write=True) as db:
            return self._reap(db, self._clock_ns())

    def acquire(self, ref, plan_id, *, tenant, digest):
        if ref.manager != self.manager_id:
            raise ValueError("wrong manager")
        with self._db(write=True) as db:
            row = db.execute(
                "SELECT * FROM artifacts WHERE state_id=?", (ref.state_id,)
            ).fetchone()
            _check(ref, tenant, row, digest)
            now = self._clock_ns()
            self._reap(db, now)
            token = uuid.uuid4().hex
            db.execute(
                """INSERT INTO leases(token,state_id,version,generation,plan_id,tenant,digest,issued_ns,expires_ns)
                VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    token,
                    ref.state_id,
                    ref.version,
                    ref.generation,
                    plan_id,
                    tenant,
                    digest,
                    now,
                    now + self._ttl_ns,
                ),
            )
            return token

    def restore(self, ref, lease):
        if ref.manager != self.manager_id:
            raise ValueError("wrong manager")
        with self._db() as db:
            row = db.execute(
                """SELECT a.payload,a.digest,l.issued_ns,l.expires_ns FROM artifacts a JOIN leases l
                ON a.state_id=l.state_id AND a.version=l.version AND a.generation=l.generation
                AND a.tenant=l.tenant AND a.digest=l.digest
                WHERE l.token=? AND a.state_id=? AND a.version=? AND a.generation=?""",
                (lease, ref.state_id, ref.version, ref.generation),
            ).fetchone()
            if not row or row["issued_ns"] is None or row["expires_ns"] is None:
                raise PermissionError("invalid or stale SQLite lease")
            payload = _verify(row["payload"], row["digest"])
            if not row["issued_ns"] <= self._clock_ns() < row["expires_ns"]:
                raise PermissionError("SQLite lease outside validity interval")
            return payload

    def release(self, lease):
        with self._db(write=True) as db:
            db.execute("DELETE FROM leases WHERE token=?", (lease,))
