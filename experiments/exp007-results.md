# EXP-007 — Results and limitations

GitHub Actions run 50629473459 completed on Python 3.10.22 and 3.12.16. All unit tests and prior experiment checks passed; the EXP-007 pilot completed.

| Metric | Python 3.10 | Python 3.12 |
|---|---:|---:|
| RECOMPUTABLE descriptor validation | 6.23 µs/op | 4.44 µs/op |
| RESTORABLE descriptor validation | 5.53 µs/op | 3.96 µs/op |
| APPROXIMATE descriptor validation | 6.14 µs/op | 5.29 µs/op |
| IRREPLACEABLE descriptor validation | 5.94 µs/op | 4.36 µs/op |
| SQLite intent → dispatch → unknown | 4.11 ms/op | 1.21 ms/op |

These are single-run CI microbenchmarks, not stable performance estimates. The large SQLite variance reflects hosted-runner and filesystem effects; each ledger operation opens a connection and commits separately. Do not use these values for production sizing or compare them directly with a batched transaction. The only supported conclusion is that the prototype executes and the semantic checks are inexpensive relative to the local effect-ledger transaction path in this microbenchmark.

Correctness tests cover: byte payload integrity, deterministic recipe reconstruction, approximate quality-budget rejection, protected-record eviction refusal, idempotency-key binding, unknown outcome persistence across reopen, prohibition of blind retry, and requirement for an authoritative receipt before a terminal outcome. No external service was called; this is not an exactly-once proof.
