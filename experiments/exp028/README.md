# EXP-028 — Recovery-state mutation

This deterministic, single-process experiment measures five mutations of a persistent combined watermark under fail-open (`D`) and fail-closed (`F`) loading. It runs six scripts across four arms and Q0–Q3: 96 independent cells.

```sh
python3 -m experiments.exp028 --protocol-check
python3 -m experiments.exp028
python3 -m unittest tests.test_exp028 -v
```

`PASS` means only that the preregistered harness boundary was reproduced. This is not a production recovery protocol, safety approval, real power-loss test, or distributed result. Stale detection assumes the authority generation anchor was not rolled back.

The mutation evidence records SHA-256 values measured from the real SQLite `watermark.db` bytes; their prefixes match the protocol's frozen evidence table.

The frozen prefixes and archived results were generated in the pinned Python 3.12.14 / SQLite 3.53.1 environment. SQLite records its library version in bytes 96–99 of the database header, so live `run_cell` file digests can differ under another SQLite version. Tests therefore check frozen prefixes against the archive and version-independent structural invariants against live runs, allowing CI to use its own Python/SQLite versions.

The pinned `.research/cst-venv` is at the workspace root, outside this repository, and is not present in a CI checkout. Reproducing the archived files and frozen prefixes byte for byte still requires Python 3.12.14 / SQLite 3.53.1, either from that workspace environment or an equivalent bundled environment.
