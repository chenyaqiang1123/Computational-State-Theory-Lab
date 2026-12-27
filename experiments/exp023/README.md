# EXP-023: clock steps and TTL leases

This deterministic experiment injects backward and forward clock steps into the
real SQLite artifact manager. Its 12 base scenarios quantify lease interval
behavior, resurrection after an unreaped expiry, reap timing, forward-jump
holes, release, and per-token isolation. Five paired arms describe an in-process
monotonic high-water wrapper and its boundary cost.

Run from the repository root:

```sh
python -m experiments.exp023 --protocol-check
python -m experiments.exp023
python -m unittest tests.test_exp023 -v
```

The archived overall decision is **`COUNTEREXAMPLE`**: 16 of 17 rows pass, while
S11-M fails because its frozen expectation says `rejected=3` but all four
restore attempts are rejected (`observed=4`). This is a preregistration counting
error, documented in [ERRATUM.md](ERRATUM.md), not an implementation defect.
The base H23a/H23b/H23c results still match: S05 has `resurrected=1`, S11 has
`resurrected=2`, and `S23_disproved=true`.

Neither `PASS` nor `COUNTEREXAMPLE` is a safety approval. Results cover only one
trusted host clock under controlled injection—not real drift, multiple hosts,
distributed consensus, cross-database atomicity, exactly-once behavior,
production safety, throughput, or tail latency. H23d revocation visibility is
reserved for EXP-024. The monotonic high-water arm is only an in-process wrapper:
its state is lost on restart, it does not reap expired rows, and it is neither a
repair nor a safety approval. See `protocol.md` for definitions and strict
limits. Unlike EXP-022, this experiment uses no process failure or concurrency.
