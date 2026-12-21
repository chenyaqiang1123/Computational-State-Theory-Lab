"""Build task witnesses and totals. Does not rerun the timing measurements."""

import csv
import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

from .records import ROOT, read
from .retention import BUDGETS, PLANS, RULES, evaluate, verdict


def summarize(traces):
    aggregate = Counter()
    pages = defaultdict(Counter)
    receipts = defaultdict(Counter)
    upper = Counter()
    cases = []
    for trace in traces:
        x = evaluate(trace)
        aggregate.update({f: x[f] for f in ("calls", "known", "targets")})
        aggregate.update(tasks=1, empty=int(not x["calls"]))
        upper.update(x["upper"])
        for field, row in x["pages"].items():
            pages[field].update(row)
        for field, row in x["receipts"].items():
            receipts[field].update(row)
        for b in BUDGETS:
            row = x["receipts"][f"{b}/guarded"]
            if row["tail_lost"] == 0 and row["hits"] > x["upper"][str(b)]:
                raise AssertionError("incompatible offline ceiling")
        case = {
            "task": trace.task,
            "calls": x["calls"],
            "known": x["known"],
            "targets": x["targets"],
            "upper": x["upper"]["8"],
        }
        for plan in PLANS:
            case.update(
                {plan + "_" + k: v for k, v in x["pages"]["32/" + plan].items()}
            )
        for rule in RULES:
            case.update(
                {rule + "_" + k: v for k, v in x["receipts"]["8/" + rule].items()}
            )
        cases.append(case)
    panel = {
        **aggregate,
        "unknown": aggregate["calls"] - aggregate["known"],
        "upper": upper,
        "pages": pages,
        "receipts": receipts,
        "more_evidence_tasks": sum(
            r["conditional_answered"] > r["prefix_answered"] for r in cases
        ),
    }
    panel["passed"] = verdict(panel)
    return panel, cases


def generate(source, out):
    groups = read(source)
    out.mkdir(parents=True, exist_ok=False)
    panels = {}
    rows = []
    for name, traces in groups.items():
        panel, cases = summarize(traces)
        panel["input_sha256"] = sha256(
            (source / f"{name}.jsonl").read_bytes()
        ).hexdigest()
        panels[name] = panel
        rows.extend({"model": name, **case} for case in cases)
    passed = {}
    for key in ("H18B", "H19B"):
        states = [p["passed"][key] for p in panels.values()]
        passed[key] = None if None in states else all(states)
    with (out / "tasks.csv").open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    report = {"passed": passed, "panels": panels}
    (out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    print(generate(ROOT / "inputs", Path(sys.argv[1]))["passed"])
