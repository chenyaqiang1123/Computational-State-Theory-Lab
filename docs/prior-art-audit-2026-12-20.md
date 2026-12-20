# CST Prior-Art Audit — 2026-12-20
Status: research note, not a formal exhaustive systematic review.
Scope: public work found through 2026-12-20. Search terms included computational state, state-centric computing, tensor lifecycle, KV retention/eviction, recomputation, agent state, checkpoint/continuation and storage-compute trade-offs. Search engines and indexing are incomplete; absence from this note is not evidence of novelty.

## Executive verdict
The broad thesis "preserve valuable computation state to trade storage for recomputation" is **not novel**. Nor are cost-aware caching, tiered KV storage, state lifecycle APIs, tensor management as a service, checkpoint/restart, task-aware retention, or combining execution state with trace metadata individually novel.

The potentially defensible contribution is narrower and must be experimentally established:
1. A semantic contract for heterogeneous state objects that distinguishes identity, validity, dependencies, authorization, recoverability and externally committed effects.
2. A decision problem that jointly selects representation, placement/tier, retention/eviction, migration and recomputation under task-level correctness/quality, SLO, durability and capacity constraints.
3. A cross-object dependency/trajectory model that connects resumable execution state to state artifacts and external side-effect receipts, and demonstrates net benefit against independent per-object policies.
4. A practical cross-layer interface that exposes only generic signals required for safe state management, without moving application planning semantics into the OS.

These are research hypotheses, not established novelty claims. Each overlaps prior work; contribution requires precise delta and strong experiments.

## Direct and adjacent prior art

### Classical caching and compute/storage trade-offs
- Cao & Irani, GreedyDual-Size, USITS 1997: cost- and size-aware replacement. Cost/size ranking is not a new principle. https://www.usenix.org/conference/usits-97/cost-aware-www-proxy-caching-algorithms
- Cherkasova, GDSF, HPL-98-69(R.1), 1998: frequency, aging and size/cost-aware caching. Use original rule as baseline, not a loosely named variant. https://eclass.uoa.gr/modules/document/file.php/D245/2015/HPL-98-69R1_GDS.pdf
- Gunda et al., Nectar, OSDI 2010: automatic management of derived data and computations, reusing or recomputing outputs. This directly predates generic computation-state reuse. https://www.usenix.org/legacy/events/osdi10/tech/full_papers/Gunda.pdf
- Hong & Kung, Red-Blue Pebble Game, 1981: I/O complexity and memory-constrained computation. Storage/computation trade-off is foundational, not a CST invention.
- Checkmate (MLSys 2020) and Dynamic Tensor Rematerialization (2020/2021): graph-aware tensor materialization/recomputation under memory limits. https://arxiv.org/abs/1910.02653 ; https://arxiv.org/abs/2006.09616

### LLM tensor and KV state
- S-LoRA (2023/2024): multi-LoRA serving, unified paging for adapter weights and KV tensors. Adapter paging is prior art. https://arxiv.org/abs/2311.03285
- Mooncake, FAST 2025: KV-centric disaggregated storage/serving, tiering and SLO-aware scheduling. https://www.usenix.org/conference/fast25/presentation/qin
- KVCache Cache in the Wild, USENIX ATC 2025: production workload characterization; policy is workload-dependent. https://www.usenix.org/conference/atc25/presentation/wang-jiahao
- Continuum, ICLR 2026 Lifelong Agent Workshop: retain KV across tool pauses with TTL based on reload/recompute and queueing costs. https://openreview.net/pdf/5c6ed290be90eea7b75202124c5bffecac714a4c.pdf
- ArborKV, ICML 2026: tree/search-structure-aware KV allocation, eviction and lazy rehydration for reasoning branches. https://proceedings.mlr.press/v306/chen26cd.html
- TensorCast, arXiv 2608.06007 (Aug 2026): Tensor-as-a-Service; first-class tensor lifecycle, policy/runtime separation, distributed movement, integration with vLLM/SGLang. This is the closest direct overlap with the proposed generic tensor-state management layer. https://arxiv.org/abs/2608.06007
- WAKMan, arXiv 2610.36355 (Oct 2026 preprint): adapts KV eviction policy to live traffic mixes; reports no single static policy wins all mixes. This directly challenges any universal static CST score. https://arxiv.org/abs/2610.36355
- Rethinking KV Cache Eviction for Agentic LLM Serving / Penelope, arXiv 2611.00391 (Oct 30 2026 preprint): segment-level eviction, preserve prefix and suffix, recompute missing middle, GPU/CPU management. It overlaps state representation/partial reconstruction. https://arxiv.org/abs/2611.00391
- The Storage View of KV Cache, arXiv 2611.10178 (Nov 6 2026 preprint; author metadata/venue status needs verification): 11 traces; session/workload/completion signals for storage retention and reclamation. Directly overlaps cross-layer generic context signals. https://arxiv.org/abs/2611.10178
- FlashStates (late 2026 project/preprint lead): hybrid recurrent checkpoint + attention KV dependency-aware state management; inspect paper/version and code before treating claims as verified. https://flashstates.ai/
- ArborKV and Penelope show that structure-aware partial eviction/rehydration is prior art; CST cannot claim "state graph" or "partial rehydration" alone as new.

