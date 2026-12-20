"""Manual, single-process state tiers; payload budgets are not RSS limits.

Files and recipes are transient: this module supplies no crash recovery,
distributed authorization, concurrent access or arbitrary-object serialization.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
from typing import Callable
import zlib

from .registry import StateKey


class StateBusyError(RuntimeError):
    """A borrower or a transition currently owns the state."""


class StateIntegrityError(ValueError):
    """Materialized or rebuilt bytes do not match the registered state."""


class StateCapacityError(MemoryError):
    """The destination's published payload budget would be exceeded."""


@dataclass
class _Record:
    size: int
    digest: str
    data: bytes | None
    recipe: Callable[[], bytes] | None
    reconstructible: bool
    expires_at: float | None
    tier: str = "ram"
    codec: str | None = None
    path: Path | None = None
    file_size: int = 0
    pins: int = 0
    valid: bool = True
    busy: bool = False


class Lease:
    """Borrowed immutable bytes. Use a context manager or release explicitly."""

    def __init__(self, store: TieredStore, record: _Record):
        self._store = store
        self._record = record
        self._active = True
        self._entered = False

    @property
    def data(self) -> bytes:
        if not self._active:
            raise RuntimeError("lease already released")
        assert self._record.data is not None
        return self._record.data

    def release(self) -> None:
        if self._active:
            self._record.pins -= 1
            self._active = False

    def __enter__(self) -> bytes:
        if self._entered:
            raise RuntimeError("lease context cannot be entered twice")
        self._entered = True
        return self.data

    def __exit__(self, *_exc) -> None:
        self.release()


