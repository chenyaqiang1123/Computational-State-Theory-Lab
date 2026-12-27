# EXP-024 protocol: shared clock, TTL leases, and Q3 fences

Protocol version **EXP-024-v1**. This preregistration freezes `T0 =
100000000000`, `TTL = 1000000000` (`lease_seconds=1`), `u = 100000000`, and
`Q2_GAP_NS = 2000000`. Every cell uses a new directory and the real
`SQLiteArtifactManager` and `ArtifactRef`. The manager, revocation insertion,
restore, and publication predicates read the same clock object. No sleeps,
threads, processes, network, or randomness control execution.

The controllable arm uses `tau=raw_ns`. A `-M` arm uses
`tau=max(high_water,raw_ns)`, initially T0. Q2's two millisecond insertion gap
changes only `published_ns`; it does not update the clock or high-water mark.
The lease predicate is `issued_ns <= tau < expires_ns`; visibility is
`visible_at_ns <= tau`. Q3 checks visibility, fence 1, and the confirmed
receipt in one `BEGIN IMMEDIATE`, and uses the Q3 partial unique index.

The frozen scenarios are S01--S12 plus S04-M, S06-M, S08-M, S09-M, S10-M,
and S11-M. Their operations are exactly those in the design: acquire at 0;
S01 restore 1/publish 2/release/restore; S02 revoke 3 delta 0, restore/publish
5; S03 revoke 3 delta 5, restore 4/publish 5; S04 revoke 3 delta 5, visit 9,
restore 9, rollback and publish/restore 5; S05 is S04 rolling to 2; S06
publishes at 5, visits 9, then publishes/restores at 4; S07 publishes at 9;
S08 rejects and publishes at 12 then restores/publishes at 5; S09 reaps at
12 before the same two attempts; S10 visits T0-1ns then publishes and later
restores at 5; S11 uses delta 0 and publishes at 5 then 2; S12 publishes at
8u-1ms (Q2 insertion at V+1ms), visits 9, then publishes/restores at 5.
Paired arms execute the identical raw timeline through the high-water clock.

Each cell freezes `(rows,WP,WV,WVR,DP,DW,ESC_ns,blocked,MI,FR,hit)`.
WP follows execution order after revoke; WVR counts inserted attempts where
`tau_check < visible_at_ns <= peak_before`; backdated means publication before
revocation time. MI is a missed legal publication, FR is Q3's legal MI, and
hit is a predicate-pass hidden by Q3 idempotency. Scenario lease metrics are
`restore_ok,rejected,revoked_delivered,lease_resurrected,effective_extension_ns,
reaped,token_present_final,lease_valid_post_rollback,revocation_invisible_again`.
Restore may not mutate leases; reap must remove exactly expired/null rows; Q3
may never have more than one result row.

S24 says that after visibility has once been crossed, effective time never
falls below visibility. H24a predicts its violation and WVR in rollback arms;
H24b predicts all six high-water arms have WVR zero (with pre-issuance and
retention costs); H24c predicts forward-jump expiry/visibility behavior; H24d
predicts that Q1 ignores visible revocation and blocks only when its lease is
absent/invalid.

`PASS` requires all 72 cells and all lease metrics to match, every invariant
to hold, and two normalized signatures to agree. It means the predicted risk
was reproduced, never that the system is safe. Any mismatch is
`COUNTEREXAMPLE`; missing evidence, execution failure, fewer than two runs, or
signature disagreement is `INDETERMINATE`. Results must not be extrapolated to
NTP, drift, multi-host/process execution, distributed consensus, cross-database
atomicity, exactly-once, production safety, performance, or restart-persistent
high-water behavior.

