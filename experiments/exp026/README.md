# EXP-026: restart / high-water-loss boundary

Run `python3.12 -m experiments.exp026 --protocol-check` and then
`python3.12 -m experiments.exp026` (two deterministic runs by default).

The archive contains 96 cells: six frozen restart scripts × four independent
high-water arms (`N`, authority-only `A`, lease-only `L`, and `AL`) × Q0–Q3.
It uses the real SQLite CST manager and independently recomputes each frozen
24-tuple from timelines and read-only table snapshots. Restart discards both
in-memory high-water marks, repoints the manager lease clock, preserves the raw
clock and cell-level authority peak, and has no database or timeline effect.

`PASS` says only that the preregistered restart persistence boundary and costs
were reproduced. It is not a production safety result or persistent fix.

`summary.json` reports H26a–d, `S26_decomposition`, and `S26_costs`.

Do not extrapolate to NTP/drift, multiple hosts or processes, distributed
consensus, cross-database atomicity, exactly-once, performance, or real crash
recovery. The scripted restart and high-water wrappers are experiment-local.
