# RFC-009 — Version-Fenced Dependency Closure
Status: draft.

The current prototype's dependency edges identify a dependency by state_id only. This is insufficient: an artifact may be replaced by a new version while the dependent artifact remains unchanged. A composite plan must pin each hard dependency to manager_id, state_id, version and generation.

## Requirements
1. A hard dependency reference MUST include manager, state_id, version and generation.
2. The plan MUST reject missing, duplicate or version-mismatched dependencies before any lease is acquired.
3. A manager MUST revalidate the exact version/generation atomically with lease acquisition, or provide a fencing token that prevents replacement until release.
4. Restore MUST verify the lease still fences the same generation.
5. If the backend cannot provide this guarantee, it must declare the limitation; the coordinator reports the plan as best-effort, not safe composite recovery.

## TOCTOU experiment
Replace a dependency between preflight and lease acquisition. The expected result is rejection or a fenced lease to the pinned generation. A successful restore of a newer generation under an old plan is a correctness failure.

This is not a claim of novelty: version pinning, leases and fencing are established distributed-systems techniques. The question is whether the composition protocol applies them consistently across independent state managers.
