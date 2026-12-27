"""Command-line runner and deterministic archive writer for EXP-023."""

from __future__ import annotations

import argparse
import json
import platform
import re
import sqlite3
from pathlib import Path

from .audit import safety_signature, summarize
from .harness import E, PROTOCOL_VERSION, SCENARIOS, run_all


def raw_bytes(records):
    return b"".join((json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8") for r in records)


def summary_bytes(summary):
    return (json.dumps(summary, indent=2, sort_keys=True) + "\n").encode("utf-8")


def protocol_check():
    text = Path(__file__).with_name("protocol.md").read_text(encoding="utf-8")
    required = [PROTOCOL_VERSION, "T0 = 100000000000", "TTL = 1000000000", "COUNTEREXAMPLE",
                "INDETERMINATE", "effective_extension_ns", "resurrected", *SCENARIOS]
    missing = [x for x in required if x not in text]
    if missing or len(SCENARIOS) != 17 or set(E) != set(SCENARIOS):
        raise SystemExit("protocol check failed: " + repr(missing or "scenario matrix"))
    match = re.search(r"<!-- EXPECTATIONS_JSON\n(.*?)\nEXPECTATIONS_JSON -->", text, re.DOTALL)
    try:
        protocol_expectations = json.loads(match.group(1)) if match else None
    except json.JSONDecodeError:
        protocol_expectations = None
    if protocol_expectations != E:
        raise SystemExit("protocol check failed: row expectation drift")
    results = Path(__file__).with_name("results")
    raw_path, summary_path = results / "raw.jsonl", results / "summary.json"
    if raw_path.exists() or summary_path.exists():
        try:
            archived = [json.loads(line) for line in raw_path.read_text(encoding="utf-8").splitlines()]
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            valid = ([r["scenario_id"] for r in archived] == list(SCENARIOS)
                     and all(r["protocol_version"] == PROTOCOL_VERSION for r in archived)
                     and all(r["expected_metrics"] == E[r["scenario_id"]] for r in archived)
                     and summary["protocol_version"] == PROTOCOL_VERSION
                     and summary["scenario_count"] == 17)
        except (OSError, KeyError, ValueError, json.JSONDecodeError):
            valid = False
        if not valid:
            raise SystemExit("protocol check failed: archived result drift")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--protocol-check", action="store_true")
    parser.add_argument("--out", type=Path, default=Path(__file__).with_name("results"))
    parser.add_argument("--runs", type=int, default=2)
    ns = parser.parse_args()
    protocol_check()
    if ns.protocol_check:
        print("EXP-023 protocol OK")
        return 0
    records = run_all()
    signatures = [safety_signature(records)]
    for _ in range(1, ns.runs): signatures.append(safety_signature(run_all()))
    summary = summarize(records, signatures)
    summary.update(python_version=platform.python_version(), sqlite_version=sqlite3.sqlite_version,
                   scenario_count=len(records))
    if ns.runs < 2: summary["decision"] = "INDETERMINATE"
    ns.out.mkdir(parents=True, exist_ok=True)
    (ns.out / "raw.jsonl").write_bytes(raw_bytes(records))
    (ns.out / "summary.json").write_bytes(summary_bytes(summary))
    print(f"wrote {len(records)} rows to {ns.out}; decision={summary['decision']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
