"""Independent raw-table auditor for EXP-022.

This module deliberately does not import the harness or worker.  It derives
metrics and the three-state decision from archived database primitives.
"""

from __future__ import annotations

from collections import Counter, defaultdict

METRICS = ("WP", "WV", "DP", "FR", "MI", "ESC", "DW")
LIVENESS_MS = 5000.0


def audit_publication(record: dict) -> dict:
    raw = record["raw_tables"]
    results = raw["results"]
    revocations = raw["revocations"]
    fences = raw["fences"]
    receipts = raw["receipts"]
    effects = raw["ledger.effects"]
    publications = [(row[1], int(row[4])) for row in results]
    revoked = int(revocations[0][2])
    visible = int(revocations[0][3])
    counts = Counter(key for key, _ in publications)
    wp = sum(pub >= revoked for _, pub in publications)
    wv = sum(pub >= visible for _, pub in publications)
    dw = sum(revoked <= pub < visible for _, pub in publications)
    fence_ok = any(int(row[1]) >= 1 for row in fences)
    receipt_ok = any(row[1] == "CONFIRMED" for row in receipts)
    effect_ok = any(row[1] == "CONFIRMED" for row in effects)
    published_ns_ok = all(pub == int(record["publish_ns"]) for _, pub in publications)
    eligible = (record["strategy"] == "Q3" and record["publish_ns"] < visible
                and fence_ok and receipt_ok and effect_ok)
    expected = 1 if eligible else 0
    actual = len(publications) if record["strategy"] == "Q3" else 0
    metrics = {
        "WP": wp, "WV": wv,
        "DP": sum(max(0, count - 1) for count in counts.values()),
        "DW": dw,
        "ESC": max(0, visible - max((p for _, p in publications), default=visible)) if publications else 0,
        "FR": int(eligible and actual == 0),
        "MI": int(record["strategy"] == "Q3" and (actual != expected or not published_ns_ok)),
    }
    return metrics


def audit_record(record: dict) -> dict:
    derived = dict(record)
    if "raw_tables" in record:
        derived.update(audit_publication(record))
    if max(record.get("wait_ms", [0]) or [0]) > LIVENESS_MS:
        derived.update(status="INDETERMINATE", reason="WAIT_GT_5000_MS")
    return derived


def safety_signature(records: list[dict]) -> dict:
    grouped = defaultdict(lambda: {"rows": 0, "WV": 0, "DP": 0, "FR": 0, "MI": 0})
    for row in records:
        key = f"{row['arm']}:{row['strategy']}"
        grouped[key]["rows"] += len(row.get("raw_tables", {}).get("results", []))
        for metric in ("WV", "DP", "FR", "MI"):
            grouped[key][metric] += int(row.get(metric, 0))
    return dict(sorted(grouped.items()))


def summarize(records: list[dict], complete_count: int, run_signatures: list[dict] | None = None) -> dict:
    records = [audit_record(row) for row in records]
    totals = {m: sum(int(row.get(m, 0)) for row in records) for m in METRICS}
    by_strategy = {}
    for strategy in ("Q0", "Q2", "Q3", "lease"):
        subset = [r for r in records if r["strategy"] == strategy]
        by_strategy[strategy] = {m: sum(int(r.get(m, 0)) for r in subset) for m in METRICS}
        by_strategy[strategy]["inserted_rows"] = sum(len(r.get("raw_tables", {}).get("results", [])) for r in subset)
    q3 = [r for r in records if r["strategy"] == "Q3" and "raw_tables" in r]
    c = [r for r in q3 if r["cell"] == "C"]
    v = [r for r in q3 if r["cell"] == "V"]
    q3_atomic = bool(q3) and all(not any(r[m] for m in ("WV", "DP", "FR", "MI")) for r in q3)
    legal_publishes = bool(c) and all(len(r["raw_tables"]["results"]) == 1 for r in c)
    visible_rejects = bool(v) and all(len(r["raw_tables"]["results"]) == 0 for r in v)
    controls = (
        any(r["cell"] == "C" and r["strategy"] in ("Q0", "Q2") and r["DP"] > 0 for r in records)
        and any(r["cell"] == "V" and r["strategy"] == "Q2" and r["WV"] > 0 for r in records)
    )
    leases = [r for r in records if r["arm"] in ("M4", "M5")]
    h22b = bool(leases) and all(
        r.get("LR_pre") == (0 if r.get("baseline") else 1)
        and r.get("LR_post") == 0 and r.get("expired_restore_ok") == 0
        and r.get("old_token_restore_ok") == 0
        and (r["arm"] == "M5" or r.get("baseline") or r.get("preexpiry_restore_ok") == 1)
        for r in leases)
    uncertain = sum(r["status"] != "OK" for r in records)
    ratio = uncertain / len(records) if records else 1.0
    consistent = not run_signatures or all(s == run_signatures[0] for s in run_signatures[1:])
    checks = {
        "H22a": q3_atomic and legal_publishes and visible_rejects and controls,
        "H22b": h22b,
        "q3_legal_inserted": legal_publishes,
        "q3_visible_rejected": visible_rejects,
        "negative_controls": controls,
        "runs_consistent": consistent,
        "wait_le_5000_ms": all(max(r.get("wait_ms", [0]) or [0]) <= LIVENESS_MS for r in records),
        "indeterminate_le_5pct": ratio <= .05,
        "complete_matrix": len(records) == complete_count,
        "cleanup": all(r.get("cleanup_ok") and r.get("checkpoint_ok") and r.get("no_orphan") for r in records),
    }
    counterexample = not checks["H22a"] or not checks["H22b"]
    indeterminate = uncertain or not all(checks[k] for k in (
        "runs_consistent", "wait_le_5000_ms", "indeterminate_le_5pct", "complete_matrix", "cleanup"))
    decision = "COUNTEREXAMPLE" if counterexample else ("INDETERMINATE" if indeterminate else "PASS")
    waits = [x for r in records for x in r.get("wait_ms", [])]
    return {
        "protocol_version": 3, "trial_count": len(records), "decision": decision,
        "checks": checks, "totals": totals, "by_strategy": by_strategy,
        "q3_inserted_rows": by_strategy["Q3"]["inserted_rows"],
        "metric_oracle": "FR/MI apply to Q3 trials whose publish time precedes visible revocation; MI also detects unexpected visible-cell insertion",
        "indeterminate": uncertain, "indeterminate_ratio": ratio,
        "lock_error": sum(int(r["lock_error"]) for r in records),
        "wait_ms_upper_bound": {"min": min(waits, default=0), "max": max(waits, default=0)},
        "run_signatures": run_signatures or [safety_signature(records)],
        "reason_codes": sorted({str(r["reason"]) for r in records if r.get("reason")}),
    }
