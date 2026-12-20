# RFC-007 — Federated Artifact Recovery Contract
Status: draft; system-design hypothesis, not a standard or novelty claim.

## 1. Motivation
Specialized managers already own their payload formats and local semantics: workflow engines own event history, stream processors own keyed state/checkpoints, CRIU/container runtimes own process images, and inference engines own KV/tensor state. CST must not absorb these data planes. The question is whether a thin federation layer can validate and coordinate a composite recovery plan across them.

## 2. Roles and authority
- Artifact manager: authoritative for artifact identity, version, compatibility, lease, integrity, restore and release.
- Effect authority: authoritative for external effect outcome, idempotency and receipt.
- Trajectory/workflow manager: authoritative for execution order, branch and checkpoint boundary.
- CST federation coordinator: validates a plan, checks dependency closure, acquires leases, invokes manager-owned restore operations, blocks on unresolved effects, and reports partial failure. It is not the source of truth for artifact bytes or external effects.

## 3. Adapter capability profile
Each adapter publishes versioned capabilities: descriptor schema versions; supported recovery classes; operations (inspect, validate, acquire, restore, transform, release); compatibility dimensions; lease semantics; integrity method; durability guarantees; cost-estimate quality; error taxonomy. Unsupported operations are explicit. The coordinator MUST NOT infer support from a successful byte fetch.

## 4. Composite recovery plan
A plan contains plan_id, tenant/security domain, checkpoint generation, artifact references, typed dependency edges, effect references, required quality bounds, and a recovery policy. Dependencies are topologically ordered; cycles require a manager-declared atomic group or are rejected. Every reference is pinned to manager identity, state ID, version and validity generation.

## 5. Protocol
1. Discover capabilities and authenticate to each owning manager.
2. Validate tenant, generation, schema, compatibility, dependency closure and effect references.
3. Preflight all required artifacts before acquiring any leases.
4. Acquire leases in deterministic order; release already acquired leases on failure.
5. Restore via each manager's native API in dependency order.
6. Reconcile effects through the authoritative effect service. Any INTENT_RECORDED, DISPATCHED, OUTCOME_UNKNOWN or COMPENSATION_PENDING status blocks continuation unless an explicit manager-defined safe policy resolves it.
7. Publish the composite checkpoint only after all required restores and effect checks succeed.
8. Release leases and emit an audit record. Partial restore is not silently reported as complete.

This protocol is not a distributed atomic transaction. A crash can occur between steps; implementations need durable plan progress, idempotent manager operations, leases/fencing and retry-safe transitions. The reference prototype models ordering and cleanup but does not provide distributed consensus or atomic commit.

## 6. Failure semantics
- Validation failure: no restore begins.
- Lease failure: release acquired leases in reverse order.
- Restore failure: report partial restore, release leases, preserve source artifacts.
- Unknown effect: block continuation; do not blindly retry.
- Manager unavailable: report indeterminate, do not claim recovery success.
- Stale generation: reject and require a new plan.

## 7. Falsifiable claim
A federation coordinator is useful only if it catches cross-manager incompatibility or recovery hazards missed by independent manager-local validation, and does so with bounded integration/runtime overhead. EXP-008 compares federation recovery with independent manager calls and deliberately injects cross-manager faults. If it adds no safety or operational value, CST should remain a conformance toolkit, not a coordinator.

## 8. Prior-art boundary
Workflow replay (Temporal), stream state/savepoints (Flink), process checkpoint/restore (CRIU), agent sandbox semantic checkpointing (Crab), cross-model inference-state admission manifests, and machine-checked resume contracts are prior art. This RFC does not claim a generic recovery coordinator as new. The experiment must establish a precise gap in composition and compare with simply orchestrating existing products.
