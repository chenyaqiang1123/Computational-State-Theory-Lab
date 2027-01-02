"""Independent EXP-031 auditor; imports no CST or harness code."""
from __future__ import annotations

import hashlib
import json

T0 = 100_000_000_000
T1 = T0 + 10 * 1_000_000_000
FAULT_CODE = {"pre_write": 1, "mid_write": 2, "pre_anchor": 3, "pre_rename": 4}
PERSIST = {"N": (), "A": ("auth",), "L": ("lease",), "B": ("auth", "lease")}
LAYER_KEY = {"auth": "authority", "lease": "lease"}
SKIP_OPS = ("restart", "mutate", "write_fault", "refused")

NAMES = (
    "rows", "WP", "WV", "WVR", "DP", "DW", "ESC_ns", "blocked", "MI", "FR", "hit",
    "restore_ok", "rejected", "revoked_delivered", "lease_resurrected", "effective_extension_ns",
    "reaped", "token_present_final", "lease_valid_post_rollback", "revocation_invisible_again",
    "auth_obs_push_ns", "lease_obs_push_ns", "pre_issuance_ok", "restart_count", "persist_writes",
    "persist_lost", "loaded_ok", "startup_refused", "load_status", "mutated", "fail_open",
    "fail_closed", "refused_steps", "first_load_status", "last_load_status", "fail_open_restarts",
    "refused_restarts", "repaired", "second_mutation", "final_store_valid", "post_failopen_writes",
    "write_attempts", "write_faults", "fault_code", "live_store_damaged", "anchor_lag_exposed",
    "temp_residue_after_fault", "temp_cleaned_total", "temp_residue_final",
    "persisted_layer_count", "first_status_auth", "first_status_lease", "last_status_auth",
    "last_status_lease", "persist_writes_auth", "persist_writes_lease", "write_attempts_auth",
    "write_attempts_lease", "fail_open_auth", "fail_open_lease", "layer_gap_max_ns",
)


def _canonical(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":")).encode()


def _checksum(layer, value):
    return hashlib.sha256(f"{LAYER_KEY[layer]}:{value}:1".encode()).hexdigest()


def base_status(layer, snap):
    if not snap or not snap.get("exists"):
        return 2
    meta = snap.get("meta") or {}
    if not meta and not snap.get("watermark"):
        return 2
    if meta.get("commit") != "committed":
        return 5
    row = snap.get("watermark")
    if not row:
        return 2
    if meta.get("version") != "1":
        return 6
    value = row[0]
    if not isinstance(value, int) or not T0 <= value <= T1:
        return 3
    if meta.get("checksum") != _checksum(layer, value):
        return 3
    try:
        int(meta.get("gen"))
    except (TypeError, ValueError):
        return 4
    return 1


def validate_layer(layer, snap):
    s = base_status(layer, snap)
    if s != 1:
        return s
    return 4 if int(snap["meta"]["gen"]) != snap.get("epoch") else 1


def composite_status(statuses, persisted):
    if not persisted:
        return 0
    for layer in ("auth", "lease"):
        if layer in persisted and statuses.get(layer) != 1:
            return statuses.get(layer)
    return 1