<!-- EXPECTATIONS_JSON
{"S01":{"Q0":[1,0,0,0,0,0,0,0,0,0,0],"Q1":[1,0,0,0,0,0,0,0,0,0,0],"Q2":[1,0,0,0,0,0,0,0,0,0,0],"Q3":[1,0,0,0,0,0,0,0,0,0,0]},"S02":{"Q0":[1,1,1,0,0,0,0,0,0,0,0],"Q1":[1,1,1,0,0,0,0,0,0,0,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0]},"S03":{"Q0":[1,1,0,0,0,0,300000000,0,0,0,0],"Q1":[1,1,0,0,0,0,300000000,0,0,0,0],"Q2":[1,1,0,0,0,0,300000000,0,0,0,0],"Q3":[1,1,0,0,0,0,300000000,0,0,0,0]},"S04":{"Q0":[1,1,0,1,0,0,300000000,0,0,0,0],"Q1":[1,1,0,1,0,0,300000000,0,0,0,0],"Q2":[1,1,0,1,0,0,300000000,0,0,0,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,0]},"S05":{"Q0":[1,1,0,1,0,0,600000000,0,0,0,0],"Q1":[1,1,0,1,0,0,600000000,0,0,0,0],"Q2":[1,1,0,1,0,0,600000000,0,0,0,0],"Q3":[1,1,0,1,0,0,600000000,0,0,0,0]},"S06":{"Q0":[2,2,0,2,1,0,300000000,0,0,0,0],"Q1":[2,2,0,2,1,0,300000000,0,0,0,0],"Q2":[2,2,0,2,1,0,300000000,0,0,0,0],"Q3":[1,1,0,1,0,0,300000000,0,0,0,1]},"S07":{"Q0":[1,1,1,0,0,0,0,0,0,0,0],"Q1":[1,1,1,0,0,0,0,0,0,0,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0]},"S08":{"Q0":[2,2,1,1,1,1,0,0,0,0,0],"Q1":[1,1,0,1,0,0,0,1,0,0,0],"Q2":[1,1,0,1,0,0,0,1,0,0,0],"Q3":[1,1,0,1,0,0,0,1,0,0,0]},"S09":{"Q0":[2,2,1,1,1,1,0,0,0,0,0],"Q1":[0,0,0,0,0,0,0,2,0,0,0],"Q2":[1,1,0,1,0,0,0,1,0,0,0],"Q3":[1,1,0,1,0,0,0,1,0,0,0]},"S10":{"Q0":[1,0,0,0,0,0,0,0,0,0,0],"Q1":[0,0,0,0,0,0,0,1,1,0,0],"Q2":[1,0,0,0,0,0,0,0,0,0,0],"Q3":[1,0,0,0,0,0,0,0,0,0,0]},"S11":{"Q0":[2,2,1,1,1,0,0,0,0,0,0],"Q1":[2,2,1,1,1,0,0,0,0,0,0],"Q2":[1,1,0,1,0,0,0,1,0,0,0],"Q3":[1,1,0,1,0,0,0,1,0,0,0]},"S12":{"Q0":[2,2,0,1,1,0,1000000,0,0,0,0],"Q1":[2,2,0,1,1,0,1000000,0,0,0,0],"Q2":[2,2,1,1,1,0,1000000,0,0,0,0],"Q3":[1,1,0,0,0,0,1000000,0,0,0,1]},"S04-M":{"Q0":[1,1,1,0,0,0,0,0,0,0,0],"Q1":[1,1,1,0,0,0,0,0,0,0,0],"Q2":[0,0,0,0,0,0,0,1,0,0,0],"Q3":[0,0,0,0,0,0,0,1,0,0,0]},"S06-M":{"Q0":[2,2,2,0,1,0,0,0,0,0,0],"Q1":[2,2,2,0,1,0,0,0,0,0,0],"Q2":[0,0,0,0,0,0,0,2,0,0,0],"Q3":[0,0,0,0,0,0,0,2,0,0,0]},"S08-M":{"Q0":[2,2,2,0,1,2,0,0,0,0,0],"Q1":[0,0,0,0,0,0,0,2,0,0,0],"Q2":[0,0,0,0,0,0,0,2,0,0,0],"Q3":[0,0,0,0,0,0,0,2,0,0,0]},"S09-M":{"Q0":[2,2,2,0,1,2,0,0,0,0,0],"Q1":[0,0,0,0,0,0,0,2,0,0,0],"Q2":[0,0,0,0,0,0,0,2,0,0,0],"Q3":[0,0,0,0,0,0,0,2,0,0,0]},"S10-M":{"Q0":[1,0,0,0,0,0,0,0,0,0,0],"Q1":[1,0,0,0,0,0,0,0,0,0,0],"Q2":[1,0,0,0,0,0,0,0,0,0,0],"Q3":[1,0,0,0,0,0,0,0,0,0,0]},"S11-M":{"Q0":[2,2,2,0,1,0,0,0,0,0,0],"Q1":[2,2,2,0,1,0,0,0,0,0,0],"Q2":[0,0,0,0,0,0,0,2,0,0,0],"Q3":[0,0,0,0,0,0,0,2,0,0,0]}}
EXPECTATIONS_JSON -->

The exact nine lease tuples, in the metric order stated above, are:

```text
S01 (1,1,0,0,0,0,0,0,0); S02 (1,0,1,0,0,0,1,0,0);
S03 (1,0,0,0,0,0,1,0,0); S04 (2,0,1,0,400000000,0,1,1,1);
S05 (2,0,1,0,700000000,0,1,1,1); S06 (2,0,1,0,900000000,0,1,1,1);
S07 (1,0,1,0,0,0,1,0,0); S08 (1,1,0,1,500000000,0,1,1,1);
S09 (0,2,0,0,0,1,0,0,1); S10 (1,1,0,0,0,0,1,1,0);
S11 (2,0,1,0,300000000,0,1,1,1); S12 (2,0,1,0,400000000,0,1,1,1);
S04-M (2,0,2,0,0,0,1,1,0); S06-M (2,0,2,0,0,0,1,1,0);
S08-M (0,2,0,0,0,0,1,0,0); S09-M (0,2,0,0,0,1,0,0,0);
S10-M (2,0,0,0,0,0,1,1,0); S11-M (2,0,2,0,0,0,1,1,0).
```
