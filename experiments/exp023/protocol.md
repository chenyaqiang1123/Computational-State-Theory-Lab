# EXP-023 protocol: controlled clock steps and TTL leases

Protocol version: **EXP-023-v1**. This document freezes the experiment before
interpreting results.

## Scope and constants

The sole subject is `SQLiteArtifactManager` under one injected host clock.
`T0 = 100000000000` ns, `TTL = 1000000000` ns (`lease_seconds=1`), and
`u = 100000000` ns. Every row uses a fresh SQLite database, registers the same
payload, validates it, and invokes the real acquire/restore/reap/release methods.
There is no sleeping, network, concurrency, or random control flow.

A lease is predicted valid exactly when `issued_ns <= now < expires_ns`.
`effective_extension_ns` is the sum, for backward jumps landing inside that
interval, of `min(before_ns, expires_ns) - after_ns`. `resurrected` counts a
successful restore of the same token after it was rejected at or after expiry,
without intervening acquire, reap, or release of that token. Restore must not
change the leases table. Reap must delete exactly rows with null issuance or
expiry, or `expires_ns <= now`.

Tokens are UUIDs and therefore never compared across runs. Direct SQLite row
snapshots replace them with L1/L2 role labels before witness hashing.

## Frozen matrix and row expectations

| ID | Frozen operations (relative units) | Expected metrics |
|---|---|---|
| S01 | acquire 0; restore 5; release; restore | ok 1, rejected 1, final 0, extension 0 |
| S02 | acquire 0; restore 10u-1ns; restore 10; reap | ok 1, rejected 1, reaped 1 |
| S03 | acquire 0; restore 7.5; restore 2.5; reap | ok 2, extension 500000000 |
| S04 | acquire 0; restore -1ns; reap; restore 5 | ok 1, rejected 1, reaped 0 |
| S05 | acquire 0; reject 10; restore 5 | ok 1, rejected 1, resurrected 1, extension 500000000 |
| S06 | acquire 0; reap 10; restore 5 | rejected 1, reaped 1, resurrected 0 |
| S07 | L1 0; L2 10; both at 5; both at 15 | ok 1, rejected 3, acquire-reaped 1 |
| S08 | L1 0; reject/reap 20; L2 20; restore 20/15 | ok 1, rejected 2, reaped 1 |
| S09 | acquire 0; restore/reap 9; restore 9.5 | ok 2, rejected 0 |
| S10 | acquire 0; restore 8,4,6,1,7; reap | ok 5, extension 900000000 |
| S11 | acquire 0; clocks 9,12(reject),3(ok),13(reject),2(ok) | ok 2, rejected 2, resurrected 2, extension 1500000000 |
| S12 | L1 0; L2 3; checks 11; reap; checks 5; release L2 | ok 2, rejected 4, reaped 1, L2 extension 600000000 |
| S03-M | S03 through high-water clock | ok 2, extension 0 |
| S04-M | S04 through high-water clock | ok 2, rejected 0 (pre-issuance cost) |
| S05-M | S05 through high-water clock | rejected 2, resurrected 0, row retained |
| S08-M | S08 through high-water clock | ok 2, rejected 1; no L2 hole |
| S11-M | S11 through high-water clock | rejected 3, resurrected 0, row retained |

The S11-M count above is intentionally preserved as preregistered. See
[`ERRATUM.md`](ERRATUM.md) for the post-run counting correction; v1 criteria and
the archived decision are not changed.

The following machine-readable block repeats the frozen per-row expectations
and is checked by `--protocol-check` against the executable and archive:

<!-- EXPECTATIONS_JSON
{"S01":{"effective_extension_ns":0,"reaped":0,"rejected":1,"restore_ok":1,"resurrected":0,"token_present_final":0},"S02":{"effective_extension_ns":0,"reaped":1,"rejected":1,"restore_ok":1,"resurrected":0,"token_present_final":0},"S03":{"effective_extension_ns":500000000,"reaped":0,"rejected":0,"restore_ok":2,"resurrected":0,"token_present_final":1},"S03-M":{"effective_extension_ns":0,"rejected":0,"restore_ok":2,"resurrected":0},"S04":{"effective_extension_ns":0,"reaped":0,"rejected":1,"restore_ok":1,"resurrected":0,"token_present_final":1},"S04-M":{"effective_extension_ns":0,"rejected":0,"restore_ok":2},"S05":{"effective_extension_ns":500000000,"reaped":0,"rejected":1,"restore_ok":1,"resurrected":1,"token_present_final":1},"S05-M":{"reaped":0,"rejected":2,"restore_ok":0,"resurrected":0,"token_present_final":1},"S06":{"effective_extension_ns":0,"reaped":1,"rejected":1,"restore_ok":0,"resurrected":0,"token_present_final":0},"S07":{"effective_extension_ns":0,"new_lease_valid":1,"reaped_by_acquire":1,"rejected":3,"restore_ok":1,"resurrected":0,"token_present_L1":0},"S08":{"effective_extension_ns":0,"new_lease_valid":1,"reaped":1,"rejected":2,"restore_ok":1,"resurrected":0,"token_present_L1":0},"S08-M":{"new_lease_valid":1,"rejected":1,"restore_ok":2,"resurrected":0},"S09":{"effective_extension_ns":0,"reaped":0,"rejected":0,"restore_ok":2,"resurrected":0},"S10":{"effective_extension_ns":900000000,"reaped":0,"rejected":0,"restore_ok":5,"resurrected":0},"S11":{"effective_extension_ns":1500000000,"reaped":0,"rejected":2,"restore_ok":2,"resurrected":2,"token_present_final":1},"S11-M":{"reaped":0,"rejected":3,"restore_ok":0,"resurrected":0,"token_present_final":1},"S12":{"effective_extension_ns":600000000,"reaped":1,"rejected":4,"restore_ok":2,"resurrected":0,"token_present_L1":0,"token_present_L2":0}}
EXPECTATIONS_JSON -->

The five `-M` arms wrap only the injection point with `max(previous, now)`.
They neither change CST nor persist their high-water mark. They are descriptive
mitigation evidence, not a repair or production recommendation.

## Hypotheses

H23a predicts interval extension in S03/S10 and pre-issuance rejection in S04.
H23b predicts that S05 and S11 disprove safety invariant S23 (a token that has
crossed expiry must never restore again), while explicit reap and acquire-reap
prevent resurrection in S06/S07. H23c predicts premature expiry and a new-token
hole in S08, but ordinary validity in S09. H23m predicts the five paired-arm
differences above, including retained expired rows and the S04 boundary cost.

## Three-state decision

`PASS` means all 17 preregistered rows match, SQLite invariants hold, and two
complete normalized run signatures agree. It includes reproduction of the
resurrection risk and is **not** a safety approval. `COUNTEREXAMPLE` means any
expected metric or invariant differs. `INDETERMINATE` means missing evidence,
an execution/SQLite/cleanup failure, fewer than two runs, or unequal signatures.

## Limits

Results must not be extrapolated to NTP behavior, real clock drift, multiple
hosts or processes, distributed consensus, production safety, throughput,
latency, exactly-once behavior, or revocation visibility (reserved for EXP-024).
The experiment does not reopen P3 or establish native P1 integration. Clock
extension is an authorization-boundary risk, not a benefit.
