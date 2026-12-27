# EXP-022: real-process SQLite fencing

Protocol v3 has 129 trials and runs the matrix twice by default. M1 and M3 are
two-process legal C cells; new M7 is a six-trial-per-strategy WAL C cell with
four writers sharing one key. M2 is the four-writer visible-revocation V cell
and M6 is the revoked-but-not-visible window. M4/M5 are a single honest
`lease` arm (not Q1/Q3 publication labels) covering normal release,
`_exit(73)`, SIGKILL, and TTL recovery.

The archive is `PASS`: Q3 inserted 34 rows (M1=12, M3=8, M6=8, M7=6), with
`WV=DP=FR=MI=0`. In M7, Q0/Q2 each insert 24 rows and have `DP=18`, while Q3
inserts exactly six. Across the matrix Q0 has `DP=38`; Q2 has `WV=48` and
`DP=82`; aggregate `WV=48`/`DP=120` are negative-control counts, not Q3
violations.
Window publications are `WP`/`DW`, not `WV`.

`audit.py` derives metrics and the decision from raw `results`, `revocations`,
`fences`, `receipts`, `leases`, and `ledger.effects`; it does not call harness
predicates. Tests repeat the reduction with a hard-coded key-cell oracle.
The auditor validates fence values, confirmed receipt/effect status, and the
recorded publication timestamp. A diagnostic `--trials N` run cannot be a
complete matrix; the archive stores first-run raw rows and both run signatures.
`wait_ms` covers the whole interval after `go`, so it is only an upper bound on
lock waiting.

Results apply only to controlled timestamps and real local processes in one
SQLite transaction domain. They do not establish cross-database atomicity,
distributed/network behavior, clock consensus, exactly-once external effects,
production readiness, throughput, or P99, and do not justify reopening P3.