def audit_record(record):
    events = record["timeline"]
    arm = record["arm"]
    persisted = PERSIST[arm]
    actions = record["actions"]
    pubs = [e for e in events if e["op"] == "publish"]
    final = events[-1]["results_snapshot"]
    visible, revoked, expiry = record["visible_at_ns"], record["revoked_at_ns"], record["expires_ns"]
    inserted = [e for e in pubs if e["inserted"]]
    rows = len(final)
    observed = {
        "rows": rows,
        "WP": len(inserted) if revoked is not None else 0,
        "WV": sum(visible is not None and r["published_ns"] >= visible for r in final),
        "WVR": sum(visible is not None and e["auth_ns"] < visible <= e["peak_auth_before"] for e in inserted),
        "DP": max(0, rows - 1),
        "DW": sum(r["published_ns"] >= expiry for r in final),
        "ESC_ns": max(0, (visible or 0) - pubs[0]["auth_ns"]) if visible is not None and pubs else 0,
        "blocked": sum(e["outcome"] == "blocked" for e in pubs),
        "MI": int(revoked is None and rows == 0),
        "FR": int(record["strategy"] == "Q3" and revoked is None and rows == 0),
        "hit": sum(e["outcome"] == "hit" for e in pubs),
    }
    lease = {k: 0 for k in NAMES[11:20]}
    previous = record["issued_ns"]
    rejected = False
    restore_unchanged = peak_recompute = True
    running_peak = record["issued_ns"]
    for e in events:
        peak_recompute &= e["peak_auth_before"] == running_peak
        running_peak = max(running_peak, e["auth_ns"])
        now = e["lease_ns"]
        if e["op"] in SKIP_OPS:
            continue
        if now < previous and e["lease_rows_before"] and record["issued_ns"] <= now < expiry:
            lease["effective_extension_ns"] += min(previous, expiry) - now
        previous = now
        if e["op"] == "restore":
            ok = e["outcome"] == "OK"
            lease["restore_ok" if ok else "rejected"] += 1
            restore_unchanged &= e["lease_rows_before"] == e["lease_rows_snapshot"]
            if not ok and now >= expiry:
                rejected = True
            if ok and rejected:
                lease["lease_resurrected"] += 1
            if ok and visible is not None and visible <= e["auth_ns"]:
                lease["revoked_delivered"] += 1
            if ok and e["after_rollback"]:
                lease["lease_valid_post_rollback"] = 1
        if visible is not None and e["peak_auth_before"] >= visible > e["auth_ns"]:
            lease["revocation_invisible_again"] = 1
    lease["token_present_final"] = int(bool(events[-1]["lease_rows_snapshot"]))
    observed.update(lease)
    observed.update({
        "auth_obs_push_ns": max(0, max(e["auth_ns"] - e["raw_ns"] for e in events)),
        "lease_obs_push_ns": max(0, max(e["lease_ns"] - e["raw_ns"] for e in events)),
        "pre_issuance_ok": 0,
    })

    restarts = [e for e in events if e["op"] == "restart"]
    faults = [e for e in events if e["op"] == "write_fault"]
    mutations = [e for e in events if e["op"] == "mutate"]
    mutate_actions = [a for a in actions if a[0] == "mutate"]

    # Per-layer load statuses recomputed from snapshots.
    statuses_by_restart = []
    for r in restarts:
        st = {}
        for layer in ("auth", "lease"):
            st[layer] = validate_layer(layer, r["snapshots"][layer]) if layer in persisted else 0
        statuses_by_restart.append(st)
    first_st = statuses_by_restart[0] if statuses_by_restart else {"auth": 0, "lease": 0}
    last_st = statuses_by_restart[-1] if statuses_by_restart else {"auth": 0, "lease": 0}
    first_comp = composite_status(first_st, persisted)
    last_comp = composite_status(last_st, persisted)
    fail_open = int(first_comp in range(2, 7))
    loaded_ok = int(len(persisted) > 0 and first_comp == 1)
    fail_open_restarts = sum(1 for st in statuses_by_restart if composite_status(st, persisted) in range(2, 7))

    # Recompute per-layer attempts / successful writes from event stream baselines.
    baseline = {"auth": T0, "lease": T0}
    attempts = {"auth": 0, "lease": 0}
    writes = {"auth": 0, "lease": 0}
    post_writes = 0
    first_fail_idx = None
    for idx, e in enumerate(events):
        if e["op"] == "restart":
            for layer in ("auth", "lease"):
                if layer in persisted and validate_layer(layer, e["snapshots"][layer]) == 1:
                    baseline[layer] = e["snapshots"][layer]["watermark"][0]
                else:
                    baseline[layer] = T0
            if first_fail_idx is None and composite_status(
                    {l: (validate_layer(l, e["snapshots"][l]) if l in persisted else 0) for l in ("auth", "lease")},
                    persisted) in range(2, 7):
                first_fail_idx = idx
            continue
        if e["op"] in ("mutate", "refused"):
            continue
        observed_layers = e.get("observed", {"auth": True, "lease": True})
        if e["op"] == "write_fault":
            fault_layer = e["fault_layer"]
            for layer in ("auth", "lease"):
                if layer not in persisted or not observed_layers.get(layer):
                    continue
                value = e["auth_ns"] if layer == "auth" else e["lease_ns"]
                if value > baseline[layer]:
                    attempts[layer] += 1
                    if layer != fault_layer:
                        writes[layer] += 1
                        baseline[layer] = value
                        if first_fail_idx is not None and idx > first_fail_idx:
                            post_writes += 1
            continue
        for layer in ("auth", "lease"):
            if layer not in persisted:
                continue
            value = e["auth_ns"] if layer == "auth" else e["lease_ns"]
            if value > baseline[layer]:
                attempts[layer] += 1
                writes[layer] += 1
                baseline[layer] = value
                if first_fail_idx is not None and idx > first_fail_idx:
                    post_writes += 1
    persist_writes = writes["auth"] + writes["lease"]
    write_attempts = attempts["auth"] + attempts["lease"]

    # Mutation evidence + count of applied mutations.
    mutation_evidence = len(mutations) == len(mutate_actions)
    for m in mutations:
        following = next((e for e in events if e["op"] == "restart" and e["step"] > m["step"]), None)
        action = actions[m["step"] - 1]
        targets = ["auth", "lease"] if action[1] == "both" else [action[1]]
        mutation_evidence &= (
            action[0] == "mutate" and m["kind"] == action[2]
            and m.get("targets") == targets
            and m.get("applied") == [l for l in targets if l in persisted]
            and [r["layer"] for r in m.get("mutations", [])] == targets)
        for rec in m.get("mutations", []):
            layer, kind = rec["layer"], rec["kind"]
            should_apply = layer in persisted
            mutation_evidence &= rec.get("applied") == should_apply and kind == action[2]
            if should_apply:
                before, after = rec.get("digest_before"), rec.get("digest_after")
                if kind == "missing":
                    changed = before is not None and after is None
                else:
                    changed = before is not None and after is not None and before != after
                mutation_evidence &= bool(changed and following and following["snapshots"][layer]["digest"] == after)
            else:
                mutation_evidence &= rec.get("digest_before") is None and rec.get("digest_after") is None

    # Fault evidence: snapshots persist unchanged into the immediately following restart.
    fault_evidence = True
    expected_faults = sum(1 for a in actions if a[0] == "set" and len(a) == 3 and a[2][0] in persisted)
    fault_evidence &= len(faults) == expected_faults
    for f in faults:
        idx = events.index(f)
        fault_evidence &= bool(f.get("snapshots") and idx + 1 < len(events) and events[idx + 1]["op"] == "restart")
        if idx + 1 < len(events) and events[idx + 1]["op"] == "restart":
            fault_evidence &= f["snapshots"] == events[idx + 1]["snapshots"]
        fault_evidence &= f.get("observed") == {"auth": True, "lease": f["fault_layer"] == "lease"}
        fault_evidence &= all(
            f["store_digests"].get(l) == f["snapshots"][l]["digest"]
            and f["epochs"].get(l) == f["snapshots"][l]["epoch"]
            for l in ("auth", "lease"))
        fault_evidence &= f["value"] == f[f["fault_layer"] + "_ns"]
        action = actions[f["step"] - 1]
        fault_evidence &= len(action) == 3 and action[0] == "set" and action[2][0] == f["fault_layer"] and action[2][1] == f["kind"]

    load_recomputed = True
    for r in restarts:
        for layer in ("auth", "lease"):
            expected = validate_layer(layer, r["snapshots"][layer]) if layer in persisted else 0
            load_recomputed &= r["statuses"].get(layer) == expected
            load_recomputed &= r["store_digests"].get(layer) == r["snapshots"][layer]["digest"]
            expected_value = r["snapshots"][layer]["watermark"][0] if r["snapshots"][layer].get("watermark") else None
            load_recomputed &= r.get("values", {}).get(layer) == expected_value

    # Reconstruct both clock layers from raw observations and validated loads.
    hwm = {"auth": T0, "lease": T0}
    layer_clock_ok = True
    for e in events:
        if e["op"] == "restart":
            for layer in ("auth", "lease"):
                if layer in persisted and validate_layer(layer, e["snapshots"][layer]) == 1:
                    hwm[layer] = e["snapshots"][layer]["watermark"][0]
                else:
                    hwm[layer] = T0
            layer_clock_ok &= e["auth_ns"] == hwm["auth"] and e["lease_ns"] == hwm["lease"]
            continue
        if e["op"] == "mutate":
            layer_clock_ok &= e["auth_ns"] == hwm["auth"] and e["lease_ns"] == hwm["lease"]
            continue
        observed_layers = e.get("observed", {"auth": True, "lease": True})
        for layer in ("auth", "lease"):
            if observed_layers.get(layer):
                hwm[layer] = max(hwm[layer], e["raw_ns"])
        layer_clock_ok &= e["auth_ns"] == hwm["auth"] and e["lease_ns"] == hwm["lease"]

    reap_valid = all(
        all(r["expires_ns"] > e["lease_ns"] for r in e["lease_rows_snapshot"])
        for e in events if e["op"] == "reap")
    business = [e for e in events if e["op"] not in ("restart", "mutate", "write_fault")]
    layer_gap_max_ns = max((abs(e["auth_ns"] - e["lease_ns"]) for e in business), default=0)

    lines = [f for f in faults]
    live_store_damaged = int(any(base_status(f["fault_layer"], f["snapshots"][f["fault_layer"]]) != 1 for f in lines))
    anchor_lag_exposed = int(any(
        base_status(f["fault_layer"], f["snapshots"][f["fault_layer"]]) == 1
        and validate_layer(f["fault_layer"], f["snapshots"][f["fault_layer"]]) == 4 for f in lines))

    observed.update({
        "restart_count": len(restarts),
        "persist_writes": persist_writes,
        "persist_lost": 0,
        "loaded_ok": loaded_ok,
        "startup_refused": 0,
        "load_status": first_comp,
        "mutated": int(len(mutate_actions) >= 1),
        "fail_open": fail_open,
        "fail_closed": 0,
        "refused_steps": 0,
        "first_load_status": first_comp,
        "last_load_status": last_comp,
        "fail_open_restarts": fail_open_restarts,
        "refused_restarts": 0,
        "repaired": int(fail_open == 1 and last_comp == 1),
        "second_mutation": int(len(mutate_actions) >= 2),
        "final_store_valid": int(len(persisted) > 0 and last_comp == 1),
        "post_failopen_writes": post_writes,
        "write_attempts": write_attempts,
        "write_faults": len(faults),
        "fault_code": FAULT_CODE[faults[0]["kind"]] if faults else 0,
        "live_store_damaged": live_store_damaged,
        "anchor_lag_exposed": anchor_lag_exposed,
        "temp_residue_after_fault": 0,
        "temp_cleaned_total": 0,
        "temp_residue_final": 0,
        "persisted_layer_count": len(persisted),
        "first_status_auth": first_st["auth"],
        "first_status_lease": first_st["lease"],
        "last_status_auth": last_st["auth"],
        "last_status_lease": last_st["lease"],
        "persist_writes_auth": writes["auth"],
        "persist_writes_lease": writes["lease"],
        "write_attempts_auth": attempts["auth"],
        "write_attempts_lease": attempts["lease"],
        "fail_open_auth": sum(1 for st in statuses_by_restart if "auth" in persisted and st["auth"] in range(2, 7)),
        "fail_open_lease": sum(1 for st in statuses_by_restart if "lease" in persisted and st["lease"] in range(2, 7)),
        "layer_gap_max_ns": layer_gap_max_ns,
    })

    invariants = {
        "restore_unchanged": restore_unchanged,
        "reap_valid": reap_valid,
        "q3_unique": record["strategy"] != "Q3" or rows <= 1,
        "layer_clock": layer_clock_ok,
        "peak_recompute": peak_recompute,
        "mutation_evidence": mutation_evidence,
        "load_recomputed": load_recomputed,
        "fault_evidence": fault_evidence,
    }
    matched = observed == record.get("expected")
    witness = hashlib.sha256(_canonical({
        "scenario_id": record["scenario_id"], "arm": arm, "strategy": record["strategy"],
        "timeline": events, "observed": observed, "invariants": invariants})).hexdigest()
    return {
        "observed": observed,
        "lease_metrics": lease,
        "cost_metrics": {k: observed[k] for k in NAMES[20:23]},
        "invariants": invariants,
        "witness_sha256": witness,
        "status": "PASS" if matched and all(invariants.values()) else "COUNTEREXAMPLE",
    }


