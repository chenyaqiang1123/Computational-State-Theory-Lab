"""Independent EXP-027 auditor; intentionally imports no CST or harness code."""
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
    restore_unchanged, reap_valid, peak_recompute = True, True, True
    running_peak = record["issued_ns"]
    for e in events:
        peak_recompute &= e["peak_auth_before"] == running_peak
        running_peak = max(running_peak, e["auth_ns"])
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
    restart_count = sum(1 for action in record["actions"] if action[0] in ("restart","crash_before_persist"))
    persistence={"persist_writes":record["persistence"]["persist_writes"],
                 "persist_lost":sum(e.get("persist_lost",0) for e in events),
                 "loaded_ok":record["persistence"]["loaded_ok"]}
    observed = {**metrics, **lease, **costs, "restart_count":restart_count, **persistence}
    layer_auth = not any((metrics["WVR"], lease["revocation_invisible_again"])) or "A" not in record["arm"] or restart_count > 0
    layer_lease = not any((lease["effective_extension_ns"], lease["lease_resurrected"])) or "L" not in record["arm"] or restart_count > 0
    invariant_ok = restore_unchanged and reap_valid and q3_unique and layer_auth and layer_lease and peak_recompute
    normalized = {"scenario_id":record["scenario_id"],"strategy":record["strategy"],
                  "arm":record["arm"],"timeline":events,"observed":observed,"invariant_ok":invariant_ok}
    witness = hashlib.sha256(_canonical(normalized)).hexdigest()
    matched = observed == record["expected"]
    return {"observed":observed,"lease_metrics":lease,"backdated":backdated,
            "cost_metrics":costs,"invariants":{"restore_unchanged":restore_unchanged,"reap_valid":reap_valid,"q3_unique":q3_unique,"authority_layer":layer_auth,"lease_layer":layer_lease,"peak_recompute":peak_recompute},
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
    by_arm={arm:[r for r in records if r["arm"]==arm] for arm in ("N","M","D","W")}
    decomposition={arm:{"WVR":sum(r["observed"]["WVR"] for r in rows),"lease_resurrected":sum(r["observed"]["lease_resurrected"] for r in rows),"effective_extension_ns":sum(r["observed"]["effective_extension_ns"] for r in rows)} for arm,rows in by_arm.items()}
    keyed={(r["scenario_id"],r["arm"],r["strategy"]):r for r in records}
    base=METRICS + LEASE_METRICS + ("auth_obs_push_ns","lease_obs_push_ns","pre_issuance_ok")
    def values(row): return tuple(row["observed"][name] for name in base)
    complete=len(records)==80 and len(keyed)==80
    branch=lambda sids: complete and not any(f["scenario_id"] in sids for f in failures)
    h26a=branch({"R01","R03"}) and all(keyed[("R01","M",q)]["observed"]["WVR"]==0 and keyed[("R02","M",q)]["observed"]["WVR"]==1 for q in ("Q0","Q1","Q2","Q3"))
    h26b=branch({"R02","R03","R04"}) and all(keyed[(sid,"D",q)]["observed"]["WVR"]==0 and keyed[(sid,"D",q)]["observed"]["loaded_ok"]==1 for sid in ("R02","R03","R04") for q in ("Q0","Q1","Q2","Q3"))
    h26c=branch({"R02","R03","R04"}) and all(keyed[("R04","W",q)]["observed"]["WVR"]==1 and keyed[("R04","W",q)]["observed"]["persist_lost"]==1 for q in ("Q0","Q1","Q2","Q3"))
    h26d=branch({"R05"}) and all(len({values(keyed[("R05",arm,q)]) for arm in ("N","M","D","W")})==1 for q in ("Q0","Q1","Q2","Q3"))
    costs={arm:{"auth_obs_push_cells":sum(r["observed"]["auth_obs_push_ns"]>0 for r in rows),
                "lease_obs_push_cells":sum(r["observed"]["lease_obs_push_ns"]>0 for r in rows),
                "pre_issuance_ok":sum(r["observed"]["pre_issuance_ok"] for r in rows),
                "max_auth_obs_push_ns":max(r["observed"]["auth_obs_push_ns"] for r in rows),
                "max_lease_obs_push_ns":max(r["observed"]["lease_obs_push_ns"] for r in rows)} for arm,rows in by_arm.items()}
    state=lambda ok: ("未决" if not consistent else ("支持" if ok else "反例"))
    return {"protocol_version":"EXP-027-v1","decision":decision,
        "decision_meaning":"PASS only reproduces the preregistered restart persistence boundary; it is not a safety approval or persistent fix.",
        "H28a":state(h26a),"H28b":state(h26b),"H28c":state(h26c),"H28d":state(h26d),
        "S27_decomposition":decomposition,"S27_costs":costs,"cell_count":len(records),
        "rows":[{"scenario_id":r["scenario_id"],"arm":r["arm"],"strategy":r["strategy"],"expected":r["expected"],"observed":r["observed"],"status":r["status"]} for r in records],
        "failures":failures,"run_signatures":signatures,"runs_consistent":consistent}
