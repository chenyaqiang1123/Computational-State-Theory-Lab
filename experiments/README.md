# EXP-001: Retention with heterogeneous reconstruction cost

Synthetic request traces; 100 equally sized objects; cache capacity 10 objects; 5,000 requests per trace; 20 seeds per workload. Hit cost 1; miss cost 10 or 100 abstract units. LRU admits every miss; the static cost policy preferentially retains expensive objects, using recency for equal costs. Both start empty. No bandwidth, write costs, concurrency, variable object sizes, quality, or energy measurements.

Hypothesis: cost-aware retention can outperform LRU when reconstruction costs vary, but static cost ranking may fail under workload shifts. These traces are illustrative, not representative production data. The phase-shift aggregate can hide a loss in the second half because the cost policy holds expensive objects no longer requested. Future experiments must evaluate phases separately, add frequency-aware baselines, varying sizes and real traces.