class TieredStore:
    """RAM ↔ file (raw/zlib) ↔ rebuild recipe, controlled explicitly by callers.

    ``tenant`` and dependency checks are contract assertions, not authentication.
    Recipes must be trusted deterministic, side-effect-free callables. Their
    captured inputs, Python metadata, filesystem caches and transition buffers
    are excluded from payload budgets. The directory is removed by close().
    """

    def __init__(self, root_path, *, max_ram_bytes=None, max_file_bytes=None):
        for limit in (max_ram_bytes, max_file_bytes):
            if limit is not None and (type(limit) is not int or limit < 0):
                raise ValueError("budgets must be non-negative integers or None")
        parent = Path(root_path)
        parent.mkdir(parents=True, exist_ok=True)
        self.directory = Path(tempfile.mkdtemp(prefix="csm-", dir=parent))
        self.max_ram_bytes = max_ram_bytes
        self.max_file_bytes = max_file_bytes
        self._records: dict[StateKey, _Record] = {}
        self._closed = False
        self._counters = {"file_restores": 0, "rebuilds": 0, "demotions": 0}

    def _open(self) -> None:
        if self._closed:
            raise RuntimeError("store is closed")

    @staticmethod
    def _key(key: StateKey) -> None:
        if not isinstance(key, StateKey):
            raise TypeError("StateKey required")
        if any(not isinstance(s, str) or not s for s in
               (key.tenant, key.identity, key.version)):
            raise ValueError("tenant, identity and version must be nonempty strings")
        if not isinstance(key.dependencies, tuple) or any(
                not isinstance(d, str) or not d for d in key.dependencies):
            raise TypeError("dependencies must be a tuple of nonempty version identifiers")

    def _entry(self, key: StateKey, tenant: str) -> _Record:
        self._open()
        self._key(key)
        if tenant != key.tenant:
            raise PermissionError("tenant mismatch")
        return self._records[key]  # Exact identity includes version and dependencies.

    def _checked(self, key, tenant, dependencies, now) -> _Record:
        entry = self._entry(key, tenant)
        if not isinstance(now, (int, float)) or not math.isfinite(now):
            raise ValueError("now must be finite")
        if dependencies != key.dependencies:
            raise ValueError("dependency mismatch")
        if not entry.valid:
            raise KeyError("invalidated state")
        if entry.expires_at is not None and now >= entry.expires_at:
            raise KeyError("expired state")
        if entry.busy:
            raise StateBusyError("transition already in progress")
        return entry

    @staticmethod
    def _idle(entry: _Record) -> None:
        if entry.pins or entry.busy:
            raise StateBusyError("state is borrowed or transitioning")

    def _budget(self, tier: str, new_size: int, replaced: int = 0) -> None:
        limit = self.max_ram_bytes if tier == "ram" else self.max_file_bytes
        used = sum((e.size if e.tier == "ram" else 0) if tier == "ram"
                   else e.file_size for e in self._records.values())
        if limit is not None and used - replaced + new_size > limit:
            raise StateCapacityError(f"{tier} payload budget exceeded")

    def register(self, key: StateKey, data: bytes, *, recipe=None,
                 expires_at=None, reconstructible=True) -> None:
        self._open()
        self._key(key)
        if key in self._records:
            raise ValueError("immutable key already registered; use a new version")
        if not isinstance(data, bytes):
            raise TypeError("immutable bytes required")
        if recipe is not None and not callable(recipe):
            raise TypeError("recipe must be callable")
        if type(reconstructible) is not bool:
            raise TypeError("reconstructible must be boolean")
        if expires_at is not None and (not isinstance(expires_at, (int, float))
                                       or not math.isfinite(expires_at)):
            raise ValueError("expires_at must be finite or None")
        self._budget("ram", len(data))
        self._records[key] = _Record(len(data), hashlib.sha256(data).hexdigest(),
                                     data, recipe, reconstructible, expires_at)

    @staticmethod
    def _verify(entry: _Record, data: bytes) -> bytes:
        if not isinstance(data, bytes):
            raise StateIntegrityError("recipe must return immutable bytes")
        if len(data) != entry.size or hashlib.sha256(data).hexdigest() != entry.digest:
            raise StateIntegrityError("state content differs from registered bytes")
        return data

    def _load(self, entry: _Record) -> bytes:
        if entry.tier == "ram":
            assert entry.data is not None
            return self._verify(entry, entry.data)
        if entry.tier == "recipe":
            if entry.recipe is None:
                raise StateIntegrityError("reconstruction recipe is unavailable")
            return self._verify(entry, entry.recipe())
        assert entry.path is not None
        with entry.path.open("rb") as handle:
            encoded = handle.read(entry.file_size + 1)
        if len(encoded) != entry.file_size:
            raise StateIntegrityError("file length differs from recorded length")
        if entry.codec == "raw":
            return self._verify(entry, encoded)
        try:
            decoder = zlib.decompressobj()
            data = decoder.decompress(encoded, entry.size + 1)
            if decoder.unconsumed_tail or decoder.unused_data or not decoder.eof:
                raise StateIntegrityError("invalid or oversized compressed state")
        except zlib.error as error:
            raise StateIntegrityError("invalid compressed state") from error
        return self._verify(entry, data)

    def acquire(self, key: StateKey, *, tenant: str, dependencies: tuple[str, ...],
                now: float) -> Lease:
        entry = self._checked(key, tenant, dependencies, now)
        if entry.tier != "ram":
            self._budget("ram", entry.size)
        entry.busy = True
        try:
            data = self._load(entry)
            old_tier = entry.tier
            if entry.path is not None:
                entry.path.unlink()  # Failure leaves the source descriptor intact.
            entry.data, entry.path, entry.codec = data, None, None
            entry.tier, entry.file_size = "ram", 0
            entry.pins += 1
            if old_tier == "file":
                self._counters["file_restores"] += 1
            elif old_tier == "recipe":
                self._counters["rebuilds"] += 1
            return Lease(self, entry)
        finally:
            entry.busy = False

    def _path(self, key: StateKey) -> Path:
        raw = json.dumps([key.tenant, key.identity, key.version, key.dependencies],
                         ensure_ascii=True, separators=(",", ":")).encode()
        return self.directory / (hashlib.sha256(raw).hexdigest() + ".state")

    def _write(self, path: Path, data: bytes) -> None:
        fd, name = tempfile.mkstemp(prefix=".pending-", dir=self.directory)
        temporary = Path(name)
        published = False
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
            published = True
        finally:
            if not published:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass  # Preserve the publication error; close() cleans leftovers.

    def demote(self, key: StateKey, *, tenant: str, dependencies: tuple[str, ...],
               now: float, codec: str = "zlib") -> None:
        entry = self._checked(key, tenant, dependencies, now)
        self._idle(entry)
        if codec not in ("raw", "zlib"):
            raise ValueError("codec must be raw or zlib")
        entry.busy = True
        try:
            data = self._load(entry)
            encoded = data if codec == "raw" else zlib.compress(data)
            self._budget("file", len(encoded), entry.file_size)
            path = self._path(key)
            self._write(path, encoded)
            entry.data, entry.path, entry.codec = None, path, codec
            entry.tier, entry.file_size = "file", len(encoded)
            self._counters["demotions"] += 1
        finally:
            entry.busy = False

    def drop_to_recipe(self, key: StateKey, *, tenant: str,
                       dependencies: tuple[str, ...], now: float) -> None:
        entry = self._checked(key, tenant, dependencies, now)
        self._idle(entry)
        if not entry.reconstructible or entry.recipe is None:
            raise ValueError("state has no authorized reconstruction contract")
        if entry.path is not None:
            entry.path.unlink()
        entry.data, entry.path, entry.codec = None, None, None
        entry.tier, entry.file_size = "recipe", 0

    def invalidate(self, key: StateKey, *, tenant: str) -> None:
        entry = self._entry(key, tenant)
        if entry.busy:
            raise StateBusyError("transition in progress")
        entry.valid = False  # Preserve bytes and existing leases; refuse new uses.

    def describe(self, key: StateKey, *, tenant: str) -> dict:
        entry = self._entry(key, tenant)
        return {"tier": entry.tier, "codec": entry.codec,
                "logical_bytes": entry.size, "digest": entry.digest,
                "ram_bytes": entry.size if entry.tier == "ram" else 0,
                "file_bytes": entry.file_size, "pins": entry.pins,
                "valid": entry.valid, "expires_at": entry.expires_at,
                "reconstructible": entry.reconstructible,
                "has_recipe": entry.recipe is not None,
                "path": str(entry.path) if entry.path is not None else None}

    def stats(self) -> dict:
        self._open()
        return {"states": len(self._records),
                "ram_bytes": sum(e.size for e in self._records.values()
                                 if e.tier == "ram"),
                "file_bytes": sum(e.file_size for e in self._records.values()),
                "active_leases": sum(e.pins for e in self._records.values()),
                **self._counters}

    def close(self) -> None:
        if self._closed:
            return
        if any(e.pins or e.busy for e in self._records.values()):
            raise StateBusyError("release leases before closing the store")
        shutil.rmtree(self.directory)
        self._records.clear()
        self._closed = True

    def __enter__(self) -> TieredStore:
        self._open()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()
