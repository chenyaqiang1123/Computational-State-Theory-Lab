# EXP-025 erratum

The frozen protocol prose says the AL arm differs from N in 25 cells for the
11 publication metrics. Independent enumeration of the frozen expectations
and archived observations gives **24**: A differs in 23 cells, L in 2, and
their C07/Q1 overlap accounts for one cell (`23 + 2 - 1 = 24`). This is a
preregistered prose arithmetic error only; `EXPECTATIONS_JSON`, criteria,
scripts, and all 160 cells remain unchanged.

The complete independently recomputed difference counts versus N are:

| arm | 11 publication metrics | 9 lease metrics | complete 23-tuple |
| --- | ---: | ---: | ---: |
| A | 23 | 24 | 28 |
| L | 2 | 24 | 28 |
| AL | 24 | 28 | 28 |

This erratum does not turn `PASS` into a safety approval. The high-water marks
remain experiment-local, process-memory wrappers that disappear on restart;
they are not a fix.
