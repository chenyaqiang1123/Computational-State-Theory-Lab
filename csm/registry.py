"""In-memory reference registry. No persistence or concurrency guarantee."""
from dataclasses import dataclass
import hashlib

@dataclass(frozen=True)
class StateKey:
    tenant: str
    identity: str
    version: str
    dependencies: tuple[str, ...] = ()

@dataclass(frozen=True)
class Entry:
    data: bytes
    digest: str
    expires_at: float | None
    reconstructible: bool

class Registry:
    def __init__(self):
        self._entries: dict[StateKey, Entry] = {}

    def register(self, key: StateKey, data: bytes, *, expires_at=None, reconstructible=True):
        if key in self._entries:
            raise ValueError("immutable key already registered")
        if not isinstance(data, bytes):
            raise TypeError("immutable bytes required")
        self._entries[key] = Entry(data, hashlib.sha256(data).hexdigest(), expires_at, reconstructible)

    def acquire(self, key: StateKey, *, tenant: str, now: float, dependencies: tuple[str, ...]):
        if tenant != key.tenant:
            raise PermissionError("tenant mismatch")
        entry = self._entries[key]
        if dependencies != key.dependencies:
            raise ValueError("dependency mismatch")
        if entry.expires_at is not None and now >= entry.expires_at:
            raise KeyError("expired")
        if hashlib.sha256(entry.data).hexdigest() != entry.digest:
            raise ValueError("corruption")
        return entry.data

    def evict(self, key: StateKey):
        if not self._entries[key].reconstructible:
            raise ValueError("non-reconstructible state")
        del self._entries[key]
