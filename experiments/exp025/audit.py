"""Independent EXP-025 auditor; intentionally imports no experiment runtime."""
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
        "WVR":sum(visible is not None and e["auth_ns"] < visible <= e["peak_auth_before"] for e in inserted_events),
        "DP":max(0,rows-1), "DW":sum(r["published_ns"] >= expiry for r in final_results),
        "ESC_ns":max(0,(visible or 0)-publications[0]["auth_ns"]) if visible is not None and publications else 0,
        "blocked":sum(e["outcome"] == "blocked" for e in publications),
        "MI":int(revoked is None and rows == 0), "FR":int(record["strategy"] == "Q3" and revoked is None and rows == 0),
        "hit":sum(e["outcome"] == "hit" for e in publications),
    }
    lease = dict.fromkeys(LEASE_METRICS, 0)
    rejected_after_expiry = False
    previous = record["issued_ns"]
    restore_unchanged, reap_valid = True, True
    for e in events:
        now = e["lease_ns"]
        if now < previous and e["lease_rows_before"] and record["issued_ns"] <= now < expiry:
            lease["effective_extension_ns"] += min(previous, expiry) - now
        previous = now
        if e["op"] == "restore":
            ok = e["outcome"] == "OK"
            lease["restore_ok" if ok else "rejected"] += 1
            restore_unchanged &= e["lease_rows_before"] == e["lease_rows_snapshot"]
            if not ok and now >= expiry: rejected_after_expiry = True
            if ok and rejected_after_expiry: lease["lease_resurrected"] += 1
            if ok and visible is not None and visible <= e["auth_ns"]: lease["revoked_delivered"] += 1
            if ok and e["after_rollback"]: lease["lease_valid_post_rollback"] = 1
        if e["op"] == "reap":
            lease["reaped"] += e["count"] or 0
            before, after = e["lease_rows_before"], e["lease_rows_snapshot"]
            removable = {r["token_role"] for r in before if r["issued_ns"] is None or r["expires_ns"] is None or r["expires_ns"] <= now}
            removed = {r["token_role"] for r in before} - {r["token_role"] for r in after}
            reap_valid &= removable == removed and (e["count"] or 0) == len(before)-len(after)
        if visible is not None and e["peak_auth_before"] >= visible > e["auth_ns"]:
            lease["revocation_invisible_again"] = 1
    lease["token_present_final"] = int(bool(events[-1]["lease_rows_snapshot"]))
    backdated = sum(revoked is not None and r["published_ns"] < revoked for r in final_results)
    q3_unique = record["strategy"] != "Q3" or rows <= 1
    costs = {"auth_obs_push_ns":max(e["auth_ns"]-e["raw_ns"] for e in events),
             "lease_obs_push_ns":max(e["lease_ns"]-e["raw_ns"] for e in events),
             "pre_issuance_ok":sum(e["op"]=="restore" and e["outcome"]=="OK" and e["raw_ns"] < record["issued_ns"] for e in events)}
    observed = {**metrics, **lease, **costs}
    layer_auth = not any((metrics["WVR"], lease["revocation_invisible_again"])) or "A" not in record["arm"]
    layer_lease = not any((lease["effective_extension_ns"], lease["lease_resurrected"])) or "L" not in record["arm"]
    invariant_ok = restore_unchanged and reap_valid and q3_unique and layer_auth and layer_lease
    normalized = {"scenario_id":record["scenario_id"],"strategy":record["strategy"],
                  "arm":record["arm"],"timeline":events,"observed":observed,"invariant_ok":invariant_ok}
    witness = hashlib.sha256(_canonical(normalized)).hexdigest()
    matched = observed == record["expected"]
    return {"observed":observed,"lease_metrics":lease,"backdated":backdated,
            "cost_metrics":costs,"invariants":{"restore_unchanged":restore_unchanged,"reap_valid":reap_valid,"q3_unique":q3_unique,"authority_layer":layer_auth,"lease_layer":layer_lease},
            "witness_sha256":witness,"status":"PASS" if matched and invariant_ok else "COUNTEREXAMPLE"}


def safety_signature(records):
    compact = [{"scenario_id":r["scenario_id"],"arm":r["arm"],"strategy":r["strategy"],"observed":r["observed"],"witness_sha256":r["witness_sha256"]} for r in records]
    return hashlib.sha256(_canonical(compact)).hexdigest()


