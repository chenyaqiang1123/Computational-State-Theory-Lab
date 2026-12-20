# CST prior-art audit addendum — 2026-12-20
Second-pass sources discovered after the initial audit.

| Work | Evidence / status | What it already covers | Consequence |
|---|---|---|---|
| KVTether, arXiv:2609.39819 | preprint, 30 Sep 2026 | Agent harness lifecycle signals mapped to KV lifecycle; dead/live-idle distinctions | Lifecycle semantics for KV are prior art; CST must address heterogeneous contracts, not KV lifecycle alone |
| AgentKV, EMNLP 2026 | peer-reviewed proceedings | phase-aware KV eviction across think/act/tool phases; persistent multi-turn serving | Phase-aware retention and persistent compressed KV are not novel |
| ActKV, arXiv:2609.31395 | preprint | action-oriented KV importance, adaptive budgets, page-aware compression | Action-critical state scoring and page-aware compression overlap |
| CacheScout, arXiv:2608.14624 v2 | preprint, revised 30 Nov 2026 | online learning of agent transitions to guide KV eviction/prefetch without declared workflow graph | Learned workflow-aware KV management is prior art |
| CoRE / APP, arXiv:2612.16206 | preprint, 10 Dec 2026 | global KV logical object across instances, duplicate-copy reclamation, adaptive prefix return-time models | Cross-instance shared KV identity and coordinated residency are prior art |
| Structured State Management for Agentic Data Pipelines, VLDB 2026 | publisher page | bounded context, schema contracts, stage-scoped state, selective recovery | Schema validation and selective stage recovery are prior art outside LLM KV |

Sources:
- https://arxiv.org/abs/2609.39819
- https://aclanthology.org/2026.emnlp-main.2514/
- https://arxiv.org/abs/2609.31395
- https://arxiv.org/abs/2608.14624
- https://arxiv.org/abs/2612.16206
- https://research.ibm.com/publications/structured-state-management-for-agentic-data-pipelines-bounded-context-schema-contracts-and-selective-recovery

## Updated verdict
The claim "translate agent semantic lifecycle into storage lifecycle" is already directly covered by KVTether and AgentKV for KV state. "Use online workflow learning for eviction and prefetch" is covered by CacheScout. "Globally coordinate KV residency and deduplicate across instances" is covered by CoRE/APP. "Schema contracts plus selective recovery" exists in VLDB 2026 agentic data pipeline work.

CST should therefore focus its next experiment on cross-type conformance, not another KV cache policy. Test whether one contract can express (a) exact immutable artifact, (b) version-bound tensor/KV payload, (c) approximate transformed state, (d) process/sandbox restore point, (e) non-reconstructible committed record, and (f) remote side effect requiring reconciliation. Compare safe acceptance/rejection decisions across adapters. Optimization is secondary until interoperability and correctness are demonstrated.

This is a targeted addendum, not an exhaustive systematic review. Venue and metadata should be rechecked against publisher records before manuscript citation.


## Third-pass source: December 2026 transfer interoperability draft
- **IETF Internet-Draft, draft-das-inference-state-transfer-manifest-00 (published 1 Dec 2026)**, *Compatibility Manifest and Admission Gate for Cross-Model KV Cache and Latent State Transfer*. It specifies producer/consumer compatibility fields (model, tokenizer, layer geometry, positional encoding, numeric format, prefix) and a destination/task-generation/lease/resource admission gate before injecting transferred inference state. This is a direct prior-art overlap for model-bound compatibility manifests and safe KV/latent-state transfer. It is an individual Internet-Draft, not an adopted IETF standard; expiry shown as 4 June 2027. CST must not claim the manifest/admission-gate idea for inference-state transfer as new. Candidate difference, if supported, is applying a type-specific conformance envelope beyond inference tensors to heterogeneous recoverability and side-effect semantics, while comparing against this draft for KV transfer.
  Source: https://www.ietf.org/ietf-ftp/internet-drafts/draft-das-inference-state-transfer-manifest-00.html
- **CoKV, arXiv:2612.23532 (15 Dec 2026 preprint)**, *Accelerating Multi-Agent Serving with KV Page Ownership*. It coordinates distributed KV page ownership across data-parallel ranks, including global page directory, layer-wise transfer and load-aware dispatch. This further reduces novelty of cross-rank KV ownership/placement and cache coordination. It is a preprint; validate full paper and artifact before quantitative comparisons.
  Source: https://arxiv.org/abs/2612.23532

