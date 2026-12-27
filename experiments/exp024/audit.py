"""Independent EXP-024 auditor; intentionally imports neither CST nor harness."""
from __future__ import annotations

import hashlib
import json

METRICS = ("rows","WP","WV","WVR","DP","DW","ESC_ns","blocked","MI","FR","hit")
LEASE_METRICS = ("restore_ok","rejected","revoked_delivered","lease_resurrected",
                 "effective_extension_ns","reaped","token_present_final",
                 "lease_valid_post_rollback","revocation_invisible_again")


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def audit_record(record):
    events = record["timeline"]
    publications = [e for e in events if e["op"] == "publish"]
    final_results = events[-1]["results_snapshot"]
    visible, revoked, expiry = record["visible_at_ns"], record["revoked_at_ns"], record["expires_ns"]
    inserted_events = [e for e in publications if e["inserted"]]
    rows = len(final_results)
    metrics = {
        "rows":rows, "WP":len(inserted_events) if revoked is not None else 0,
        "WV":sum(visible is not None and r["published_ns"] >= visible for r in final_results),
        "WVR":sum(visible is not None and e["effective_ns"] < visible <= e["peak_before"] for e in inserted_events),
        "DP":max(0,rows-1), "DW":sum(r["published_ns"] >= expiry for r in final_results),
        "ESC_ns":max(0,(visible or 0)-publications[0]["effective_ns"]) if visible is not None and publications else 0,
        "blocked":sum(e["outcome"] == "blocked" for e in publications),
        "MI":int(revoked is None and rows == 0), "FR":int(record["strategy"] == "Q3" and revoked is None and rows == 0),
        "hit":sum(e["outcome"] == "hit" for e in publications),
    }
    lease = dict.fromkeys(LEASE_METRICS, 0)
    rejected_after_expiry = False
    previous = record["issued_ns"]
    restore_unchanged, reap_valid = True, True
    for e in events:
        now = e["effective_ns"]
        if now < previous and e["lease_rows_before"] and record["issued_ns"] <= now < expiry:
            lease["effective_extension_ns"] += min(previous, expiry) - now
        previous = now
        if e["op"] == "restore":
            ok = e["outcome"] == "OK"
            lease["restore_ok" if ok else "rejected"] += 1
            restore_unchanged &= e["lease_rows_before"] == e["lease_rows_snapshot"]
            if not ok and now >= expiry: rejected_after_expiry = True
            if ok and rejected_after_expiry: lease["lease_resurrected"] += 1
            if ok and visible is not None and visible <= now: lease["revoked_delivered"] += 1
            if ok and e["after_rollback"]: lease["lease_valid_post_rollback"] = 1
        if e["op"] == "reap":
            lease["reaped"] += e["count"] or 0
            before, after = e["lease_rows_before"], e["lease_rows_snapshot"]
            removable = {r["token_role"] for r in before if r["issued_ns"] is None or r["expires_ns"] is None or r["expires_ns"] <= now}
            removed = {r["token_role"] for r in before} - {r["token_role"] for r in after}
            reap_valid &= removable == removed and (e["count"] or 0) == len(before)-len(after)
        if visible is not None and e["peak_before"] >= visible > now:
            lease["revocation_invisible_again"] = 1
    lease["token_present_final"] = int(bool(events[-1]["lease_rows_snapshot"]))
    backdated = sum(revoked is not None and r["published_ns"] < revoked for r in final_results)
    q3_unique = record["strategy"] != "Q3" or rows <= 1
    observed = metrics
    invariant_ok = restore_unchanged and reap_valid and q3_unique
    normalized = {"scenario_id":record["scenario_id"],"strategy":record["strategy"],
                  "timeline":events,"observed":observed,"lease_metrics":lease,"invariant_ok":invariant_ok}
    witness = hashlib.sha256(_canonical(normalized)).hexdigest()
    matched = observed == record["expected"] and lease == record.get("expected_lease_metrics", lease)
    return {"observed":observed,"lease_metrics":lease,"backdated":backdated,
            "invariants":{"restore_unchanged":restore_unchanged,"reap_valid":reap_valid,"q3_unique":q3_unique},
            "witness_sha256":witness,"status":"PASS" if matched and invariant_ok else "COUNTEREXAMPLE"}


def safety_signature(records):
    compact = [{"scenario_id":r["scenario_id"],"strategy":r["strategy"],"observed":r["observed"],
                "lease_metrics":r["lease_metrics"],"witness_sha256":r["witness_sha256"]} for r in records]
    return hashlib.sha256(_canonical(compact)).hexdigest()


def summarize(records, signatures=None):
    failures = []
    for r in records:
        for key, expected in r["expected"].items():
            if r["observed"].get(key) != expected:
                failures.append({"scenario_id":r["scenario_id"],"strategy":r["strategy"],"metric":key,
                                 "expected":expected,"observed":r["observed"].get(key)})
        for key, expected in r.get("expected_lease_metrics", {}).items():
            if r["lease_metrics"].get(key) != expected:
                failures.append({"scenario_id":r["scenario_id"],"strategy":r["strategy"],"metric":key,
                                 "expected":expected,"observed":r["lease_metrics"].get(key)})
        if not all(r["invariants"].values()): failures.append({"scenario_id":r["scenario_id"],"strategy":r["strategy"],"metric":"invariant"})
    signatures = signatures or []
    consistent = len(signatures) >= 2 and len(set(signatures)) == 1
    decision = "COUNTEREXAMPLE" if failures else ("PASS" if consistent else "INDETERMINATE")
    by = {(r["scenario_id"],r["strategy"]):r for r in records}
    return {"protocol_version":"EXP-024-v1","decision":decision,
        "decision_meaning":"PASS reproduces preregistered risks and is not a safety approval.",
        "S24_disproved":any(r["lease_metrics"]["revocation_invisible_again"] for r in records),
        "H24a":{"S04_Q3":by.get(("S04","Q3"),{}).get("observed"),"S09_Q3":by.get(("S09","Q3"),{}).get("observed")},
        "H24b":{"S04-M_Q3":by.get(("S04-M","Q3"),{}).get("observed"),"S10-M_Q1":by.get(("S10-M","Q1"),{}).get("observed")},
        "H24c":{"S07_Q3":by.get(("S07","Q3"),{}).get("observed"),"S08_Q0":by.get(("S08","Q0"),{}).get("observed")},
        "H24d":{"S02_Q1":by.get(("S02","Q1"),{}).get("observed"),"S09_Q1":by.get(("S09","Q1"),{}).get("observed")},
        "rows":[{"scenario_id":r["scenario_id"],"strategy":r["strategy"],"expected":r["expected"],
                 "observed":r["observed"],"lease_metrics":r["lease_metrics"],"status":r["status"]} for r in records],
        "failures":failures,"run_signatures":signatures,"runs_consistent":consistent}
