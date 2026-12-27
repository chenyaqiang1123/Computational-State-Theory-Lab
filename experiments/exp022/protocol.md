# EXP-022 revised protocol

Protocol version: 3. Version 1 was rejected for zero-insertion Q3 cells;
version 2 repaired that defect and passed review with a four-process legal-cell
coverage gap. Version 3 adds that cell, strengthens the auditor, and reports
M4/M5 honestly as lease-only trials rather than distinct publication strategies.

## Scope and hypotheses

EXP-022 tests only real local Python processes contending on one SQLite
transaction domain, plus lease survival after a real child death.  H22a says
that Q3 has `WV=DP=FR=MI=0`.  H22b says a dead child's lease remains present
before expiry (`LR_pre=1`), is usable at expiry minus one nanosecond, is
unusable at expiry, is reaped (`LR_post=0`), and its old token cannot be used
again.  Q0 and Q2 are negative controls and must collectively exhibit
`WP>=1`; Q2 `WV` is a reported hit rate, not a per-trial requirement.

This is a safety experiment, not a timing benchmark.  Process arrival order,
individual lock failures, and exact elapsed times are not assertions.

## Frozen matrix

The default matrix has 129 trials, seed 20261227.

| arm | mode | strategies | trials each | processes | purpose |
|---|---|---|---:|---:|---|
| M1 | WAL | Q0,Q2,Q3 | 12 | 2 | legal C cell; same-key concurrent publication |
| M2 | WAL | Q3,Q2 | 12 | 4 | visible-revocation/write-lock contention |
| M3 | rollback | Q3,Q2 | 8 | 2 | legal C cell; ATTACH receipt predicate |
| M4 | rollback | lease | 8 | 1 child | controlled TTL; `_exit(73)`/SIGKILL |
| M5 | rollback | lease | 3 | 1 child | real clock, TTL=1 s, sleep about 1.15 s |
| M6 | rollback | Q0,Q2,Q3 | 8 | 2 | pre-visibility window cell |
| M7 | WAL | Q0,Q2,Q3 | 6 | 4 | legal C cell; four-process same-key publication |

Each trial uses a fresh temporary directory.  Writers announce `<id>.ready`;
the parent creates `go` only after every writer is ready.  Q2 additionally
announces `<id>.checked` and waits for `publish`, creating a real scheduling
boundary between its read and write transactions.  Start order is shuffled by
the recorded seed but is not part of correctness.

## Strategies

* Q0 (`memory_only`) inserts a result without consulting revocation state.
* Q2 (`authority_nonatomic`) checks visible revocation in one transaction,
  crosses the file latch, then inserts in another transaction.
* Q3 (`fenced_atomic`) uses one `BEGIN IMMEDIATE` transaction to jointly test
  the generation fence, confirmed receipt, and absence of a revocation visible
  at publication, then uses `INSERT OR IGNORE` under a partial unique index.
* `lease` is not a publication strategy. M4/M5 exercise token validity before
  expiry and invalidity after expiry/death; they make no Q1-versus-Q3 claim.

Lock/busy `sqlite3.OperationalError` is classified as `lock_error`; a writer
uses at most three attempts.  Exhaustion or timeout is INDETERMINATE, never a
failed safety observation.

## Journal and ATTACH constraint

M1/M2/M7 WAL trials mirror the preregistered confirmed receipt into
`authority.db`; Q3 reads only that database.  M3 uses rollback journal and
keeps the `ATTACH ledger.db` form.  It provides no evidence for cross-database
atomicity.  Failure to obtain WAL is `SKIPPED_WAL` and INDETERMINATE, never a
silent skip.  M6 simulates propagation delay; it is not a network partition.

## Metrics and independent audit

After children exit, `audit.py` independently scans archived raw rows from
`results`, `revocations`, `fences`, `receipts`, `leases`, and `ledger.effects`;
it imports neither writer nor harness predicates. `WP` counts publications whose source was revoked;
`WV` additionally requires `visible_at_ns <= published_ns`; `DP` is the excess
row count per idempotency key; `FR` is rejection in a preregistered legal C/V
cell; `MI` is absence in a preregistered required cell; `ESC` is the remaining
unobservable interval; `DW` counts a write after revocation but before
visibility.  Lease metrics are `LR_pre`, `LR_post`, `reaped`, and
`expired_restore_ok` (one means the expired token incorrectly restored).
`FR` and `MI` are live alarms: every Q3 trial whose publication precedes
visibility must contain exactly one result; a visible-revocation Q3 trial must
contain none. Eligibility additionally requires `current_fence>=1`, confirmed
receipt/effect rows, and every inserted `published_ns` must equal the recorded
trial value. `wait_ms` is the entire post-`go` worker duration and therefore
only an upper bound on lock wait. `lock_error`, exit codes, platform/Python/SQLite versions, and a
SHA-256 hash of canonical audited rows are retained in every raw record.

## Decision and stopping rules

PASS requires all Q3 safety metrics zero, all H22b boundary checks, observed
Q0/Q2 `WP`, no cleanup failure, maximum recorded lock wait no more than 5000
ms, and at most 5% INDETERMINATE trials.  Any safety violation or missing
negative control is COUNTEREXAMPLE.  Timeout, exhausted lock retry, cleanup
failure, unavailable WAL, wait over 5000 ms, inconsistent complete-run safety
classification, or more than 5% INDETERMINATE is INDETERMINATE.  A worker has
15 s (M4/M5: 30 s), a trial 60 s, and the full matrix 480 s.  Processes are
started in new sessions and killed as process groups on timeout.  A timeout,
cleanup failure, confirmed counterexample, or >5% indeterminate rate stops the
run; records are never deleted, retried with a chosen seed, or filtered.

The default `--runs 2` repeats the complete run and requires identical safety
classification. Only the first run is archived row-by-row; the second is
retained as its safety signature. `--trials N` is a fast diagnostic which
takes the first N preregistered trials and cannot PASS or claim completeness;
only a default 129-trial run with at least two runs may claim the full-matrix decision.

## Prohibited extrapolation

Even PASS means only that Q3's single-domain fence survived this controlled
clock/real-process SQLite experiment.  It does not establish cross-database
atomic commit, distributed consistency, real network or remote revocation,
clock consensus, external-effect exactly-once, production readiness,
throughput, or P99.  Q3's `WV=0` and `DP=0` partly follow from the preinstalled
fence and unique index.  EXP-022 is not by itself a reason to reopen P3.
