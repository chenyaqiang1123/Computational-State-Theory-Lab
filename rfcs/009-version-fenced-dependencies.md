# RFC-009 — Version-Fenced Dependency Closure
Status: draft.

The initial prototype's dependency edges identified a dependency by state_id only. This is insufficient: an artifact may be replaced by a new version while the dependent artifact remains unchanged. A composite plan must pin each hard dependency to manager_id, state_id, version and generation.

## Requirements
1. A hard dependency reference MUST include manager, state_id, version and generation.
2. The plan MUST reject missing, duplicate or version-mismatched dependencies before any lease is acquired.
3. A manager MUST revalidate the exact version/generation atomically with lease acquisition, or provide a fencing token that prevents replacement until release.
4. Restore MUST verify the lease still fences the same generation.
5. If the backend cannot provide this guarantee, it must declare the limitation; the coordinator reports the plan as best-effort, not safe composite recovery.

## TOCTOU experiment
Replace a dependency between preflight and lease acquisition. The expected result is rejection or a fenced lease to the pinned generation. A successful restore of a newer generation under an old plan is a correctness failure.

This is not a claim of novelty: version pinning, leases and fencing are established distributed-systems techniques. The question is whether the composition protocol applies them consistently across independent state managers.

## Local implementation and scope

The local draft now uses manager IDs as identities. For example, use
`ArtifactRef("sqlite", ...)` with the default SQLite manager, or construct it
with `manager_id="sql"` for that alias. The former two-argument adapter
methods change to `validate(ref, tenant, plan_id)` and
`acquire(ref, plan_id, tenant=tenant, digest=evidence.digest)`. Only the
RESTORABLE byte profile is implemented. The flat output rejects ambiguous
state IDs across managers. Generation IDs cannot be recycled for a state,
even after a restart, from the point the history is first recorded. The
JSON manifest assumes a single writer instance. SQLite uses a write
transaction for the lease check and insert. Pre-migration unbound leases
cannot restore. Generation history has no garbage collector. SQLite read leases are valid
from issuance (inclusive) to expiry (exclusive), with a configurable 30 s
default. Use one trusted host clock. Backward jumps inside an existing
interval can extend its effective duration. The next successful acquisition
or explicit reap_expired() removes expired and undated tokens. This is a
local read grant, not an exclusive write fence or a background service.

A workflow can supply independent `WorkflowRequirements` for its tenant,
state names, directed edges and required operation IDs. Without that input,
the coordinator can validate only declared edges and effects. This input
cannot detect a semantically wrong but internally consistent choice of
versions. The caller still owns authorization, selection of the intended
checkpoint, and the business meaning of each terminal outcome. Receipt
references here are local strings, never independent proof of execution.

Managers are trusted to check the bytes they actually return. A final pass
rereads each manager and the ledger before cleanup. These sequential reads
leave a race after each observation. No cross-manager atomic snapshot,
distributed fencing, crash recovery, or safe automatic retry is implied.
Cleanup runs in reverse order. A cleanup exception blocks completion and
is retained in `cleanup_errors` on the primary error when one exists.
