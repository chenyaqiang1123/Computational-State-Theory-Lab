# EXP-027: persistent high-water prototype boundary

Run `python3.12 -m experiments.exp027 --protocol-check`, then
`python3.12 -m experiments.exp027` (two deterministic runs by default).

The archive contains 80 cells: five frozen scripts × N/M/D/W × Q0–Q3. Arm D
synchronously commits its combined watermark before use. W delays the commit:
clean restart flushes it, while `crash_before_persist` discards it. Both actions
emit an auditable event and have no business-table side effects.

`PASS` only reproduces this controlled persistence-timing boundary. It is not
a production safety result, persistent fix, or real crash/ power-loss result.
Do not extrapolate to multiple hosts, consensus, cross-database atomicity,
exactly-once behavior, throughput, or tail latency.
