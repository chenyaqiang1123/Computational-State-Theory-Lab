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
