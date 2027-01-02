"""Reproduce and validate the frozen EXP-032 matrix."""
from __future__ import annotations

import argparse
import json
import platform
import sqlite3
from pathlib import Path

from .audit import NAMES, audit_record, safety_signature, summarize
from .harness import (ARMS, EXPECTATIONS, FAULT_CODE, PROTOCOL_VERSION,
                      SCENARIOS, SCRIPTS, STRATEGIES, load_expectations, run_all)


def raw_bytes(records):
    return b"".join((json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n").encode()
                    for r in records)


def summary_bytes(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def protocol_check():
    text = Path(__file__).with_name("protocol.md").read_text()
    required = [PROTOCOL_VERSION, "100000000000", "1000000000", "2000000",
                "COUNTEREXAMPLE", "INDETERMINATE", "EXPECTATIONS_JSON",
                "两层独立存储格式", "加载/校验/清理/锁存", "75 字段顺序", "禁止外推",
                *(f"H35{x}" for x in "abcd"), *FAULT_CODE, *SCENARIOS]
    expected = load_expectations()
    matrix_ok = set(expected) == set(SCENARIOS) and all(
        set(expected[s]) == set(ARMS) and all(
            set(expected[s][a]) == set(STRATEGIES) and all(
                len(v) == 75 and all(type(x) is int for x in v)
                for v in expected[s][a].values()) for a in ARMS) for s in SCENARIOS)
    scripts_ok = all(sum(a[0] == "restart" for a in script) == 2
                     for script in SCRIPTS.values())
    for sid, spec in zip(SCENARIOS, (None, ("auth", "pre_write"), ("lease", "mid_write"),
                                     ("auth", "pre_anchor"), ("lease", "pre_rename"),
                                     ("lease", "pre_anchor"))):
        faults = [(i, a[2]) for i, a in enumerate(SCRIPTS[sid]) if a[0] == "set" and len(a) == 3]
        scripts_ok &= [k for _, k in faults] == ([] if spec is None else [spec])
        scripts_ok &= all(SCRIPTS[sid][i + 1][0] == "restart" for i, _ in faults)
    scripts_ok &= sum(a[0] == "mutate" for a in SCRIPTS["R06"]) == 1
    if any(x not in text for x in required) or not matrix_ok or not scripts_ok or expected != EXPECTATIONS:
        raise SystemExit("protocol check failed: frozen matrix, scripts or required sections")
    results = Path(__file__).with_name("results")
    if (results / "raw.jsonl").exists():
        rows = [json.loads(x) for x in (results / "raw.jsonl").read_text().splitlines()]
        summary = json.loads((results / "summary.json").read_text())
        keys = {(r["scenario_id"], r["arm"], r["strategy"]) for r in rows}
        if len(rows) != 96 or keys != {(s, a, q) for s in SCENARIOS for a in ARMS for q in STRATEGIES}:
            raise SystemExit("protocol check failed: archive coverage")
        for row in rows:
            oracle = dict(zip(NAMES, expected[row["scenario_id"]][row["arm"]][row["strategy"]]))
            recomputed = audit_record(row)
            if (row["expected"] != oracle or len(row["observed"]) != 75
                    or any(row[k] != v for k, v in recomputed.items())
                    or recomputed["status"] != "PASS"):
                raise SystemExit("protocol check failed: archive witness")
        sig = safety_signature(rows)
        signatures = summary.get("run_signatures", [])
        if len(signatures) < 2 or any(s != sig for s in signatures):
            raise SystemExit("protocol check failed: archive signatures")
        rebuilt = summarize(rows, signatures)
        rebuilt.update(python_version=summary["python_version"], sqlite_version=summary["sqlite_version"])
        if (summary != rebuilt or summary["failures"] or summary["decision"] != "PASS"
                or (results / "raw.jsonl").read_bytes() != raw_bytes(rows)
                or (results / "summary.json").read_bytes() != summary_bytes(rebuilt)):
            raise SystemExit("protocol check failed: archive summary")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--protocol-check", action="store_true")
    parser.add_argument("--out", type=Path, default=Path(__file__).with_name("results"))
    parser.add_argument("--runs", type=int, default=2)
    ns = parser.parse_args(argv)
    protocol_check()
    if ns.protocol_check:
        print("EXP-032 protocol OK")
        return 0
    records = run_all()
    signatures = [safety_signature(records)]
    for _ in range(1, ns.runs):
        signatures.append(safety_signature(run_all()))
    summary = summarize(records, signatures)
    summary.update(python_version=platform.python_version(), sqlite_version=sqlite3.sqlite_version)
    if ns.runs < 2:
        summary["decision"] = "INDETERMINATE"
    ns.out.mkdir(parents=True, exist_ok=True)
    (ns.out / "raw.jsonl").write_bytes(raw_bytes(records))
    (ns.out / "summary.json").write_bytes(summary_bytes(summary))
    print(f"wrote {len(records)} rows to {ns.out}; decision={summary['decision']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