### Execution state, workflows and operating systems
- Arca, OSDI 2026: continuation-centric computing; capture, suspend, migrate and resume execution state as OS service. This is a direct overlap with any claim that OS should manage resumable execution state. https://www.usenix.org/conference/osdi26/presentation/srivatsan
- Durable execution/workflow systems (e.g. Durable Functions, workflow engines) already persist orchestration history and replay deterministic steps. Exactly-once external effects are not obtained by local logging alone; idempotency, transactional outbox/inbox, reconciliation and external service contracts matter.
- AgentSysBench, arXiv 2608.15127 (preprint): agent workloads and sandbox/state lifetime characterization. Verify version, trace provenance and methodology before citing quantitative claims. https://arxiv.org/abs/2608.15127

## Overlap matrix

| Proposed CST claim | Prior art | Novelty verdict |
|---|---|---|
| Time-space / storage-recompute trade-off | Pebble Game, Nectar, Checkmate, DTR | Not novel |
| Cache based on frequency, cost, size | GDS/GDSF and many cache policies | Not novel |
| Tiered KV cache and placement | Mooncake, vLLM, SGLang, TensorCast | Not novel |
| LoRA and KV co-paging | S-LoRA | Not novel |
| Tensor lifecycle abstraction / TaaS | TensorCast | Very high overlap |
| Agent tool-pause KV retention | Continuum | Not novel |
| Tree-aware state retention and rehydration | ArborKV, Penelope | Not novel |
| Execution continuation as OS service | Arca | Not novel |
| Generic workload/session/completion signals for KV store | Storage View of KV Cache | Very high overlap |
| Cross-object semantic contract spanning heterogeneous states, side effects and task recovery | Related pieces exist; no comprehensive equivalence established | Candidate gap; must search more and formalize |
| Joint task-level optimization across heterogeneous state classes and transformations, with semantic/quality/fault constraints and measured net benefit | Many components exist separately; broad overlap remains | Candidate systems contribution, not yet proven |
| Unified control-plane API while preserving specialized data planes | TensorCast and storage abstractions overlap | Need sharper delta: contract, safety, cross-object dependency, measured benefit |

## What must change in CST claims
Avoid:
- "First computational state theory", "unified state management is new", "OS manages state is new".
- Claiming one universal heat score or universal optimal algorithm.
- Treating model weights, KV, sandbox snapshots, logs, database transactions and agent memory as semantically interchangeable.
- Claiming local trajectory journal guarantees exactly-once external actions.
- Claiming synthetic simulations prove production gains.

Use:
- "We study a cross-layer state contract and task-level decision problem..."
- "We test whether explicit semantic dependencies and external-effect reconciliation improve recovery/cost over independently managed components..."
- "Our implementation is a reference prototype; production validity remains untested."

## Falsifiable research questions
RQ1: Does adding semantic validity/dependency/session-completion metadata to generic cache signals improve safe reuse and reclamation, over recency/frequency/cost baselines, on held-out agent traces?
RQ2: Does jointly selecting representation (full, partial, compressed, recipe), placement (HBM/DRAM/SSD/remote) and recomputation outperform sequential per-layer policies after including conversion, transfer, metadata, contention and management overhead?
RQ3: Does a task-level dependency graph across KV, sandbox artifacts, checkpoints and external receipts improve end-to-end completion cost and recovery correctness over independently managed state?
RQ4: Under which workloads is the coordination overhead larger than the gain? Identify a no-benefit boundary.
RQ5: Can a small, privacy-preserving cross-layer signal contract (workload/session/completion/version/dependencies/recovery class) achieve most of the benefit without application-specific prompt inspection?

## Required methodology
1. Freeze definitions and threat/semantic model before tuning.
2. Compare exact existing baselines: LRU, LFU, S3-FIFO/ARC where appropriate, GDS/GDSF original variants, workload-aware WAKMan-like policy, Continuum-like TTL, and oracle lower bound.
3. Use real traces with permission and provenance, plus synthetic stress tests. Split calibration/test by workload/session/time; do not leak future accesses.
4. Match byte capacity and include metadata, replication, write, compression, network, restore, recompute, queueing and CPU/GPU cost.
5. Report all workloads, phase transitions, confidence intervals, worst cases, task correctness and failure windows. No cherry-picked best case.
6. Keep exact and approximate state paths separate; specify error metric and composition bound.
7. Test crash windows and external side effects. Unknown outcomes remain unknown until reconciled.
8. Publish negative results and code/data provenance.

