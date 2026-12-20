# RFC-008 — Manager Capability and Evidence Protocol
Status: draft research proposal; not a standard.

## 1. Design principle
CST does not own state payloads and does not replace a manager's semantic authority. Each manager remains authoritative for its artifact class. CST may only coordinate based on explicit capability declarations and verifiable evidence returned by that manager.

## 2. Capability declaration
An adapter declares:
- manager_id and API/schema version;
- supported artifact types and recovery classes;
- operations: inspect, validate, acquire, restore, transform, release;
- compatibility dimensions and supported comparison rules;
- lease/fencing semantics and expiry;
- integrity algorithm and whether verified on acquire or restore;
- durability/atomicity scope;
- quality validator and metric for approximate transforms;
- failure modes and idempotency properties;
- cost-estimate method and confidence/uncertainty.

Unknown capability means unsupported. The coordinator MUST NOT infer capability from product name, backend type, a successful byte read or a matching digest.

## 3. Evidence returned by managers
For each artifact reference, validate() returns an evidence record:
- manager identity and API version;
- artifact identity/version/generation;
- tenant/security domain;
- compatibility decision and dimensions checked;
- dependency versions checked;
- integrity result and timestamp;
- lease/fencing token scope;
- recovery operation id and outcome;
- quality evidence if approximate.
Evidence must be bound to the exact plan id and artifact generation to reduce time-of-check/time-of-use races.

## 4. Plan evaluation
A plan is eligible only if every required manager capability is present, every hard dependency is valid, all effect references are reconciled, and every approximate transformation fits the task quality budget. The plan result distinguishes READY, BLOCKED, PARTIAL, FAILED and INDETERMINATE. A single boolean success is insufficient.

## 5. Security and correctness
The federation layer cannot promote a manager's untrusted assertion into a global guarantee. It records provenance and scopes each claim to the manager and time at which it was checked. Leases/fencing must protect against mutation between preflight and restore. Cross-tenant access is denied unless explicit policy authorizes it. Cost and quality estimates are evidence with uncertainty, not facts.

## 6. Falsifiable test
Compare:
A. direct application orchestration of the same managers;
B. CST capability/evidence protocol with no global optimization;
C. CST plus composite planning.
Measure integration code, number of duplicated compatibility checks, invalid combinations caught, false blocks, TOCTOU failures, recovery success, P50/P95/P99 time and metadata/control-plane overhead. Include cases where CST loses. A coordinator is justified only if B or C produces measurable safety or maintainability gains exceeding its complexity.

## 7. Implemented subset

The Python preflight checks each artifact independently, including multiple
requirements for the same manager. Version 1 requires a restore integrity
check. Evidence binds the state version, generation, dependency tuples
(manager, state, version, generation), tenant, plan and API version. The caller
supplies a timezone-aware clock and maximum observation age. The digest must
be checked against the leased payload by the backend. A dependency tuple
binds what was requested. Only the owner of the dependency can validate
its contents. These checks do not authenticate an adapter or implement
distributed leases, approximate transforms or the full outcome vocabulary.