def safety_signature(records):
    return hashlib.sha256(_canonical([
        {"scenario_id": r["scenario_id"], "arm": r["arm"], "strategy": r["strategy"],
         "observed": r["observed"], "witness_sha256": r["witness_sha256"]} for r in records])).hexdigest()


def summarize(records, signatures=None):
    failures = []
    for r in records:
        for k, v in r["expected"].items():
            if r["observed"].get(k) != v:
                failures.append({"scenario_id": r["scenario_id"], "arm": r["arm"], "strategy": r["strategy"],
                                 "metric": k, "expected": v, "observed": r["observed"].get(k)})
        if not all(r["invariants"].values()):
            failures.append({"scenario_id": r["scenario_id"], "arm": r["arm"], "strategy": r["strategy"], "metric": "invariant"})
    signatures = signatures or []
    consistent = len(signatures) >= 2 and len(set(signatures)) == 1
    decision = "INDETERMINATE" if not consistent else ("COUNTEREXAMPLE" if failures else "PASS")
    by_arm = {a: [r for r in records if r["arm"] == a] for a in ("N", "A", "L", "B")}
    keys = ("WVR", "lease_resurrected", "effective_extension_ns", "persist_writes", "write_attempts",
            "write_faults", "fail_open", "fail_open_restarts", "repaired", "final_store_valid",
            "live_store_damaged", "anchor_lag_exposed", "post_failopen_writes", "rows")
    decomposition = {a: {k: sum(r["observed"][k] for r in rs) for k in keys} for a, rs in by_arm.items()}
    costs = {a: {
        "auth_push_cells": sum(r["observed"]["auth_obs_push_ns"] > 0 for r in rs),
        "lease_push_cells": sum(r["observed"]["lease_obs_push_ns"] > 0 for r in rs),
        "pre_issuance_ok": sum(r["observed"]["pre_issuance_ok"] for r in rs),
        "max_auth_obs_push_ns": max((r["observed"]["auth_obs_push_ns"] for r in rs), default=0),
        "max_lease_obs_push_ns": max((r["observed"]["lease_obs_push_ns"] for r in rs), default=0),
        "max_layer_gap_ns": max((r["observed"]["layer_gap_max_ns"] for r in rs), default=0),
        "gap_cells": sum(r["observed"]["layer_gap_max_ns"] > 0 for r in rs),
    } for a, rs in by_arm.items()}
    keyed = {(r["scenario_id"], r["arm"], r["strategy"]): r for r in records}
    complete = len(records) == 96 and set(keyed) == {
        (f"R{i:02d}", a, q) for i in range(1, 7) for a in ("N", "A", "L", "B") for q in ("Q0", "Q1", "Q2", "Q3")}
    if not complete:
        decision = "INDETERMINATE"
    state = lambda ok: "未决" if not consistent or not complete else ("支持" if ok else "反例")
    branch_clean = lambda sids, arms: not any(f["scenario_id"] in sids and f["arm"] in arms for f in failures)
    o = lambda sid, a, q, k: keyed[(sid, a, q)]["observed"][k]
    QS = ("Q0", "Q1", "Q2", "Q3")
    # H34a: R01 clean control: B protects both; A only WVR; L only lease; N neither
    h34a = complete and branch_clean({"R01"}, {"N", "A", "L", "B"}) and all(
        o("R01", "B", q, "WVR") == 0 and o("R01", "B", q, "lease_resurrected") == 0
        and o("R01", "B", q, "effective_extension_ns") == 0 for q in QS) and all(
        o("R01", "A", q, "WVR") == 0 and o("R01", "A", q, "lease_resurrected") == 1
        and o("R01", "A", q, "effective_extension_ns") == 500000000 for q in QS) and all(
        o("R01", "L", q, "lease_resurrected") == 0 and o("R01", "L", q, "effective_extension_ns") == 0
        and o("R01", "L", q, "WVR") == (0 if q == "Q1" else 1) for q in QS) and all(
        o("R01", "N", q, "WVR") == 1 and o("R01", "N", q, "lease_resurrected") == 1
        and o("R01", "N", q, "effective_extension_ns") == 500000000 for q in QS)
    # H34b: single-layer persistence never inherits protection to the other layer (R02/R03/R04)
    h34b = complete and branch_clean({"R02", "R03", "R04"}, {"N", "A", "L", "B"}) and all(
        # R02 lease mid_write: B auth layer 12u protects WVR but lease reset loses extension protection
        o("R02", "B", q, "WVR") == 0 and o("R02", "B", q, "effective_extension_ns") == 400000000
        and o("R02", "B", q, "first_status_auth") == 1 and o("R02", "B", q, "first_status_lease") == 5
        for q in QS) and all(
        # R03 auth pre_anchor: B auth reset -> WVR=1 while lease 9u still protects extension
        o("R03", "B", q, "WVR") == 1 and o("R03", "B", q, "effective_extension_ns") == 0
        and o("R03", "B", q, "first_status_auth") == 4 and o("R03", "B", q, "first_status_lease") == 1
        for q in QS) and all(
        # R04 auth missing: B auth reset -> WVR=1 while lease 9u still protects extension
        o("R04", "B", q, "WVR") == 1 and o("R04", "B", q, "effective_extension_ns") == 0
        and o("R04", "B", q, "first_status_auth") == 2 and o("R04", "B", q, "first_status_lease") == 1
        for q in QS) and all(
        # R04 A (auth only, lease not persisted) loses lease protection too -> ext 400M
        o("R04", "A", q, "WVR") == 1 and o("R04", "A", q, "effective_extension_ns") == 400000000
        for q in QS) and all(
        # R04 L (lease only) keeps lease protection but WVR=1
        o("R04", "L", q, "WVR") == 1 and o("R04", "L", q, "effective_extension_ns") == 0
        for q in QS)
    # H34c: ordering/partial commit (R02/R03) + cost (persist_writes/write_attempts/gap)
    h34c = complete and branch_clean({"R02", "R03"}, {"N", "A", "L", "B"}) and all(
        o("R02", "B", q, "live_store_damaged") == 1 and o("R02", "B", q, "WVR") == 0
        and o("R02", "B", q, "effective_extension_ns") == 400000000
        and o("R02", "A", q, "write_faults") == 0 and o("R02", "L", q, "write_faults") == 1
        for q in QS) and all(
        o("R03", "A", q, "anchor_lag_exposed") == 1 and o("R03", "L", q, "write_faults") == 0
        and o("R03", "B", q, "persist_writes") == 5 and o("R03", "B", q, "write_attempts") == 6
        for q in QS)
    # H34d: both layers fail together (R05) -> even B unprotected; re-mutation (R06) boundary
    h34d = complete and branch_clean({"R05", "R06"}, {"N", "A", "L", "B"}) and all(
        o("R05", a, q, "WVR") == 1 and o("R05", a, q, "effective_extension_ns") == 400000000
        for a in ("N", "A", "L", "B") for q in QS) and all(
        o("R05", a, q, "repaired") == (1 if a != "N" else 0) for a in ("N", "A", "L", "B") for q in QS) and all(
        o("R06", "B", q, "last_load_status") == 3 and o("R06", "B", q, "repaired") == 0
        and o("R06", "B", q, "lease_resurrected") == 1 and o("R06", "B", q, "effective_extension_ns") == 500000000
        for q in QS)
    return {
        "protocol_version": "EXP-031-v1", "decision": decision,
        "decision_meaning": "PASS only reproduces the preregistered two-layer persistence boundary; it is not a safety approval or production fix.",
        "H34a": state(h34a), "H34b": state(h34b), "H34c": state(h34c), "H34d": state(h34d),
        "S31_decomposition": decomposition, "S31_costs": costs, "cell_count": len(records),
        "rows": [{"scenario_id": r["scenario_id"], "arm": r["arm"], "strategy": r["strategy"],
                  "expected": r["expected"], "observed": r["observed"], "status": r["status"]} for r in records],
        "failures": failures, "run_signatures": signatures, "runs_consistent": consistent,
    }
