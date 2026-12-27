"""CLI and normalized result writer for EXP-022."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .harness import SEED, matrix, run_all, summarize
from .audit import safety_signature


def raw_bytes(records: list[dict[str, object]]) -> bytes:
    return b"".join((json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n").encode() for r in records)


def summary_bytes(value: dict[str, object]) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def protocol_check() -> None:
    protocol = Path(__file__).with_name("protocol.md").read_text()
    required = ("129 trials", "Q0", "Q2", "Q3", "lease", "SKIPPED_WAL",
                "COUNTEREXAMPLE", "INDETERMINATE", "ATTACH", "480 s")
    missing = [item for item in required if item not in protocol]
    if missing or len(matrix()) != 129:
        raise SystemExit(f"protocol check failed: {missing or 'matrix size'}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--out", type=Path, default=Path(__file__).with_name("results"))
    parser.add_argument("--protocol-check", action="store_true")
    ns = parser.parse_args()
    protocol_check()
    if ns.protocol_check:
        print("EXP-022 protocol OK")
        return 0
    records = run_all(ns.trials, ns.seed, ns.timeout)
    signatures = [safety_signature(records)]
    for run in range(1, ns.runs):
        signatures.append(safety_signature(run_all(ns.trials, ns.seed, ns.timeout)))
    summary = summarize(records, full=ns.trials is None)
    summary["run_signatures"] = signatures
    consistent = len(signatures) >= 2 and all(item == signatures[0] for item in signatures[1:])
    summary["checks"]["runs_consistent"] = consistent
    summary["checks"]["complete_matrix"] &= ns.trials is None and ns.runs >= 2
    if not consistent or not summary["checks"]["complete_matrix"]:
        summary["decision"] = "INDETERMINATE"
    ns.out.mkdir(parents=True, exist_ok=True)
    (ns.out / "raw.jsonl").write_bytes(raw_bytes(records))
    (ns.out / "summary.json").write_bytes(summary_bytes(summary))
    print(f"wrote {len(records)} trials to {ns.out}; decision={summary['decision']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
