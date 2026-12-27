"""Generate the archived EXP-021 results deterministically."""

from __future__ import annotations

import json
from pathlib import Path

from .harness import run_all, summarize


def raw_bytes(records: list[dict[str, object]]) -> bytes:
    return b"".join(
        (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode()
        for record in records
    )


def summary_bytes(summary: dict[str, object]) -> bytes:
    return (json.dumps(summary, indent=2, sort_keys=True) + "\n").encode()


def build() -> tuple[bytes, bytes]:
    first = run_all()
    second = run_all()
    summary = summarize(first)
    deterministic = first == second
    summary["deterministic_two_runs"] = deterministic
    if not deterministic:
        summary["decision"] = "INDETERMINATE"
    return raw_bytes(first), summary_bytes(summary)


def write_results(directory: Path | None = None) -> tuple[Path, Path]:
    output = directory or Path(__file__).with_name("results")
    output.mkdir(parents=True, exist_ok=True)
    raw_path = output / "raw.jsonl"
    summary_path = output / "summary.json"
    raw, summary = build()
    raw_path.write_bytes(raw)
    summary_path.write_bytes(summary)
    return raw_path, summary_path


if __name__ == "__main__":
    raw_path, summary_path = write_results()
    print(f"wrote {raw_path}")
    print(f"wrote {summary_path}")