def summarize(records, signatures=None):
    failures = []
    for r in records:
        for key, expected in r["expected"].items():
            if r["observed"].get(key) != expected:
                failures.append({"scenario_id":r["scenario_id"],"arm":r["arm"],"strategy":r["strategy"],"metric":key,
                                 "expected":expected,"observed":r["observed"].get(key)})
        if not all(r["invariants"].values()): failures.append({"scenario_id":r["scenario_id"],"arm":r["arm"],"strategy":r["strategy"],"metric":"invariant"})
    signatures = signatures or []
    consistent = len(signatures) >= 2 and len(set(signatures)) == 1
    decision = "COUNTEREXAMPLE" if failures else ("PASS" if consistent else "INDETERMINATE")
    by_arm={arm:[r for r in records if r["arm"]==arm] for arm in ("N","A","L","AL")}
    decomposition={arm:{"WVR":sum(r["observed"]["WVR"] for r in rows),"lease_resurrected":sum(r["observed"]["lease_resurrected"] for r in rows),"effective_extension_ns":sum(r["observed"]["effective_extension_ns"] for r in rows)} for arm,rows in by_arm.items()}
    keyed={(r["scenario_id"],r["arm"],r["strategy"]):r for r in records}
    def clean(arms): return not any(f["arm"] in arms for f in failures)
    def values(row, names): return tuple(row["observed"][name] for name in names)
    lease_compare=("effective_extension_ns","lease_resurrected","restore_ok","rejected","reaped","token_present_final","lease_valid_post_rollback")
    h25a = clean({"A"}) and all(r["observed"]["WVR"] == 0 and r["observed"]["revocation_invisible_again"] == 0 and
        values(r, lease_compare) == values(keyed[(r["scenario_id"],"N",r["strategy"])], lease_compare) for r in by_arm["A"])
    h25b = clean({"L"}) and all(r["observed"]["effective_extension_ns"] == 0 and r["observed"]["lease_resurrected"] == 0 and
        r["observed"]["revocation_invisible_again"] == keyed[(r["scenario_id"],"N",r["strategy"])]["observed"]["revocation_invisible_again"] for r in by_arm["L"])
    h25c = clean({"AL"}) and all(not any(r["observed"][k] for k in ("WVR","revocation_invisible_again","effective_extension_ns","lease_resurrected")) for r in by_arm["AL"])
    base=("rows","WP","WV","WVR","DP","DW","ESC_ns","blocked","MI","FR","hit") + LEASE_METRICS + ("auth_obs_push_ns","lease_obs_push_ns","pre_issuance_ok")
    no_steps=all(len({values(keyed[(sid,arm,q)],base) for arm in ("N","A","L","AL")}) == 1 for sid in ("C01","C02","C03") for q in ("Q0","Q1","Q2","Q3"))
    h25d = clean({"N","A","L","AL"}) and no_steps
    costs={arm:{"auth_obs_push_cells":sum(r["observed"]["auth_obs_push_ns"]>0 for r in rows),
                "lease_obs_push_cells":sum(r["observed"]["lease_obs_push_ns"]>0 for r in rows),
                "pre_issuance_ok":sum(r["observed"]["pre_issuance_ok"] for r in rows),
                "max_auth_obs_push_ns":max(r["observed"]["auth_obs_push_ns"] for r in rows),
                "max_lease_obs_push_ns":max(r["observed"]["lease_obs_push_ns"] for r in rows)} for arm,rows in by_arm.items()}
    return {"protocol_version":"EXP-025-v1","decision":decision,
        "decision_meaning":"PASS only reproduces the preregistered mitigation decomposition; it is not a safety approval.",
        "H25a":"支持" if h25a else "反例","H25b":"支持" if h25b else "反例",
        "H25c":"支持" if h25c else "反例","H25d":"支持" if h25d else "反例",
        "S25_decomposition":decomposition,"S25_costs":costs,
        "rows":[{"scenario_id":r["scenario_id"],"arm":r["arm"],"strategy":r["strategy"],"expected":r["expected"],"observed":r["observed"],"status":r["status"]} for r in records],
        "failures":failures,"run_signatures":signatures,"runs_consistent":consistent}
