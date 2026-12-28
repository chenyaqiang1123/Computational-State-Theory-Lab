# EXP-028 — Recovery-state mutation

This deterministic, single-process experiment measures five mutations of a persistent combined watermark under fail-open (`D`) and fail-closed (`F`) loading. It runs six scripts across four arms and Q0–Q3: 96 independent cells.

```sh
python3 -m experiments.exp028 --protocol-check
python3 -m experiments.exp028
python3 -m unittest tests.test_exp028 -v
```

`PASS` means only that the preregistered harness boundary was reproduced. This is not a production recovery protocol, safety approval, real power-loss test, or distributed result. Stale detection assumes the authority generation anchor was not rolled back.

See [ERRATUM.md](ERRATUM.md) for the correction from design-time placeholder digest prefixes to SHA-256 values measured from the real SQLite `watermark.db` bytes.
