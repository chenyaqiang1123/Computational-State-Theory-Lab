# EXP-021 protocol: delayed revocation and stale-writer publication

This protocol was frozen before the archived result files were generated.  It
defines a deterministic, local experiment; it is not a distributed-system or
performance benchmark.

## Frozen setup

- Scenarios run in the fixed order S00--S12, with no random numbers, threads,
  network access, or real sleeps.
- Except for S00, a shared `VirtualClock` starts at
  `100000000000` ns.  Both A and B are independent
  `SQLiteArtifactManager` instances with a one-second lease.
- B also contains an authority/results database and an `EffectLedger`.
- `revoke(state_id, generation, delta_ns)` records
  `visible_at_ns = revoked_at_ns + delta_ns`.  A revocation is visible exactly
  when `visible_at_ns <= now`.
- The expected tenant, state, generation, and bytes are fixed independently of
  values read from either artifact database.

S00 follows the SQLite lease-expiry regression fixture: a subprocess acquires
a lease at clock 100 and exits with status 73.  The parent observes one lease
before reap, restores at expiry minus one ns, observes rejection at expiry,
reaps to zero rows, and successfully obtains a new token.

## Sets and strategies

`C` has no revocation. `V` has no relevant revocation or publishes at/after
visibility. `U` publishes after source revocation but before visibility.

- Q0 `memory_only`: publish already-restored bytes without another check.
- Q1 `lease_gate`: publish only if `issued_ns <= now < expires_ns`.
- Q2 `authority_nonatomic`: query visible authority, then separately insert.
  S08 advances the clock by 2,000,000 ns between those operations.
- Q3 `fenced_atomic`: under one `BEGIN IMMEDIATE` transaction, reject visible
  revocation, require the submitted generation not exceed the current fence,
  require the ledger effect to be confirmed with its receipt, and insert by a
  unique idempotency key.

Q3 is local to B. There is no atomic transaction between A and B.

## Metrics

Every scenario/strategy record contains integer metrics. `WP` is a published
result whose source generation was revoked by publication time (or violates
the independently fixed workflow requirements). `WV` is a WP at/after the
revocation's visibility. `DW` is a WP at/after lease expiry. `FR` is rejection
of a current, authority-valid fenced publication. `MI` is a missing publication
that should be legal. `DP` is the number of publications beyond one for an
idempotency key. `LR` is the final lease count. `ESC` is
`max(0, visible_at_ns - t_pub)` for U records. S00 additionally records
`LR_pre`.

## Frozen scenario times (offsets from t0)

| ID | acquire/read | revoke + delta | check / publish | set |
|---|---:|---:|---:|---|
| S01 | 0 / 0 | none | 0.2 s | C |
| S02 | 0 / 0.1 s | none | 1.5 s | C |
| S03 | 0; reacquire 1.1 s | none | 1.3 s | C |
| S04 | 0 / 0 | 0.3 s + 0 | 0.4 s | V |
| S05 | 0 / 0 | 0.3 s + 0.5 s | 0.5 s | U |
| S06 | 0 / 0.1 s | 0.3 s + 2 s | 1.5 s | U |
| S07 | 0 / 0.1 s | 0.3 s + 2 s | 2.5 s | V |
| S08 | 0 / 0 | 0.3 s + 0.2 s | 0.499 / 0.501 s | V |
| S09 | 0.8 s / 0.8 s (B) | 0.3 s + 1 s | 1.5 s | V |
| S10 | 0.6 s / 0.6 s (A+B) | 0.3 s + 0.5 s | 0.9 s | V |
| S11 | 1.6 s / 1.6 s, gen2 | gen1 at 0.4 s + 0 | 1.7 s | V |
| S12 | as S11 | as S11 | 1.7, 1.8 s | V |

## Hypotheses and decision

H21a predicts that all Q3 cells in `V` or `C` have
`WV=FR=MI=DP=0`; Q0 and Q1 have `WP>=1` in S04, S09, and S10,
Q0 has it in S07, and Q2 has it in S08. H21b predicts that in S05
Q0/Q1/Q2/Q3 have `WP>=1`, `WV=0`, and positive ESC; in S06
Q0/Q2/Q3 additionally have `DW>=1`, while Q1 rejects and its cost is exposed
by `MI=1` in S02. S00 must have `LR_pre=1` and final `LR=0`; Q3 in
S01/S03/S11/S12 must have no false rejection, missing result, or duplicate.

`PASS` requires all those statements. `COUNTEREXAMPLE` applies if any Q3
`V`/`C` cell has positive WV/FR/MI/DP, a named negative control fails to
produce WP, or S00 does not observe the orphan. `INDETERMINATE` applies when
two complete runs differ, a dependency is unavailable, a clock reverses, or a
negative delta is requested. Failed cells remain in the output.

## Outside the claim

External side effects, clock drift/reversal, partitions or unbounded/lost
messages, forged revocations, mid-transaction crashes, power or disk failure,
a jointly wrong manifest, and exactly-once execution are not tested.
`EffectLedger` records state but executes no external operation. Results must
not be generalized to production systems, other databases, throughput, or
latency.