## Search log and confidence
Search date: 2026-12-20. This is a targeted web/primary-source audit, not a formal systematic review. ArXiv preprints, workshop papers, peer-reviewed proceedings and project pages have different evidence status. The latest KV papers (WAKMan, Penelope, Storage View) are preprints; TensorCast is an arXiv preprint; ArborKV is in ICML/PMLR proceedings; Continuum is a workshop paper; Arca is an OSDI paper. Verify current revisions, author names, artifact availability and dates before manuscript submission.

Conclusion: CST's umbrella phrase is broad and heavily prefigured. The project should narrow its novelty claim to a rigorously specified cross-object, task-semantic state contract and joint decision problem, and should be willing to conclude that independent specialized managers are better for some workloads.


## Additional 2026 work found in the second-pass audit

The second pass materially narrows the candidate novelty further:

- **MAGE, EMNLP 2026** — *Beyond Semantic Organization: Memory as Execution State Management for Long-Horizon Agents*. Stores agent interactions in a hierarchical state tree with Grow/Compress/Maintain/Revise operations; state is derived from the active root-to-current path and supports branching/rollback. This is peer-reviewed EMNLP work and a direct overlap with trajectory-aware execution memory. CST cannot claim hierarchical agent execution-state management, branch-aware memory, or trajectory compression as new. https://aclanthology.org/2026.emnlp-main.828/
- **PLANARIAN, arXiv:2609.3366 (28 Sep 2026 preprint)** — *Managing Agent State with Statepoints*. A unified statepoint spans local sandbox/process state and remote service changes, with snapshot/rollback/fork and compensating actions. This directly overlaps cross-local/remote agent environment recovery. CST's possible delta must be a lower-level generic state contract and policy optimization, not "unified agent state". https://arxiv.org/abs/2609.3366
- **CommitKV, arXiv:2608.07855 (8 Aug 2026 preprint)** — *Lifecycle-Aware KV Cache Compression via Commit Transitions for Multi-Turn Agents*. Uses tool-call commit boundaries and returned observations to distinguish dormant from completed KV pages, with joint deletion-effect checks. This is a strong prior-art challenge to any CST claim that task trajectory/commit boundaries can improve state retirement. https://arxiv.org/abs/2608.07855
- **Unified AI Gateway, arXiv:2609.06940 (7 Sep 2026 preprint)** — jointly chooses model, execution site and KV-cache action under quality, latency, cost and resource constraints; also coordinates placement, replication, retrieval and lifecycle. Authors are affiliated with Huawei. This directly overlaps the proposed joint model/placement/state action objective, at least for model routing and KV state. https://arxiv.org/abs/2609.06940
- **ICLR 2026, Randomization Boosts KV Caching, Learning Balances Query Load** — gives a unified mathematical model of KV eviction and query routing with competitive randomized eviction and learned routing. Joint cache/route optimization is already established for this scope. https://proceedings.iclr.cc/paper_files/paper/2026/hash/8a1d8759bfaeaad3946798e65543c07c-Abstract-Conference.html

### Updated overlap consequences
1. Cross-object state lifecycle alone is too broad: TensorCast (tensors), PLANARIAN (local+remote agent environment), MAGE (trajectory/state tree), and Unified AI Gateway (model/site/KV decisions) each cover significant pieces.
2. Commit/trajectory-aware state retirement is not novel in isolation: CommitKV and MAGE already exploit execution boundaries and trajectory structure.
3. Joint resource placement and state decisions are not novel in isolation: TensorCast, Unified AI Gateway and ICLR 2026 cache/routing work already do this within their respective scopes.
4. A candidate CST contribution must specify a **common semantic contract across unlike state classes** (e.g., exact tensor bytes, approximate KV, process continuation, sandbox filesystem, remote side effect) and prove that contract safely composes across transformations and recovery boundaries. Then demonstrate a measurable benefit of cross-class coordination that the specialized systems do not already provide.
5. An even narrower, more defensible contribution may be a **state interoperability and verification contract**: identity/version/dependency/validity/recovery class/quality bound/side-effect semantics plus a conformance suite. The optimization layer can remain policy-pluggable. This is a candidate; perform standards, database, workflow, checkpoint and storage API prior-art review before claiming novelty.

### Revised novelty statement (provisional)
CST does not claim to invent computation-state retention, tiering, recomputation, tensor lifecycle management, agent statepoints, trajectory trees, KV commit-aware eviction, or joint model/cache routing. It investigates whether a verifiable semantic interoperability contract and a task-level recovery/optimization layer can compose these specialized state managers safely across heterogeneous state classes, and whether that composition yields net benefit under real workloads. This statement is a research hypothesis, not a priority claim.
