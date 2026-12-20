# RFC-003 — Dynamic state retention value
Status: draft / 草案

For horizon H, forecast expected valid accesses n_i(t,H). Net value of retaining representation r in tier l instead of rebuilding is V_i = n_i*(C_rebuild-C_restore)-C_write-C_hold-C_migrate. Costs must share units and avoid double counting. Constraints: byte capacity, validity, correctness, isolation, durability and SLO. Negative value permits bypass only for reconstructible state. Dependencies, shared storage and contention invalidate independent additive assumptions.

For a static independent set with capacity B, maximize sum V_i*x_i subject to sum bytes_i*x_i <= B, x_i in {0,1}. Density V_i/bytes_i is optimal for fractional relaxation, not general indivisible states. Example B=4: objects (size,value)=(3,5),(2,3),(2,3): density greedy yields 5 versus optimum 6. Online demand unknown: use recency/frequency estimates, aging, admission and uncertainty; no claim of global optimality.

EXP-002 pilot compares LRU, LFU, aged LFU, GreedyDual-Size and a recency-decayed frequency times avoided cost per byte score. Use fixed byte budgets, variable sizes, stationary and abrupt-shift traces; report paired seed results and separate phases. Include unfavorable workloads. This is a heuristic test, not a claim of algorithmic novelty. Full experiment adds held-out real traces, expiry, writes, bandwidth and oracle bounds.

## Scope of the expected-count model

[EXP-014A](../experiments/exp014a/README.md) distinguishes a fixed retention
decision from a repeated chance to repair on a degraded read. When every
eligible read independently triggers a successful repair with probability p
until the first success, the probability of ever paying for the write depends
on E[(1-p)^N]. Two future count distributions with the same E[N] can therefore
give opposite expected net benefits. Condition on the remaining count
distribution, compatibility, deadline and the value of dependent prefixes.
Only the conditional toy model is derived here. The public 3FS reuse gaps do
not identify that distribution or a production-optimal repair probability.

## Separating availability from repair value

[EXP-014B](../experiments/exp014b/README.md) holds prefix availability fixed.
For a decodable block, repairing after this batch saves only the surcharge D
on subsequent eligible reads before eviction or the horizon. Against leaving
the block degraded, the expected one-time benefit is
`D × E[remaining reads | history] − W` for a successful repair costing W.
Waiting preserves an option to repair later and a shared write budget has
an opportunity cost. A positive score alone therefore cannot certify an
optimal online action. The tested estimator failed its two-workload criterion.
Its observed break-even ratio compares two fixed decision sequences and
should not be used as a universal per-block threshold.
