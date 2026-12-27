# EXP-023 v1 erratum: S11-M rejection count

The preregistered S11-M expectation `rejected=3` is a design counting error.
S11 contains four restore attempts, and the monotonic high-water clock rejects
all four:

| Step | Injected time | Effective high water | Result | Rejected total |
|---|---:|---:|---|---:|
| acquire | T0 | T0 | L1 is `[T0, T0+10u)` | 0 |
| restore | T0+12u | T0+12u | rejected at/after expiry | 1 |
| restore | T0+3u | T0+12u | rejected after clamping | 2 |
| restore | T0+13u | T0+13u | rejected at/after expiry | 3 |
| restore | T0+2u | T0+13u | rejected after clamping | 4 |

Thus the corrected expectation for a future protocol version is:
`restore_ok=0, rejected=4, resurrected=0, reaped=0,
token_present_final=1`.

The v1 expectation and criteria remain unchanged to preserve preregistration.
The archive is not rerun to manufacture a pass, and its decision remains
`COUNTEREXAMPLE` (`expected rejected=3`, `observed=4`).
