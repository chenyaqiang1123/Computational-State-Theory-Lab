"""Replay the complete fixed grid from anonymous size and status observations."""

import csv
import json
import sys
from hashlib import sha256
from pathlib import Path

from . import rank, retention
from .source import ROOT, load


def write_rows(path, rows):
    with path.open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def generate(source, out):
    groups = load(source)
    out.mkdir(parents=True, exist_ok=False)
    windows, per_task = [], []
    result = {}
    for name, sessions in groups.items():
        turns = [t for s in sessions for t in s.turns]
        panel = {
            "tasks": len(sessions),
            "empty": sum(not s.turns for s in sessions),
            "calls": len(turns),
            "unknown": sum(t.status is None for t in turns),
            "input_sha256": sha256((source / f"{name}.jsonl").read_bytes()).hexdigest(),
        }
        result[name] = panel
        panel["rank"] = {}
        for slots in (16, 4, 64):
            stats, records = rank.replay(sessions, slots)
            panel["rank"][str(slots)] = stats
            if sum(stats[f] for f in ("warm", "calibration", "test", "tail")) != len(
                turns
            ):
                raise AssertionError("call accounting")
            for w, (count, points) in enumerate(records):
                for (b, p), row in points.items():
                    windows.append(
                        {
                            "model": name,
                            "slots": slots,
                            "window": w,
                            "calls": count,
                            "budget": b,
                            "price": p,
                            **row,
                        }
                    )
        shared, archive, rows = retention.run(sessions)
        for session, row in zip(sessions, rows, strict=True):
            per_task.append({"model": name, "task": session.task, **row})
        panel["shared"] = shared
        panel["archive"] = archive
        panel["passed"] = {
            **rank.verdict(panel["rank"]["16"]["grid"]["8/3"]),
            **retention.verdict(shared, archive),
        }
    passed = {}
    for key in ("H17a", "H17b", "H18", "H19"):
        states = [item["passed"][key] for item in result.values()]
        passed[key] = None if None in states else all(states)
    write_rows(out / "windows.csv", windows)
    write_rows(out / "tasks.csv", per_task)
    report = {"passed": passed, "panels": result}
    (out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    out = Path(sys.argv[1])
    print(generate(ROOT / "inputs", out)["passed"])
