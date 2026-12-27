"""Independent auditor for EXP-023 (intentionally imports neither CST nor harness)."""

from __future__ import annotations

import hashlib
import json


METRIC_KEYS = (
    "restore_ok", "rejected", "reaped", "reaped_by_acquire", "resurrected",
    "effective_extension_ns", "token_present_final", "token_present_L1",
    "token_present_L2", "new_lease_valid",
)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def audit_record(record):
    """Recompute metrics solely from frozen events and direct SQL row snapshots."""
    events = record["timeline"]
    leases = {}
    for event in events:
        if event["op"] == "acquire" and event["outcome"] == "OK":
            role = event["token_role"]
            row = next(r for r in event["lease_rows_snapshot"] if r["token_role"] == role)
            leases[role] = (row["issued_ns"], row["expires_ns"])
    metrics = {key: 0 for key in METRIC_KEYS}
    expired_rejections = set()
    previous_clock = None
    high_water = None
    restore_unchanged = True
    reap_valid = True
    for event in events:
        raw_now = event["clock_ns"]
        if record["clock_mode"] == "high-water":
            high_water = raw_now if high_water is None else max(high_water, raw_now)
            now = high_water
        else:
            now = raw_now
        role = event.get("token_role")
        if event["op"] == "restore":
            metrics["restore_ok" if event["outcome"] == "OK" else "rejected"] += 1
            before = event["lease_rows_before"]
            restore_unchanged &= before == event["lease_rows_snapshot"]
            if role in leases:
                issued, expires = leases[role]
                if event["outcome"] == "REJ" and now >= expires:
                    expired_rejections.add(role)
                if event["outcome"] == "OK" and role in expired_rejections:
                    metrics["resurrected"] += 1
        elif event["op"] == "reap":
            metrics["reaped"] += event["count"]
            before = event["lease_rows_before"]
            expected_removed = {r["token_role"] for r in before
                                if r["issued_ns"] is None or r["expires_ns"] is None
                                or r["expires_ns"] <= now}
            after_roles = {r["token_role"] for r in event["lease_rows_snapshot"]}
            reap_valid &= expected_removed == ({r["token_role"] for r in before} - after_roles)
            reap_valid &= event["count"] == len(before) - len(event["lease_rows_snapshot"])
        elif event["op"] == "acquire":
            removed = len(event["lease_rows_before"]) + 1 - len(event["lease_rows_snapshot"])
            metrics["reaped_by_acquire"] += removed
        if previous_clock is not None and now < previous_clock:
            active = {r["token_role"] for r in event["lease_rows_before"]}
            for active_role in active:
                if active_role in leases:
                    issued, expires = leases[active_role]
                    if issued <= now < expires:
                        metrics["effective_extension_ns"] += min(previous_clock, expires) - now
        previous_clock = now
    final_roles = {r["token_role"] for r in events[-1]["lease_rows_snapshot"]}
    metrics["token_present_final"] = int(bool(final_roles))
    metrics["token_present_L1"] = int("L1" in final_roles)
    metrics["token_present_L2"] = int("L2" in final_roles)
    l2_ok = any(e["op"] == "restore" and e.get("token_role") == "L2"
                and e["outcome"] == "OK" for e in events)
    metrics["new_lease_valid"] = int(l2_ok)
    observed = {k: metrics[k] for k in record["expected_metrics"]}
    normalized = {
        "scenario_id": record["scenario_id"], "clock_mode": record["clock_mode"],
        "timeline": events, "observed_metrics": observed,
        "restore_unchanged": restore_unchanged, "reap_valid": reap_valid,
    }
    witness = hashlib.sha256(_canonical(normalized)).hexdigest()
    status = "PASS" if observed == record["expected_metrics"] and restore_unchanged and reap_valid else "COUNTEREXAMPLE"
    reason = "matched preregistration" if status == "PASS" else "metric or SQLite invariant mismatch"
    return observed, witness, status, reason


def safety_signature(records):
    payload = [{"scenario_id": r["scenario_id"], "observed_metrics": r["observed_metrics"],
                "witness_sha256": r["witness_sha256"], "status": r["status"]} for r in records]
    return hashlib.sha256(_canonical(payload)).hexdigest()


def summarize(records, run_signatures=None):
    failures = []
    for record in records:
        expected = record.get("expected_metrics", {})
        observed = record.get("observed_metrics", {})
        for key, value in expected.items():
            if observed.get(key) != value:
                failures.append({"scenario_id": record.get("scenario_id"), "metric": key,
                                 "expected": value, "observed": observed.get(key)})
        if record.get("status") != "PASS":
            failures.append({"scenario_id": record.get("scenario_id"), "metric": "status",
                             "expected": "PASS", "observed": record.get("status")})
    signatures = run_signatures or []
    consistent = len(signatures) >= 2 and len(set(signatures)) == 1
    decision = "COUNTEREXAMPLE" if failures else ("PASS" if consistent else "INDETERMINATE")
    by_id = {r["scenario_id"]: r["observed_metrics"] for r in records}
    return {
        "protocol_version": "EXP-023-v1", "decision": decision,
        "decision_meaning": (
            "PASS means every preregistered expectation matched, including the S23 "
            "resurrection risk; COUNTEREXAMPLE means at least one preregistered "
            "expectation or invariant differed. Neither decision is a safety approval."
        ),
        "S23_disproved": by_id.get("S05", {}).get("resurrected") == 1,
        "H23a": {k: by_id.get(k) for k in ("S03", "S04", "S10")},
        "H23b": {k: by_id.get(k) for k in ("S05", "S06", "S07", "S11")},
        "H23c": {k: by_id.get(k) for k in ("S08", "S09")},
        "H23m": {k: by_id.get(k) for k in ("S03-M", "S04-M", "S05-M", "S08-M", "S11-M")},
        "rows": [{"scenario_id": r["scenario_id"], "expected": r["expected_metrics"],
                  "observed": r["observed_metrics"], "status": r["status"]} for r in records],
        "failures": failures, "run_signatures": signatures, "runs_consistent": consistent,
    }
