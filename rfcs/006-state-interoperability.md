# RFC-006 — Heterogeneous Computational State Interoperability Contract
Status: draft / proposed; no claim of novelty or standardization.

## 1. Problem and scope
CST does not propose one universal state representation or data plane. It proposes a small control-plane contract that lets specialized managers describe and validate whether an artifact can be acquired, transformed, restored, shared or discarded. A common envelope MUST NOT erase type-specific semantics.

## 2. State classes
A descriptor declares one recovery class:
- RECOMPUTABLE: deterministic or bounded reconstruction recipe exists.
- RESTORABLE: opaque payload can be restored under declared compatibility constraints.
- APPROXIMATE: restore/transform has an explicit quality metric, epsilon and validation procedure.
- IRREPLACEABLE: cannot safely be reconstructed or discarded; durability/replication policy is mandatory.
- EXTERNAL_EFFECT: remote or physical side effect; local snapshot is insufficient. Requires idempotency key and authoritative receipt/reconciliation protocol.
Unknown recovery class defaults to protected/unknown, never silently evictable.

## 3. Minimal descriptor
Required: schema_version, state_id, state_type, producer, producer_version, tenant, recovery_class, created_at, dependencies, payload_ref, integrity, validity, security_domain.
Conditional: reconstruction recipe and version for RECOMPUTABLE; quality metric/bound and validator for APPROXIMATE; restore compatibility for RESTORABLE; durability policy for IRREPLACEABLE; idempotency key, effect target, operation identity and authoritative receipt state for EXTERNAL_EFFECT.

payload_ref is opaque to the control plane. It may reference a specialized KV store, filesystem snapshot, object store, database or local memory. The registry stores metadata and does not claim to own bytes.

## 4. Lifecycle and transitions
States: DECLARED -> PREPARED -> AVAILABLE -> LEASED -> RELEASED; alternatives: EXPIRED, INVALID, CORRUPT, RECONCILIATION_REQUIRED, TOMBSTONED. A transition is accepted only when preconditions and actor authorization pass. Lease protects an artifact from eviction while in use. Expiry is a validity rule, not proof of safe deletion. IRREPLACEABLE and EXTERNAL_EFFECT artifacts cannot be evicted by generic cache policy.

## 5. Dependencies and composite recovery
A dependency edge records required state id/version and edge semantics (hard, soft, derived-from, invalidated-by). A composite checkpoint is restorable only if all hard dependencies satisfy compatibility and validity. Partial recovery requires a declared recovery plan and validates downstream recomputation. Cycles must be rejected or explicitly grouped into an atomic consistency domain.

## 6. Equivalence and sharing
Exact reuse requires matching semantic contract, producer/runtime compatibility, dependency closure, tenant/security authorization and validity. Hash equality proves byte identity only. Cross-tenant sharing is denied by default; deduplication must not reveal existence or timing side channels. Approximate reuse requires declared metric, epsilon, validator and task-level quality budget; approximate equivalence is not assumed transitive.

## 7. External effects
A local intent log cannot guarantee exactly-once remote effects. The contract distinguishes INTENT_RECORDED, DISPATCHED, OUTCOME_UNKNOWN, CONFIRMED, COMPENSATED. On crash after dispatch but before receipt, state becomes OUTCOME_UNKNOWN and requires querying the authoritative target by idempotency key or explicit reconciliation. Retry is forbidden unless target contract makes it idempotent or reconciliation proves no effect. Compensation is a new effect, not erasure of history.

## 8. Conformance requirements
An implementation MUST test: missing/unknown fields; schema version; identity and tenant isolation; producer compatibility; dependency mismatch; expiry; digest corruption; lease/eviction race; unknown recovery class; approximate quality bound; crash at every external-effect boundary; duplicate idempotency key; partial dependency failure; metadata/payload durability mismatch. It MUST expose audit events and reject unsafe transitions.

## 9. Non-goals
No universal state data format; no universal eviction algorithm; no automatic semantic equivalence inference; no generic exactly-once guarantee; no assumption that model weights, KV, process memory, database transactions and agent memory are interchangeable. No kernel ABI is specified in this RFC.

## 10. Falsifiable claim
A common conformance contract is useful only if independent adapters can implement it without leaking their internal data plane, and if it catches unsafe reuse/recovery cases while adding bounded overhead. EXP-007 will test correctness and overhead across synthetic adapters first. EXP-008 must test task-level net benefit against independent specialized managers. If coordination cost exceeds benefits, keep the contract for interoperability but reject global optimization as a default.
