"""Optional read-only adapter for a single raw value in a RocksDB checkpoint."""

from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import uuid

from rocksdict import AccessType, Options, Rdict

from cst.backends import _LocalManager, _verify


@dataclass(frozen=True)
class CheckpointBinding:
    """Workflow-owned expectation. Never compute this from the candidate directory."""

    tenant: str
    state_id: str
    version: str
    generation: str
    sequence: int
    digest: str


def inspect_checkpoint(path):
    """Read native sequence, identity, payload and local checksum from one handle."""
    with closing(
        Rdict(str(path), Options(raw_mode=True), access_type=AccessType.read_only())
    ) as db:
        payload = db[b"payload"]
        digest = db[b"digest"].decode("ascii")
        _verify(payload, digest)
        identity = CheckpointBinding(
            db[b"tenant"].decode(),
            db[b"state_id"].decode(),
            db[b"version"].decode(),
            db[b"generation"].decode(),
            db.latest_sequence_number(),
            digest,
        )
        return identity, payload


class RocksCheckpointManager(_LocalManager):
    """One checkpoint, one workflow binding, process-local read tokens."""

    def __init__(self, path: Path, expected: CheckpointBinding, manager_id="rocks"):
        super().__init__(
            manager_id, "read-only RocksDB checkpoint, process-local leases"
        )
        self.path = Path(path)
        self.expected = expected
        self.leases = {}

    def _read(self, ref, tenant):
        pin = self.expected
        if (ref.manager, ref.state_id, ref.version, ref.generation, tenant) != (
            self.manager_id,
            pin.state_id,
            pin.version,
            pin.generation,
            pin.tenant,
        ):
            raise PermissionError("checkpoint reference mismatch")
        identity, payload = inspect_checkpoint(self.path)
        if identity != pin:
            raise ValueError("checkpoint differs from workflow binding")
        return payload

    def _validated_digest(self, ref, tenant):
        return sha256(self._read(ref, tenant)).hexdigest()

    def acquire(self, ref, plan_id, *, tenant, digest):
        if self._validated_digest(ref, tenant) != digest:
            raise ValueError("stale checkpoint observation")
        token = uuid.uuid4().hex
        self.leases[token] = (ref, tenant, digest, plan_id)
        return token

    def restore(self, ref, lease):
        held = self.leases.get(lease)
        if held is None or held[0] != ref:
            raise PermissionError("invalid checkpoint token")
        return _verify(self._read(ref, held[1]), held[2])

    def release(self, lease):
        self.leases.pop(lease, None)