### Third-pass consequence
The cross-type semantic contract must be compared not only with agent state/workflow systems but also with emerging inference-state transfer manifests. The narrow candidate is a conformance suite and lifecycle/recovery contract that composes unlike managers (tensor/KV, sandbox/process restore, durable record, external side effect) without pretending they share payload semantics. Even this may overlap general checkpoint, workflow, database and storage standards; complete that standards prior-art search before any novelty claim.

## Fourth-pass audit: checkpoint semantics and external-effect correctness

- **Resume Means Resume: A Machine-Checked Conformance Contract for Checkpoint, Interrupt, and Resume Semantics in Workflow Persistence Layers**, arXiv:2608.03836 (4 Aug 2026, preprint). Defines six machine-checkable persistence/resume properties, uses TLA+ model checking and a 39-cell fault matrix, and tests multiple agent workflow frameworks. This is a very direct overlap with CST's conformance-contract and trajectory-recovery direction. CST cannot claim the first machine-checkable resume contract or the general need for conformance tests. A possible difference must concern cross-artifact-type interoperability and composition with independent state managers, if demonstrated. https://arxiv.org/abs/2608.03836
- **ACRFence: Preventing Semantic Rollback Attacks in Agent Checkpoint-Restore**, arXiv:2603.20625 (21 Mar 2026, preprint). Shows that restoring local agent state can cause re-synthesized tool requests and duplicate irreversible external actions; records effects and enforces replay-or-fork semantics. This overlaps CST's effect ledger and warning that restoring local bytes does not undo external effects. https://arxiv.org/abs/2603.20625
- **Where Does Exactly-Once Live? Model, Harness, and Tool-Contract Effects on Duplicate Side Effects in LLM Agents**, arXiv:2609.29095 (24 Sep 2026, preprint). Introduces LIMBO, 25,930 fault-injected episodes and shows that model-side verification cannot guarantee exactly-once under late commits without a bound on in-flight time; stable idempotency keys in tool contracts are critical. This reinforces that external effects should be modeled as a separate ledger/authority, not as a recoverable artifact class. https://arxiv.org/abs/2609.29095
- **Crab: A Semantics-Aware Checkpoint/Restore Runtime for Agent Sandboxes**, arXiv:2604.28138 (30 Apr 2026, preprint). Uses eBPF to inspect OS-visible effects, aligns checkpoint granularity to agent turns, and coordinates sandbox checkpoint traffic. This directly overlaps semantic-aware sandbox checkpoint selection and the agent–OS semantic gap. https://arxiv.org/abs/2604.28138
- **Execution-Finality Integration Across Agent, Network, Cloud, and Hardware Boundaries**, IETF Internet-Draft 'draft-das-execution-finality-integrations-00' (work in progress, Nov 2026). Defines protected snapshots/recovery checkpoints, monotonic/consumption state and cross-boundary effectuation constraints. This is an individual Internet-Draft, not an adopted IETF standard; it is prior art for broad checkpoint/finality vocabulary and must be compared carefully. https://ftp.sjtu.edu.cn/pub/internet-drafts/draft-das-execution-finality-integrations-00.html
- **Atomic Publication of Recovered Computational State and Protected Dependency Graphs for AI Systems in Critical Infrastructure**, IETF Datatracker draft 'draft-das-atomic-state-graph-publication-00' (work in progress, Dec 2026). Its abstracted contribution is a behavioral consistency contract for publishing recovered state and protected dependency graphs together. This is particularly close to composite state/dependency publication; do not claim atomic publication of state plus dependency graph as novel without a detailed comparison. https://datatracker.ietf.org/doc/draft-das-atomic-state-graph-publication/

### Modeling correction required by this prior art
The first RFC-006 draft mixed EXTERNAL_EFFECT into the same enum as recoverable artifacts. That is a category error: an artifact (KV bytes, tensor, sandbox checkpoint) and an effect (payment, email, remote mutation) have different identity, durability and recovery semantics. RFC-006 v0.4 therefore separates artifact recovery classes from an effect ledger referenced by operation IDs. Restoring an artifact must never rewind the authoritative effect ledger or resurrect consumed authorization.

### Updated research position
A generic checkpoint/resume contract, semantic-aware sandbox checkpointing, effect-once properties and cross-boundary state manifests all have direct prior art. The remaining candidate is narrower: **a typed interoperability/conformance profile that composes independently governed artifact managers with a separately authoritative effect ledger**, including dependency closure, validity/version fencing, security domain and recovery-class-specific obligations. Even this claim is provisional and must be compared with workflow persistence standards, CRIU/container checkpoint contracts, distributed snapshot protocols, database transaction logs and IETF drafts. The key experiment is not a new KV policy: it is whether cross-adapter composition catches unsafe recoveries that each manager's own tests miss, with bounded integration and runtime overhead.
