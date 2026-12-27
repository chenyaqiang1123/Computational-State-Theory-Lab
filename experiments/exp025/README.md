# EXP-025: layered monotonicity mitigation matrix

Run `python3.12 -m experiments.exp025 --protocol-check` and then
`python3.12 -m experiments.exp025` (two deterministic runs by default).

The archive contains 160 cells: ten frozen clock scripts × four independent
high-water arms (`N`, authority-only `A`, lease-only `L`, and `AL`) × Q0–Q3.
It uses the real SQLite CST manager and independently recomputes each frozen
23-tuple from timelines and read-only table snapshots.

`PASS` says only that the preregistered decomposition and its costs were
reproduced. Authority monotonicity makes WVR arithmetically impossible here;
Q3 also depends on one transaction, a fence/receipt, and its partial unique
index. C06 has no extension because reap first deletes the row, and C10 Q3's
baseline WVR is zero because idempotency hits. These are construction
guarantees, not a production safety result.

`summary.json` reports H25a–d from their own branch cells and distinguishing
controls, plus top-level `S25_costs` counts for pushed observations and
pre-issuance restores. See [ERRATUM.md](ERRATUM.md) for the frozen protocol
prose's corrected arm-difference arithmetic; no expectation or criterion was
changed.

Do not extrapolate to NTP/drift, multiple hosts or processes, distributed
consensus, cross-database atomicity, exactly-once, performance, or restart
persistence. The high-water wrappers are experiment-local and are not a fix.
