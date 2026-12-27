# EXP-024: shared clock, revocation visibility, and TTL leases

The frozen 18-scenario × Q0--Q3 matrix produced 72/72 matching cells in two
deterministic runs (`decision: PASS`). S24 was disproved: after visibility was
crossed, a controllable-clock rollback made revocation invisible again. In
particular S04 Q3 had `WVR=1`; S08 resurrected its unreaped lease; S09 reaped
the lease yet Q3 still had `WVR=1`. All six high-water arms had WVR zero, while
S10-M exposed the pre-issuance tradeoff and S08-M retained an expired row.

Run with the bundled Python 3.12:

```sh
python -m experiments.exp024 --protocol-check
python -m experiments.exp024
python -m unittest tests.test_exp024 -v
```

The archive contains 72 JSONL witnesses and a two-run summary. `--out DIR`
writes an independently reproducible archive; `--runs` defaults to two.

Q3's zero WV in S07/S04-M is guaranteed by its same-transaction `now`
predicate plus the preloaded fence and receipt. Its zero DP in S06/S12 is
guaranteed by the partial unique index and `INSERT OR IGNORE`. Those are
construction properties, not independently measured safety improvements.
S04 does not show failed SQL atomicity: it shows that Q3's consistent predicate
depends on monotonic time. This experiment adds the shared-clock interaction to
EXP-021 and EXP-023; it does not modify CST or prove behavior for NTP, drift,
multiple hosts/processes, restarts, distributed clocks, cross-database commits,
exactly-once delivery, production safety, throughput, or latency. PASS means
the predicted risk was reproduced and is not a safety approval.
