# RFC-001: State identity, equivalence and retention
Status: draft

A state is an information representation usable to resume, reuse or reconstruct a computation under an explicit semantic contract. Descriptor: identity, producer/version, dependencies, representation, location, validity, quality, security domain, reconstruction contract. A state may be immutable, mutable, or externally committed; not every state is a cache.

Exact equivalence: for all admissible continuations, observable results agree under the contract. Approximate equivalence: discrepancy is bounded by a task-specific metric and tolerance. External side effects require durable logs/idempotency; never assume replay is safe. Identity includes model/version, adapter, inputs and tenant where applicable.

Decision variables: representation, placement, retention, replication, recomputation. Objective: minimize normalized total cost under capacity, latency, quality, durability and isolation constraints. A simple single-state model uses expected reuse n, per-use rebuild cost R, restore cost L, save cost W, holding cost H: retain iff n(R-L)>W+H. This follows by subtraction; it is not novel and assumes additive known costs, no contention, no capacity coupling. With coupled capacity the decision becomes a constrained optimization problem.

H1: cost-aware retention beats recency on heterogeneous rebuild costs under fixed capacity; reject if held-out workloads show no robust improvement. H2: joint representation/placement beats placement-only under matched quality constraints; reject if gains vanish after conversion costs. H3: cross-object coordination improves end-to-end task SLO over independent policies; reject if coordination overhead offsets gains.

Related work starting points (bibliography audit pending): Hong & Kung, I/O Complexity: The Red-Blue Pebble Game (1981); Gunda et al., Nectar (OSDI 2010); Jain et al., Checkmate (MLSys 2020); S-LoRA (arXiv:2311.03285); Mooncake (arXiv:2407.00079). Establish novelty against these before publication. Recent leads from prior discussion require independent verification.
