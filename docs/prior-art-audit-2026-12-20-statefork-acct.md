# Prior-art audit v0.9 — StateFork, ACCT, Pallas, LatentPort
Date: 2026-12-20. Targeted review of primary papers/pages; not exhaustive.

## 1. StateFork + Waypoint (arXiv:2609.38648; submitted 29 Sep 2026)
Source: https://www.alphaxiv.org/abs/2609.38648
StateFork provides a logical control plane for terminal-agent sessions: sessions, commands, snapshots, restores and cleanup across multiple execution substrates. Waypoint composes OverlayFS filesystem layers, CRIU process images and a persistent terminal-compatible shell. It explicitly requires observation-equivalent restoration: future commands must produce the same observations; bitwise host reproduction is not the requirement. It compares physical snapshots with virtual replay nodes and reports lower completion time/storage in its evaluated Terminal-Bench setting.
Overlap with CST:
- logical control plane separated from physical state materialization;
- multi-substrate checkpoint/restore;
- observation equivalence as restore correctness;
- physical vs virtual/replay representation choice;
- branch and cleanup lifecycle.
Consequence: CST cannot claim these abstractions generically. StateFork is arguably closer than earlier systems to our v0.7 federation coordinator in terminal-agent domain. Its scope is terminal sessions and local substrate composition; it does not demonstrate a general federation across independent inference KV managers, stream-processing state, database snapshots and authoritative external effect services. This scope difference is not automatically a novelty claim.

## 2. ACCT — Asymmetric Cross-LLM Context Transfer (arXiv:2610.42116; 30 Oct 2026)
Source: https://arxiv.org/abs/2610.42116
Transfers source-model KV into sparse target-model KV using query-aware token selection, per-layer/head budget allocation and conversion. Reports 75% KV reduction and 6.5–21.2x conversion speedup over target prefill around 19K context in its evaluated setup.
Overlap: cross-model state transformation, quality/performance tradeoff, transfer manifest requirements.
Consequence: cross-model KV transform and reuse are prior art. CST's state transformation theory must not claim them.

## 3. Pallas — proactive KV migration for AI-RAN (arXiv:2608.16477; 17 Aug 2026)
Source: https://arxiv.org/abs/2608.16477
Prepares state at a predicted target base station before handover; target rebuilds stable prefix while source streams evolving suffix; scheduler chooses prefetch window. Reports reduced service interruption and inter-token latency in a vLLM-based setup.
Overlap: proactive state migration, prefix/suffix decomposition, partial recomputation and migration timing.
Consequence: migration plus partial recomputation and prediction are not new in themselves.

## 4. LatentPort — cross-model recurrent state handoff (arXiv:2609.25053; 7 Sep 2026)
Source: https://arxiv.org/abs/2609.25053
Studies Qwen3.5 4B→9B hybrid-model transfer, combining translated attention KV with Gated DeltaNet recurrent matrices and convolution history. Its own abstract limits evidence to one direction, one geometry-matched pair, teacher-forced 4K continuation; free-generation equivalence and a general interface remain unproven.
Overlap: state extends beyond KV to recurrent memory; shape match alone is insufficient; behavior must be validated.
Consequence: CST's artifact model must support structured bundles and per-component compatibility/quality, not one opaque state blob.

## 5. IETF draft: Compatibility Manifest and Admission Gate (draft-das-inference-state-transfer-manifest-00)
Source: https://datatracker.ietf.org/doc/html/draft-das-inference-state-transfer-manifest-00
Individual Internet-Draft, not an IETF standard. It specifies producer/consumer model, tokenizer, layer geometry, positional encoding, numeric format and prefix compatibility, plus destination/task-generation/lease/resource admission before state injection. It explicitly says digest alone does not establish semantic compatibility or authorization.
Overlap: typed compatibility manifests, admission gating, capability tiers, quality/transfer economics.
Consequence: our descriptor must be manager-specific and must not imply generic inference-state compatibility. Cite the draft only as work in progress.

## 6. Revised verdict
The following are already present in prior art and must not be claimed as CST novelty:
- generic logical control plane over physical checkpoint substrates (StateFork);
- observation-equivalent terminal session restore and physical/virtual branching (StateFork/Waypoint);
- cross-model KV conversion and budget allocation (ACCT);
- proactive KV migration with prefix recomputation/suffix transfer (Pallas);
- recurrent plus attention state handoff (LatentPort);
- model-bound compatibility manifests and pre-allocation admission (IETF draft).

The only remaining research question worth testing is not "a universal state manager". It is whether a **conformance/evidence protocol** can make existing, independently authoritative managers compose safely across *different semantic domains* (terminal session, KV/recurrent tensor, database/stream checkpoint, and remote effect authority), and whether this catches composition failures that direct orchestration and each manager's local checks miss.

This is a candidate experimental question, not a novelty claim. It may already be addressed by general distributed transaction, workflow orchestration or systems integration literature. If direct orchestration performs equally well with less complexity, CST should not add a coordinator.
