# December 20, 2026 prior-art update — authority continuity and agent infrastructure protocols

Targeted web review of recent primary/public sources. Internet-Drafts are individual work in progress, not adopted IETF standards. Their publication alone does not establish peer review, implementation, validity or novelty.

## Newly surfaced work
1. **Protected Computational-State Recovery Following AI Memory and Context Poisoning**, `draft-das-computational-state-recovery-00` (13 Dec 2026). Separates memory, inference state and execution checkpoints; stresses that integrity/authentication does not establish semantic trust and that quarantined source versions must invalidate dependent views. Direct overlap with our validity/dependency closure and stale-state rejection. [IETF draft](https://datatracker.ietf.org/doc/draft-das-computational-state-recovery/)
2. **Task Migration, Partition Recovery and Session Closure for Cross-Domain Agent Work**, `draft-das-agent-task-migration-recovery-00` (Dec 2026). Covers pending-work escrow, unknown-outcome reconciliation, fencing and authority retirement across agent migration and partitions. Direct overlap with effect ledger and cross-domain recovery. [Datatracker](https://datatracker.ietf.org/doc/draft-das-agent-task-migration-recovery/)
3. **Cross-Layer Effect Continuity and Independent Runtime Observation**, `draft-das-agent-cross-layer-continuity-00` (Dec 2026). Covers observation freshness, generation binding, migration and stale evidence rejection. Direct overlap with our validation evidence / generation fencing. [Datatracker](https://datatracker.ietf.org/doc/draft-das-agent-cross-layer-continuity/)
4. **Restoring Data Is Not Restoring Authority**, `draft-das-checkpoint-restore-authority-00` (Dec 2026). Explicitly separates restore-eligible application memory from a continuity/authority store that must not be replaced by restoring the image. This is a close conceptual overlap with our artifact/effect separation and independent effect authority. [Datatracker](https://datatracker.ietf.org/doc/draft-das-checkpoint-restore-authority/)
5. **Agent Infrastructure Control Protocol (AICP)**, `draft-paxton-aicp-00` (2026). Defines transport-independent lifecycle objects for capabilities, intents, plans, authorization, asynchronous operations, verified outcomes and reconciliation. Very high overlap with generic manager capability discovery and evidence protocol. [Datatracker](https://datatracker.ietf.org/doc/draft-paxton-aicp/)
6. **Testing Agent Updates Against Saved Checkpoints**, arXiv:2612.25364 (15 Dec 2026). Shows resumed research workflows can misassociate child results after dispatch reordering even when identifiers remain valid; recommends checking semantic topic association. [arXiv](https://arxiv.org/abs/2612.25364)

## Novelty impact
- Capability discovery, lifecycle, intent/plan, authorization and reconciliation as generic protocol concepts are not novel (AICP).
- Generation-bound observations, fencing and stale evidence rejection are not novel individually (Cross-Layer Effect Continuity and other distributed systems work).
- Separating restored application data from current authority state is not novel (Checkpoint Restore Authority draft and established security principles).
- Cross-domain task migration, pending work and unknown outcome reconciliation are not novel individually (Agent Task Migration draft).
- Validity/dependency closure after source quarantine has direct prior-art coverage (Protected Computational-State Recovery).

## What this means for CST
RFC-008's generic capability/evidence protocol is too broad to claim as a contribution by itself. CST must compare against AICP directly and either:
(a) become an implementation/profile mapping existing protocols to artifact managers; or
(b) identify a concrete interoperability failure that remains when AICP-like control protocol, workflow engine and manager-native APIs are composed.

The next defensible experiment is a differential conformance test: use the same adapters and recovery scenarios under direct orchestration, an AICP-style generic lifecycle/evidence envelope, and CST's typed artifact/effect split plus version-fenced dependency closure. Measure which invalid compositions each catches, false blocks, integration complexity and overhead. If CST does not outperform the simpler protocol composition, retire the extra abstraction.

Do not call these Internet-Drafts "IETF standards". Check author history, revisions, implementation and adoption independently before manuscript use.


## Comparative experiment
EXP-009 compares competent direct orchestration, an AICP-style generic lifecycle envelope, and CST's typed artifact/effect split with version-fenced dependency closure. The comparison must use the same managers and fault matrix. CST only earns a coordinator if it catches additional unsafe compositions or reduces duplicated integration without unacceptable overhead.
