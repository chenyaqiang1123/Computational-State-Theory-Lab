# RFC-002 — State identity and observational equivalence
Status: draft / 草案

A state descriptor separates logical identity from physical representation. The contract C specifies producer version, dependencies, tenant, validity interval, admissible continuation set U and observation function O. Exact equivalence s ~C t iff both satisfy C and for every u in U, O(run(s,u)) = O(run(t,u)). For deterministic observations this is an equivalence relation on the valid domain. For stochastic executions, compare distributions under explicitly specified randomness assumptions; equal sampled outputs do not establish equivalence.

Approximate substitutability: sup over u of d(O(run(s,u)), O(run(t,u))) <= epsilon, for a specified metric d. This is not generally transitive: scalar outputs 0, 0.75 epsilon, 1.5 epsilon give a counterexample. Sequential transformation errors require a composed bound (triangle inequality only when the same metric/domain applies); empirical tests are not universal proofs.

Physical identity (blob hash) is neither necessary nor sufficient for semantic reuse. Version, tenant and dependency checks precede reuse; equal bytes from incompatible contracts do not authorize sharing. Expiry limits validity rather than changing byte equality.

Examples: KV cache requires compatible model/adapter/token prefix/position and numerical contract; snapshot requires compatible VM/device/external resources; merged and unmerged LoRA may be mathematically equal but differ under rounding/quantization; workflow replay may duplicate externally committed effects. Keep durable side-effect records; refuse automatic eviction of non-reconstructible state. No generic cross-model hidden state equivalence is assumed.

Falsification: demonstrate a continuation for which a claimed exact equivalence fails; test approximate claims on held-out tasks and report tail errors. Finite testing cannot establish universal equivalence without additional proof.
