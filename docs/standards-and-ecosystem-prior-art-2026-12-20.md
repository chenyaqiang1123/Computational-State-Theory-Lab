# Standards and ecosystem prior-art review — 2026-12-20
Scope: official documentation and public specifications. This is a targeted review, not exhaustive standards research.

## 1. Temporal durable execution
Official docs describe event-history replay: workflow code replays from the beginning or cached state, recorded events reconstruct local workflow state, and completed Activity results are reused rather than re-executed. Non-deterministic values are recorded; external I/O belongs in Activities. Side Effect APIs record non-deterministic results but docs warn that a failing Side Effect may execute more than once; use Activities for failure-prone work.
Sources:
- https://docs.temporal.io/durable-execution
- https://docs.temporal.io/workflow-execution/event
- https://docs.temporal.io/workflows

Implication: durable workflow history, replay, recorded activity results and non-determinism boundaries are established engineering practice. CST must not claim these as new. Temporal's abstraction is workflow-centric and does not standardize opaque KV/tensor/sandbox payload interoperability.

## 2. Apache Flink state/checkpoint/savepoint
Official Flink docs distinguish checkpoint and savepoint semantics. Checkpoints are frequent, lightweight, backend-native recovery artifacts, often tied to the same job code; savepoints are user-managed and emphasize portability/operational flexibility. Canonical savepoints can support state-backend changes and some schema/job evolution, while native formats trade portability for speed. State backends abstract internal representation from application code.
Sources:
- https://nightlies.apache.org/flink/flink-docs-stable/docs/ops/state/checkpoints_vs_savepoints/
- https://nightlies.apache.org/flink/flink-docs-stable/docs/ops/state/savepoints/
- https://nightlies.apache.org/flink/flink-docs-stable/docs/concepts/stateful-stream-processing/

Implication: artifact identity, backend-specific representation, portable canonical format, state evolution and restore compatibility are already well-developed in stream processing. CST must compare with Flink's state handles, operator UIDs, savepoint format and schema evolution, not just define generic descriptors.

## 3. CRIU process checkpoint/restore
CRIU captures Linux process trees and kernel-visible resources via procfs/ptrace and reconstructs shared resources/process trees during restore. Compatibility depends on kernel features and the resources used by the process; the project explicitly provides feature checks.
Sources:
- https://criu.org/Checkpoint/Restore
- https://criu.org/Check_the_kernel

Implication: process snapshot/restore and resource reconstruction are established. CRIU is primarily a process/kernel-state mechanism; it does not itself know Agent task intent, model KV compatibility, or external service effects.

## 4. Workflow resume conformance and semantic rollback
- Resume Means Resume (arXiv:2608.03836) proposes machine-checked resume properties and cross-framework fault tests: https://arxiv.org/abs/2608.03836
- ACRFence (arXiv:2603.20625) studies semantic rollback attacks where restored agents re-synthesize different tool requests, causing duplicate external effects: https://arxiv.org/abs/2603.20625
- LIMBO (arXiv:2609.29095) measures exactly-once failures under late commits and redelivery, and shows the tool contract/idempotency key is decisive: https://arxiv.org/abs/2609.29095

Implication: a general checkpoint/restore contract, side-effect replay discipline, and exactly-once caveats are prior art. CST's effect ledger must be explicitly subordinate to the external system's authoritative receipt/idempotency contract.

## 5. Updated candidate boundary
The project must not position itself as a replacement for:
- Temporal event history and durable workflow replay;
- Flink checkpoint/savepoint formats and state evolution;
- CRIU/container checkpoint/restore;
- specialized LLM KV/adapter/tensor stores;
- external service transaction/idempotency contracts.

A possible systems contribution remains a **federation/conformance layer** that references these existing managers rather than absorbing them. It must define:
1. adapter capability negotiation (capture/restore/transform/validate/lease/release);
2. compatibility and dependency proofs returned by the owning manager;
3. separate artifact handles and effect-ledger references;
4. composite recovery plan with ordered preconditions and authoritative external receipt checks;
5. conformance tests that detect when individually valid components do not compose into a valid whole.

This may overlap distributed workflow, data orchestration, checkpoint formats, and service contracts. A further standards and API search is required before claiming novelty. The experiment must compare the federation layer against simply orchestrating Temporal + Flink/CRIU + existing model state managers, including its integration and runtime overhead.
