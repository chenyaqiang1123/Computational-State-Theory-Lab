# EXP-008 — Cross-backend federation integration
This phase uses two distinct local data planes: file-backed artifacts with a JSON manifest, and SQLite BLOB artifacts with a separate lease table. The federation coordinator validates both managers, orders a dependency across the two stores, acquires leases, restores via each manager, and releases leases.

Fault cases: wrong tenant/version, corrupted file payload, unresolved external effect, dependency cycle, manager absence and restore failure. All are designed to fail closed before unsafe completion.

Limitations: local single-process reference only; no distributed leases, network partition, concurrent manager mutation, atomic commit, or remote effect service. A successful test demonstrates API composition, not cross-product interoperability. Next step is to add at least one real production manager (e.g. Temporal, Flink, CRIU, vLLM/KV store) and compare integration effort against direct orchestration.
