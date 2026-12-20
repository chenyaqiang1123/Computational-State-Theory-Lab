# RFC-006 — Heterogeneous Computational State Interoperability Contract
Status: draft / proposed; not a standard and no novelty claim.

## 1. Problem and scope
CST does not propose one universal state representation or data plane. It studies a minimal control-plane envelope for describing and validating artifacts managed by specialized systems. The envelope MUST NOT erase type-specific semantics or duplicate a manager's authority.

## 2. Separate artifacts from effects
A critical modeling correction: an artifact/state snapshot and an external side effect are not the same kind of object. A KV payload, sandbox checkpoint or model tensor is an artifact. A payment, email, database mutation or deployment is an event/effect with an authoritative outcome. A checkpoint may reference effects, but cannot roll them back merely by restoring local bytes.

## 3. Artifact recovery classes
- RECOMPUTABLE: a declared recipe and version can regenerate the artifact under stated assumptions.
- RESTORABLE: an opaque payload can be restored under compatibility constraints.
- APPROXIMATE: restore/transform has a declared metric, bound and validator.
- IRREPLACEABLE: cannot safely be reconstructed or discarded; durability policy is mandatory.
Unknown class defaults to protected/unknown, never silently evictable.
These classes describe recovery capability, not importance, heat or durability tier. A state may be cold and irreplacable; a hot state may be recomputable.

## 4. Minimal artifact descriptor
Required: schema_version, state_id, state_type, producer, producer_version, tenant, recovery_class, created_at, dependencies, payload_ref, integrity, validity, security_domain.
Conditional: reconstruction recipe/version for RECOMPUTABLE; metric/epsilon/validator for APPROXIMATE; compatibility profile for RESTORABLE; durability policy for IRREPLACEABLE.
payload_ref is opaque. It may reference a specialized KV store, filesystem snapshot, object store, database or local memory. Registry metadata does not own payload bytes.

## 5. Effect ledger is a separate object
Effect record fields: operation_id, tenant, target, operation_type, idempotency_key (when supported), dispatch_generation, status, authoritative_receipt_ref, reconciliation_method, observed_at.
Statuses: INTENT_RECORDED, DISPATCHED, OUTCOME_UNKNOWN, CONFIRMED, REJECTED, COMPENSATION_PENDING, COMPENSATED.
A state descriptor may contain effect_refs pointing to ledger records. Restoring an artifact MUST NOT reset effect status or consumed authorization. A local intent log cannot guarantee exactly-once remote effects. If a crash occurs after dispatch but before receipt, mark OUTCOME_UNKNOWN and query the authoritative target by stable idempotency key or reconcile. Retry is forbidden unless target contract makes it idempotent or reconciliation proves no effect. Compensation is a new effect, not erasure of history.

## 6. Lifecycle, dependencies and recovery
Artifact lifecycle: DECLARED -> PREPARED -> AVAILABLE -> LEASED -> RELEASED; alternatives EXPIRED, INVALID, CORRUPT, TOMBSTONED. A lease protects active use from eviction. Expiry is validity, not deletion permission. Hard dependencies must satisfy version/validity/compatibility before composite recovery. Partial recovery requires an explicit plan and validation of downstream recomputation. Cycles require an atomic consistency domain or rejection.

## 7. Equivalence, sharing and security
Exact reuse requires semantic contract, producer/runtime compatibility, dependency closure, tenant/security authorization and validity. Hash equality proves byte identity only. Cross-tenant sharing is denied by default; deduplication must not leak existence/timing. Approximate reuse requires a declared metric, epsilon, validator and task quality budget; approximate equivalence is not assumed transitive.

## 8. Conformance requirements
Test missing/unknown fields; schema version; tenant isolation; producer compatibility; dependency mismatch; expiry; digest corruption; lease/eviction race; unknown recovery class; quality bound; crash at every effect boundary; duplicate idempotency key; partial dependency failure; metadata/payload durability mismatch; restoration with previously consumed authorization. Expose audit events and reject unsafe transitions.

## 9. Prior-art boundary
Checkpoint/restore semantics, effect-once contracts, agent sandbox semantic checkpointing and cross-model KV compatibility manifests are all active prior-art areas (see dated audit). CST does not claim these individually. The remaining hypothesis is whether a composable conformance profile can connect existing specialized artifact managers and effect ledgers across unlike state classes, with measurable reduction in unsafe recovery or duplicated integration effort. This may also be covered by standards/workflow work; further review is mandatory.

## 10. Falsifiable claim
Independent adapters should implement the envelope without exposing their data plane. The conformance suite should detect unsafe restore/reuse cases with bounded overhead. EXP-007 tests contract correctness; EXP-008 tests cross-adapter composition against independently managed systems. If no net benefit, retain only a narrow descriptor/conformance toolkit and reject global optimization.
