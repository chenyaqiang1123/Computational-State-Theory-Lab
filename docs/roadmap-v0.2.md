# v0.2 research agenda / 下一轮研究纲要
Status: proposed. All development after v0.1 baseline via feature branches and review.

P0 — Reproducibility audit: run EXP-001 from clean checkout; verify committed results rather than assuming prior numerical claims; correct discrepancies and preserve provenance. Audit citations against primary papers.

RFC-002 — State semantics: define identity, admissible continuations, exact observational equivalence and approximate discrepancy (not necessarily transitive); version, dependency, tenant and external-side-effect constraints. Provide counterexamples for KV, snapshot, LoRA and workflow state.

RFC-003 — Dynamic state value: estimate time-varying reuse, rebuild/restore cost, byte occupancy, expiry, writes, migration and uncertainty. Derive a break-even policy; generalize to capacity-constrained selection and compare offline oracle bounds. Avoid double counting energy and monetary cost.

EXP-002 — Compare LRU, LFU, aging LFU, GreedyDual-Size/Frequency and dynamic value policy at matched byte capacity; fixed seeded workloads, phase changes, variable sizes, invalidation, held-out traces, confidence intervals, phase-level results, sensitivity and negative results. No claim of novelty until compared with prior art.

EXP-003 — Real CPU experiment: checkpoint/recompute and lossless compression across RAM/disk; measure wall time, bytes, reconstruction correctness, cold/warm effects. Energy only if measured by a supported meter. Separate approximate transformations from lossless ones.

ENG-001 — Python reference state registry: typed descriptors, versioned keys, register/acquire/release, expiry, dependency validation, pluggable storage and policy. Never evict unrecoverable committed state. Test invalidation, corruption, tenant isolation and failed restoration. No kernel changes yet.

Release gate: reproducible results in CI; documented baselines and limitations; reviewable PRs; no production or originality claims unsupported by evidence.
