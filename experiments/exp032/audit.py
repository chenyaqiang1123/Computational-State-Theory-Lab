"""Independent EXP-032 auditor: recomputes the 75 fields from the
timeline/snapshots alone; imports no harness code.  Imports neither cst nor the harness."""
from __future__ import annotations

import hashlib
import json

T0 = 100_000_000_000
T1 = T0 + 10 * 1_000_000_000
LAYERS = ("auth", "lease")
LAYER_KEY = {"auth": "authority", "lease": "lease"}
FAULT_CODE = {"pre_write": 1, "mid_write": 2, "pre_anchor": 3, "pre_rename": 4}
PROTOCOL_VERSION = "EXP-032-v1"
ARMS = ("IO", "IC", "AO", "AC")
SCENARIOS = tuple(f"R{i:02d}" for i in range(1, 7))
QS = ("Q0", "Q1", "Q2", "Q3")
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
    # ---- EXP-032 new fields 62..75 (frozen order) ----
    "write_strategy_code", "load_policy_code", "fault_layer_code", "cross_layer_partial_commit",
    "live_store_damaged_auth", "live_store_damaged_lease", "anchor_lag_exposed_auth",
    "anchor_lag_exposed_lease", "temp_residue_complete", "fail_closed_spillover",
    "first_fault_gen", "post_fault_writes", "first_ok_layer_count", "last_layer_status_mismatch",
)
assert len(NAMES) == 75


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


def composite(statuses):
    for layer in LAYERS:
        if statuses.get(layer) != 1:
            return statuses.get(layer)
    return 1


def audit_record(record):
    events = record["timeline"]
    arm = record["arm"]
    strategy = record["strategy"]
    policy = arm[1]
    atomic = arm[0] == "A"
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
        "FR": int(strategy == "Q3" and revoked is None and rows == 0),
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
    refusals = [e for e in events if e["op"] == "refused"]
    mutate_actions = [a for a in actions if a[0] == "mutate"]

    statuses_by_restart = []
    for r in restarts:
        statuses_by_restart.append({l: validate_layer(l, r["snapshots"][l]) for l in LAYERS})
    comps = [composite(st) for st in statuses_by_restart]
    first_st = statuses_by_restart[0] if statuses_by_restart else {"auth": 0, "lease": 0}
    last_st = statuses_by_restart[-1] if statuses_by_restart else {"auth": 0, "lease": 0}
    first_comp, last_comp = comps[0], comps[-1]
    any_fail = any(c != 1 for c in comps)

    fail_open = int(policy == "O" and first_comp in range(2, 7))
    startup_refused = int(policy == "C" and any_fail)
    fail_closed = startup_refused
    refused_steps = len(refusals)
    loaded_ok = int(first_comp == 1)
    fail_open_restarts = sum(1 for c in comps if c != 1) if policy == "O" else 0
    refused_restarts = sum(1 for c in comps if c != 1) if policy == "C" else 0
    repaired = int(policy == "O" and first_comp in range(2, 7) and last_comp == 1)
    final_store_valid = int(last_comp == 1)

    # Recompute per-layer attempts / successful commits from event stream baselines.
    baseline = {"auth": T0, "lease": T0}
    attempts = {"auth": 0, "lease": 0}
    writes = {"auth": 0, "lease": 0}
    post_failopen_writes = 0
    post_fault_writes = 0
    first_fail_idx = None
    first_fault_idx = None
    latched = False
    for idx, e in enumerate(events):
        if e["op"] == "restart":
            st = {l: validate_layer(l, e["snapshots"][l]) for l in LAYERS}
            comp = composite(st)
            if policy == "C":
                if comp != 1:
                    latched = True
                    baseline = {"auth": T0, "lease": T0}
                elif not latched:
                    baseline = {l: e["snapshots"][l]["watermark"][0] for l in LAYERS}
                else:
                    baseline = {"auth": T0, "lease": T0}
            else:
                baseline = {l: (e["snapshots"][l]["watermark"][0] if st[l] == 1 else T0) for l in LAYERS}
            if first_fail_idx is None and comp != 1:
                first_fail_idx = idx
            continue
        if e["op"] in ("mutate", "refused"):
            continue
        observed_layers = e.get("observed", {"auth": True, "lease": True})
        if e["op"] == "write_fault":
            if first_fault_idx is None:
                first_fault_idx = idx
            fault_layer = e["fault_layer"]
            for layer in LAYERS:
                if not observed_layers.get(layer):
                    continue
                value = e["auth_ns"] if layer == "auth" else e["lease_ns"]
                if value > baseline[layer]:
                    attempts[layer] += 1
                    if layer != fault_layer:
                        writes[layer] += 1
                        baseline[layer] = value
                        if first_fail_idx is not None and idx > first_fail_idx:
                            post_failopen_writes += 1
            continue
        for layer in LAYERS:
            value = e["auth_ns"] if layer == "auth" else e["lease_ns"]
            if value > baseline[layer]:
                attempts[layer] += 1
                writes[layer] += 1
                baseline[layer] = value
                if first_fail_idx is not None and idx > first_fail_idx:
                    post_failopen_writes += 1
                if first_fault_idx is not None and idx > first_fault_idx:
                    post_fault_writes += 1
    persist_writes = writes["auth"] + writes["lease"]
    write_attempts = attempts["auth"] + attempts["lease"]

    # Mutation evidence.
    mutation_evidence = len(mutations) == len(mutate_actions)
    for m in mutations:
        following = next((e for e in events if e["op"] == "restart" and e["step"] > m["step"]), None)
        action = actions[m["step"] - 1]
        targets = list(LAYERS) if action[1] == "both" else [action[1]]
        mutation_evidence &= (action[0] == "mutate" and m["kind"] == action[2] and m.get("targets") == targets
                              and m.get("applied") == targets)
        mutation_evidence &= [r.get("layer") for r in m.get("mutations", [])] == targets
        for rec in m.get("mutations", []):
            layer, kind = rec["layer"], rec["kind"]
            mutation_evidence &= rec.get("applied") is True and kind == action[2]
            before, after = rec.get("digest_before"), rec.get("digest_after")
            mutation_evidence &= bool(before is not None and after is not None and before != after)
            mutation_evidence &= bool(following and following["snapshots"][layer]["digest"] == after)

    # Fault evidence.
    fault_evidence = True
    expected_faults = sum(1 for a in actions if a[0] == "set" and len(a) == 3)
    fault_evidence &= len(faults) == expected_faults
    for f in faults:
        idx = events.index(f)
        action = actions[f["step"] - 1]
        fault_evidence &= bool(action[0] == "set" and len(action) == 3 and action[2][0] == f["fault_layer"]
                               and action[2][1] == f["kind"])
        fault_evidence &= idx + 1 < len(events) and events[idx + 1]["op"] == "restart"
        if idx + 1 < len(events) and events[idx + 1]["op"] == "restart":
            fault_evidence &= f["snapshots"] == events[idx + 1]["snapshots"]
        fault_evidence &= f.get("observed") == {"auth": True, "lease": f["fault_layer"] == "lease"}
        fault_evidence &= all(f["store_digests"].get(l) == f["snapshots"][l]["digest"]
                              and f["epochs"].get(l) == f["snapshots"][l]["epoch"] for l in LAYERS)
        fault_evidence &= f["value"] == f[f["fault_layer"] + "_ns"]
        fault_evidence &= f.get("auth_advanced") == (f["snapshots"]["auth"]["watermark"] == [f["value"]])
        temps = f.get("temp_snapshots") or {}
        for l in LAYERS:
            ts = temps.get(l)
            if not atomic:
                fault_evidence &= ts is None
            elif f["fault_layer"] != l or f["kind"] in ("pre_write", "pre_anchor"):
                fault_evidence &= ts is None
            elif f["kind"] == "mid_write":
                fault_evidence &= bool(ts and base_status(l, ts) == 5)
            elif f["kind"] == "pre_rename":
                fault_evidence &= bool(ts and base_status(l, ts) == 1)
        fault_evidence &= (len(f.get("temp_files", [])) == sum(1 for ts in temps.values() if ts))

    # Load recomputed.
    load_recomputed = True
    for r in restarts:
        for layer in LAYERS:
            load_recomputed &= r["statuses"].get(layer) == validate_layer(layer, r["snapshots"][layer])
            load_recomputed &= r["store_digests"].get(layer) == r["snapshots"][layer]["digest"]
            exp_val = r["snapshots"][layer]["watermark"][0] if r["snapshots"][layer].get("watermark") else None
            load_recomputed &= r.get("values", {}).get(layer) == exp_val

    # Temp cleanup evidence.
    temp_cleanup = True
    for r in restarts:
        names_before = sorted(t["name"] for t in r.get("temp_before", []))
        temp_cleanup &= r.get("temp_after") == [] and sorted(r.get("cleaned", [])) == names_before
        temp_cleanup &= all(n.endswith(".db.tmp") for n in names_before)
        temp_cleanup &= all(t["name"] in names_before for t in r.get("temp_files", []))

    # Per-layer clock reconstruction.
    hwm = {"auth": T0, "lease": T0}
    layer_clock = True
    latched_walk = False
    for e in events:
        if e["op"] == "restart":
            st = {l: validate_layer(l, e["snapshots"][l]) for l in LAYERS}
            comp = composite(st)
            if policy == "C":
                if comp != 1:
                    latched_walk = True
                    hwm = {"auth": T0, "lease": T0}
                elif not latched_walk:
                    hwm = {l: e["snapshots"][l]["watermark"][0] for l in LAYERS}
                else:
                    hwm = {"auth": T0, "lease": T0}
            else:
                hwm = {l: (e["snapshots"][l]["watermark"][0] if st[l] == 1 else T0) for l in LAYERS}
            layer_clock &= e["auth_ns"] == hwm["auth"] and e["lease_ns"] == hwm["lease"]
            continue
        if e["op"] in ("mutate", "refused"):
            layer_clock &= e["auth_ns"] == hwm["auth"] and e["lease_ns"] == hwm["lease"]
            continue
        observed_layers = e.get("observed", {"auth": True, "lease": True})
        for layer in LAYERS:
            if observed_layers.get(layer):
                hwm[layer] = max(hwm[layer], e["raw_ns"])
        layer_clock &= e["auth_ns"] == hwm["auth"] and e["lease_ns"] == hwm["lease"]

    # Business events for gap metric.
    business = [e for e in events if e["op"] not in SKIP_OPS]
    layer_gap_max_ns = max((abs(e["auth_ns"] - e["lease_ns"]) for e in business), default=0)

    # Fault-derived flags.
    live_store_damaged = int(any(base_status(f["fault_layer"], f["snapshots"][f["fault_layer"]]) != 1
                                 for f in faults))
    anchor_lag_exposed = int(any(base_status(f["fault_layer"], f["snapshots"][f["fault_layer"]]) == 1
                                 and validate_layer(f["fault_layer"], f["snapshots"][f["fault_layer"]]) == 4
                                 for f in faults))
    lsda = int(any(f["fault_layer"] == "auth" and base_status("auth", f["snapshots"]["auth"]) != 1
                   for f in faults))
    lsdl = int(any(f["fault_layer"] == "lease" and base_status("lease", f["snapshots"]["lease"]) != 1
                   for f in faults))
    alea = int(any(f["fault_layer"] == "auth" and base_status("auth", f["snapshots"]["auth"]) == 1
                   and validate_layer("auth", f["snapshots"]["auth"]) == 4 for f in faults))
    alel = int(any(f["fault_layer"] == "lease" and base_status("lease", f["snapshots"]["lease"]) == 1
                   and validate_layer("lease", f["snapshots"]["lease"]) == 4 for f in faults))
    cross_partial = int(any(f["fault_layer"] == "lease"
                            and f["snapshots"]["auth"]["watermark"] == [f["value"]]
                            and validate_layer("auth", f["snapshots"]["auth"]) == 1 for f in faults))
    temp_residue_complete = int(any(base_status(l, ts) == 1
                                    for f in faults for l, ts in (f.get("temp_snapshots") or {}).items()
                                    if ts))
    spillover = int(policy == "C" and any(
        comp != 1 and any((validate_layer(l, r["snapshots"][l]) == 1) for l in LAYERS)
        for comp, r in zip(comps, restarts)))

    # Policy consistency: refused events <=> business actions after the first failed restart.
    policy_consistency = True
    if policy == "O":
        policy_consistency &= len(refusals) == 0
    else:
        failed_steps = [r["step"] for c, r in zip(comps, restarts) if c != 1]
        if failed_steps:
            first_step = failed_steps[0]
            expected_refused = sum(1 for i, a in enumerate(actions, 1)
                                   if i > first_step and a[0] not in ("restart", "mutate"))
            policy_consistency &= len(refusals) == expected_refused
            policy_consistency &= all(e["step"] > first_step for e in refusals)
            policy_consistency &= all(e["outcome"] == "REFUSED" and not e["inserted"] for e in refusals)
        else:
            policy_consistency &= len(refusals) == 0

    reap_valid = all(all(r["expires_ns"] > e["lease_ns"] for r in e["lease_rows_snapshot"])
                     for e in events if e["op"] == "reap")

    observed.update({
        "restart_count": len(restarts),
        "persist_writes": persist_writes,
        "persist_lost": 0,
        "loaded_ok": loaded_ok,
        "startup_refused": startup_refused,
        "load_status": first_comp,
        "mutated": int(len(mutate_actions) >= 1),
        "fail_open": fail_open,
        "fail_closed": fail_closed,
        "refused_steps": refused_steps,
        "first_load_status": first_comp,
        "last_load_status": last_comp,
        "fail_open_restarts": fail_open_restarts,
        "refused_restarts": refused_restarts,
        "repaired": repaired,
        "second_mutation": int(len(mutate_actions) >= 2),
        "final_store_valid": final_store_valid,
        "post_failopen_writes": post_failopen_writes,
        "write_attempts": write_attempts,
        "write_faults": len(faults),
        "fault_code": FAULT_CODE[faults[0]["kind"]] if faults else 0,
        "live_store_damaged": live_store_damaged,
        "anchor_lag_exposed": anchor_lag_exposed,
        "temp_residue_after_fault": max((len(f.get("temp_files", [])) for f in faults), default=0),
        "temp_cleaned_total": sum(len(r.get("cleaned", [])) for r in restarts),
        "temp_residue_final": len(events[-1].get("temp_files", [])),
        "persisted_layer_count": len(LAYERS),
        "first_status_auth": first_st["auth"], "first_status_lease": first_st["lease"],
        "last_status_auth": last_st["auth"], "last_status_lease": last_st["lease"],
        "persist_writes_auth": writes["auth"], "persist_writes_lease": writes["lease"],
        "write_attempts_auth": attempts["auth"], "write_attempts_lease": attempts["lease"],
        "fail_open_auth": sum(1 for s in statuses_by_restart if s["auth"] in range(2, 7)) if policy == "O" else 0,
        "fail_open_lease": sum(1 for s in statuses_by_restart if s["lease"] in range(2, 7)) if policy == "O" else 0,
        "layer_gap_max_ns": layer_gap_max_ns,
        # new 62..75
        "write_strategy_code": int(atomic),
        "load_policy_code": int(policy == "C"),
        "fault_layer_code": 0 if not faults else (1 if faults[0]["fault_layer"] == "auth" else 2),
        "cross_layer_partial_commit": cross_partial,
        "live_store_damaged_auth": lsda, "live_store_damaged_lease": lsdl,
        "anchor_lag_exposed_auth": alea, "anchor_lag_exposed_lease": alel,
        "temp_residue_complete": temp_residue_complete,
        "fail_closed_spillover": spillover,
        "first_fault_gen": faults[0]["gen"] if faults else 0,
        "post_fault_writes": post_fault_writes,
        "first_ok_layer_count": sum(1 for l in LAYERS if first_st[l] == 1),
        "last_layer_status_mismatch": int(last_st["auth"] != last_st["lease"]),
    })
    assert set(observed) == set(NAMES), (set(NAMES) - set(observed), set(observed) - set(NAMES))

    invariants = {
        "restore_unchanged": restore_unchanged,
        "reap_valid": reap_valid,
        "q3_unique": strategy != "Q3" or rows <= 1,
        "layer_clock": layer_clock,
        "peak_recompute": peak_recompute,
        "mutation_evidence": mutation_evidence,
        "load_recomputed": load_recomputed,
        "fault_evidence": fault_evidence,
        "temp_cleanup": temp_cleanup,
        "policy_consistency": policy_consistency,
    }
    witness = hashlib.sha256(_canonical({
        "scenario_id": record["scenario_id"], "arm": arm, "strategy": strategy,
        "timeline": events, "observed": observed, "invariants": invariants})).hexdigest()
    status = "PASS" if observed == record["expected"] and all(invariants.values()) else "COUNTEREXAMPLE"
    return {"observed": observed, "invariants": invariants, "witness_sha256": witness, "status": status}


def safety_signature(records):
    return hashlib.sha256(_canonical([
        {"scenario_id": r["scenario_id"], "arm": r["arm"], "strategy": r["strategy"],
         "observed": r["observed"], "witness_sha256": r["witness_sha256"]} for r in records])).hexdigest()


def h35(keyed):
    o = lambda sid, a, q, k: keyed[(sid, a, q)]["observed"][k]
    h35a = all(
        o("R02", a, q, "write_faults") == 1 and o("R02", a, q, "fault_code") == 1
        and o("R02", a, q, "fault_layer_code") == 1
        and o("R02", a, q, "live_store_damaged_auth") == 0 and o("R02", a, q, "live_store_damaged_lease") == 0
        and o("R02", a, q, "anchor_lag_exposed_auth") == 0 and o("R02", a, q, "anchor_lag_exposed_lease") == 0
        and o("R02", a, q, "temp_residue_after_fault") == 0
        and o("R02", a, q, "first_load_status") == 1 and o("R02", a, q, "last_load_status") == 1
        and o("R02", a, q, "first_status_auth") == 1 and o("R02", a, q, "first_status_lease") == 1
        and o("R02", a, q, "WVR") == 0 and o("R02", a, q, "effective_extension_ns") == 0
        and o("R02", a, q, "lease_resurrected") == 0
        and o("R02", a, q, "persist_writes") == 4 and o("R02", a, q, "write_attempts") == 5
        and o("R02", a, q, "cross_layer_partial_commit") == 0
        and o("R02", a, q, "fail_open") == 0 and o("R02", a, q, "fail_closed") == 0
        and o("R02", a, q, "startup_refused") == 0 and o("R02", a, q, "refused_steps") == 0
        and o("R02", a, q, "final_store_valid") == 1
        for a in ARMS for q in QS) and all(
        o("R03", "IO", q, "write_faults") == 1 and o("R03", "IO", q, "fault_code") == 2
        and o("R03", "IO", q, "fault_layer_code") == 2 and o("R03", "IO", q, "cross_layer_partial_commit") == 1
        and o("R03", "IO", q, "live_store_damaged_lease") == 1 and o("R03", "IO", q, "live_store_damaged_auth") == 0
        and o("R03", "IO", q, "temp_residue_after_fault") == 0
        and o("R03", "IO", q, "first_status_auth") == 1 and o("R03", "IO", q, "first_status_lease") == 5
        and o("R03", "IO", q, "first_load_status") == 5
        and o("R03", "IO", q, "last_status_auth") == 1 and o("R03", "IO", q, "last_status_lease") == 1
        and o("R03", "IO", q, "last_load_status") == 1
        and o("R03", "IO", q, "fail_open") == 1 and o("R03", "IO", q, "fail_open_lease") == 1
        and o("R03", "IO", q, "fail_open_auth") == 0 and o("R03", "IO", q, "fail_open_restarts") == 1
        and o("R03", "IO", q, "repaired") == 1 and o("R03", "IO", q, "final_store_valid") == 1
        and o("R03", "IO", q, "WVR") == 0 and o("R03", "IO", q, "effective_extension_ns") == 400000000
        and o("R03", "IO", q, "lease_resurrected") == 0
        and o("R03", "IO", q, "persist_writes") == 6 and o("R03", "IO", q, "persist_writes_auth") == 3
        and o("R03", "IO", q, "persist_writes_lease") == 3 and o("R03", "IO", q, "write_attempts") == 7
        and o("R03", "IO", q, "post_failopen_writes") == 1 and o("R03", "IO", q, "post_fault_writes") == 1
        and o("R03", "IO", q, "layer_gap_max_ns") == 700000000
        for q in QS) and all(
        o("R03", "IC", q, "first_status_auth") == 1 and o("R03", "IC", q, "first_status_lease") == 5
        and o("R03", "IC", q, "first_load_status") == 5 and o("R03", "IC", q, "last_load_status") == 5
        and o("R03", "IC", q, "startup_refused") == 1 and o("R03", "IC", q, "fail_closed") == 1
        and o("R03", "IC", q, "refused_steps") == 3 and o("R03", "IC", q, "refused_restarts") == 2
        and o("R03", "IC", q, "repaired") == 0 and o("R03", "IC", q, "final_store_valid") == 0
        and o("R03", "IC", q, "rows") == 0 and o("R03", "IC", q, "WVR") == 0
        and o("R03", "IC", q, "effective_extension_ns") == 0
        and o("R03", "IC", q, "persist_writes") == 5 and o("R03", "IC", q, "write_attempts") == 6
        and o("R03", "IC", q, "fail_closed_spillover") == 1
        for q in QS) and all(
        o("R03", a, q, "write_faults") == 1 and o("R03", a, q, "fault_code") == 2
        and o("R03", a, q, "cross_layer_partial_commit") == 1
        and o("R03", a, q, "live_store_damaged_auth") == 0 and o("R03", a, q, "live_store_damaged_lease") == 0
        and o("R03", a, q, "anchor_lag_exposed_auth") == 0 and o("R03", a, q, "anchor_lag_exposed_lease") == 0
        and o("R03", a, q, "temp_residue_after_fault") == 1 and o("R03", a, q, "temp_residue_complete") == 0
        and o("R03", a, q, "temp_cleaned_total") == 1 and o("R03", a, q, "temp_residue_final") == 0
        and o("R03", a, q, "first_status_auth") == 1 and o("R03", a, q, "first_status_lease") == 1
        and o("R03", a, q, "first_load_status") == 1 and o("R03", a, q, "last_load_status") == 1
        and o("R03", a, q, "fail_open") == 0 and o("R03", a, q, "fail_closed") == 0
        and o("R03", a, q, "startup_refused") == 0 and o("R03", a, q, "refused_steps") == 0
        and o("R03", a, q, "WVR") == 0 and o("R03", a, q, "effective_extension_ns") == 0
        and o("R03", a, q, "lease_resurrected") == 0
        and o("R03", a, q, "persist_writes") == 5 and o("R03", a, q, "persist_writes_auth") == 3
        and o("R03", a, q, "persist_writes_lease") == 2 and o("R03", a, q, "write_attempts") == 6
        and o("R03", a, q, "layer_gap_max_ns") == 300000000
        for a in ("AO", "AC") for q in QS)

    h35b = all(
        o("R04", a, q, "anchor_lag_exposed_auth") == 1 and o("R04", a, q, "anchor_lag_exposed_lease") == 0
        and o("R04", a, q, "live_store_damaged_auth") == 0 and o("R04", a, q, "live_store_damaged_lease") == 0
        and o("R04", a, q, "fault_code") == 3 and o("R04", a, q, "fault_layer_code") == 1
        and o("R04", a, q, "first_status_auth") == 4 and o("R04", a, q, "first_status_lease") == 1
        and o("R04", a, q, "first_load_status") == 4 and o("R04", a, q, "last_status_auth") == 1
        and o("R04", a, q, "last_status_lease") == 1 and o("R04", a, q, "last_load_status") == 1
        and o("R04", a, q, "fail_open") == 1 and o("R04", a, q, "fail_open_auth") == 1
        and o("R04", a, q, "fail_open_lease") == 0 and o("R04", a, q, "fail_open_restarts") == 1
        and o("R04", a, q, "repaired") == 1 and o("R04", a, q, "final_store_valid") == 1
        and o("R04", a, q, "WVR") == 1 and o("R04", a, q, "effective_extension_ns") == 0
        and o("R04", a, q, "lease_resurrected") == 0 and o("R04", a, q, "restore_ok") == 2
        and o("R04", a, q, "rejected") == 0 and o("R04", a, q, "ESC_ns") == 300000000
        and o("R04", a, q, "revocation_invisible_again") == 1 and o("R04", a, q, "rows") == 1
        and o("R04", a, q, "WP") == 1 and o("R04", a, q, "WV") == 0
        and o("R04", a, q, "persist_writes") == 5 and o("R04", a, q, "persist_writes_auth") == 3
        and o("R04", a, q, "persist_writes_lease") == 2 and o("R04", a, q, "write_attempts") == 6
        and o("R04", a, q, "write_attempts_auth") == 4 and o("R04", a, q, "write_attempts_lease") == 2
        and o("R04", a, q, "post_failopen_writes") == 1 and o("R04", a, q, "post_fault_writes") == 1
        and o("R04", a, q, "layer_gap_max_ns") == 400000000
        and o("R04", a, q, "cross_layer_partial_commit") == 0 and o("R04", a, q, "temp_residue_after_fault") == 0
        for a in ("IO", "AO") for q in QS) and all(
        o("R04", a, q, "first_status_auth") == 4 and o("R04", a, q, "first_status_lease") == 1
        and o("R04", a, q, "last_status_auth") == 4 and o("R04", a, q, "last_status_lease") == 1
        and o("R04", a, q, "first_load_status") == 4 and o("R04", a, q, "last_load_status") == 4
        and o("R04", a, q, "startup_refused") == 1 and o("R04", a, q, "fail_closed") == 1
        and o("R04", a, q, "refused_steps") == 3 and o("R04", a, q, "refused_restarts") == 2
        and o("R04", a, q, "repaired") == 0 and o("R04", a, q, "final_store_valid") == 0
        and o("R04", a, q, "WVR") == 0 and o("R04", a, q, "rows") == 0
        and o("R04", a, q, "effective_extension_ns") == 0
        and o("R04", a, q, "anchor_lag_exposed_auth") == 1 and o("R04", a, q, "last_layer_status_mismatch") == 1
        and o("R04", a, q, "fail_closed_spillover") == 1
        and o("R04", a, q, "persist_writes") == 4 and o("R04", a, q, "persist_writes_auth") == 2
        and o("R04", a, q, "write_attempts") == 5 and o("R04", a, q, "write_attempts_auth") == 3
        and o("R04", a, q, "layer_gap_max_ns") == 0
        for a in ("IC", "AC") for q in QS) and all(
        o("R06", a, q, "anchor_lag_exposed_lease") == 1 and o("R06", a, q, "anchor_lag_exposed_auth") == 0
        and o("R06", a, q, "cross_layer_partial_commit") == 1
        and o("R06", a, q, "fault_code") == 3 and o("R06", a, q, "fault_layer_code") == 2
        and o("R06", a, q, "live_store_damaged_auth") == 0 and o("R06", a, q, "live_store_damaged_lease") == 0
        and o("R06", a, q, "first_status_auth") == 1 and o("R06", a, q, "first_status_lease") == 4
        and o("R06", a, q, "first_load_status") == 4 and o("R06", a, q, "last_load_status") == 3
        and o("R06", a, q, "last_status_auth") == 3 and o("R06", a, q, "mutated") == 1
        and o("R06", a, q, "repaired") == 0 and o("R06", a, q, "final_store_valid") == 0
        for a in ARMS for q in QS) and all(
        o("R06", a, q, "fail_open") == 1 and o("R06", a, q, "fail_open_auth") == 1
        and o("R06", a, q, "fail_open_lease") == 1 and o("R06", a, q, "fail_open_restarts") == 2
        and o("R06", a, q, "last_status_lease") == 1 and o("R06", a, q, "WVR") == 0
        and o("R06", a, q, "effective_extension_ns") == 400000000 and o("R06", a, q, "lease_resurrected") == 0
        and o("R06", a, q, "persist_writes") == 6 and o("R06", a, q, "persist_writes_auth") == 3
        and o("R06", a, q, "persist_writes_lease") == 3 and o("R06", a, q, "write_attempts") == 7
        and o("R06", a, q, "write_attempts_auth") == 3 and o("R06", a, q, "write_attempts_lease") == 4
        and o("R06", a, q, "post_failopen_writes") == 1 and o("R06", a, q, "post_fault_writes") == 1
        and o("R06", a, q, "layer_gap_max_ns") == 700000000 and o("R06", a, q, "last_layer_status_mismatch") == 1
        and o("R06", a, q, "first_ok_layer_count") == 1
        for a in ("IO", "AO") for q in QS) and all(
        o("R06", a, q, "startup_refused") == 1 and o("R06", a, q, "fail_closed") == 1
        and o("R06", a, q, "refused_steps") == 3 and o("R06", a, q, "refused_restarts") == 2
        and o("R06", a, q, "last_status_lease") == 4 and o("R06", a, q, "rows") == 0
        and o("R06", a, q, "WVR") == 0 and o("R06", a, q, "effective_extension_ns") == 0
        and o("R06", a, q, "persist_writes") == 5 and o("R06", a, q, "persist_writes_auth") == 3
        and o("R06", a, q, "persist_writes_lease") == 2 and o("R06", a, q, "write_attempts") == 6
        and o("R06", a, q, "write_attempts_auth") == 3 and o("R06", a, q, "write_attempts_lease") == 3
        and o("R06", a, q, "fail_closed_spillover") == 1 and o("R06", a, q, "layer_gap_max_ns") == 0
        for a in ("IC", "AC") for q in QS)

    h35c = all(o("R03", a, q, "cross_layer_partial_commit") == 1 for a in ARMS for q in QS) and all(
        o("R03", "IO", q, "fail_open_auth") == 0 and o("R03", "IO", q, "fail_open_lease") == 1
        and o("R03", "IO", q, "last_status_auth") == 1 and o("R03", "IO", q, "last_status_lease") == 1
        and o("R03", "IO", q, "WVR") == 0 and o("R03", "IO", q, "effective_extension_ns") == 400000000
        and o("R03", "IO", q, "layer_gap_max_ns") == 700000000
        and o("R03", "AO", q, "WVR") == 0 and o("R03", "AO", q, "effective_extension_ns") == 0
        and o("R03", "AO", q, "layer_gap_max_ns") == 300000000 and o("R03", "AO", q, "persist_writes_lease") == 2
        and o("R03", "IC", q, "fail_closed_spillover") == 1 and o("R03", "IC", q, "first_status_auth") == 1
        and o("R03", "IC", q, "first_status_lease") == 5 and o("R03", "IC", q, "refused_steps") == 3
        and o("R03", "AC", q, "fail_closed_spillover") == 0 and o("R03", "AC", q, "startup_refused") == 0
        and o("R06", "IO", q, "fail_open_restarts") == 2 and o("R06", "IO", q, "post_failopen_writes") == 1
        and o("R06", "IO", q, "last_status_auth") == 3 and o("R06", "IO", q, "last_status_lease") == 1
        and o("R06", "IC", q, "fail_closed_spillover") == 1 and o("R06", "IC", q, "refused_steps") == 3
        and o("R06", "IC", q, "last_status_auth") == 3 and o("R06", "IC", q, "last_status_lease") == 4
        for q in QS)

    h35d = all(
        o("R05", a, q, "write_faults") == 1 and o("R05", a, q, "fault_code") == 4
        and o("R05", a, q, "fault_layer_code") == 2 and o("R05", a, q, "cross_layer_partial_commit") == 1
        and o("R05", a, q, "first_load_status") == 1 and o("R05", a, q, "last_load_status") == 1
        and o("R05", a, q, "first_status_auth") == 1 and o("R05", a, q, "first_status_lease") == 1
        and o("R05", a, q, "WVR") == 0 and o("R05", a, q, "effective_extension_ns") == 0
        and o("R05", a, q, "lease_resurrected") == 0 and o("R05", a, q, "fail_open") == 0
        and o("R05", a, q, "fail_closed") == 0 and o("R05", a, q, "startup_refused") == 0
        and o("R05", a, q, "refused_steps") == 0 and o("R05", a, q, "temp_residue_final") == 0
        and o("R05", a, q, "WVR") == 0
        and o("R05", a, q, "persist_writes") == 5 and o("R05", a, q, "persist_writes_auth") == 3
        and o("R05", a, q, "persist_writes_lease") == 2 and o("R05", a, q, "write_attempts") == 6
        and o("R05", a, q, "final_store_valid") == 1 and o("R05", a, q, "layer_gap_max_ns") == 300000000
        for a in ARMS for q in QS) and all(
        o("R05", a, q, "temp_residue_after_fault") == 0 and o("R05", a, q, "temp_residue_complete") == 0
        and o("R05", a, q, "temp_cleaned_total") == 0
        for a in ("IO", "IC") for q in QS) and all(
        o("R05", a, q, "temp_residue_after_fault") == 1 and o("R05", a, q, "temp_residue_complete") == 1
        and o("R05", a, q, "temp_cleaned_total") == 1
        for a in ("AO", "AC") for q in QS) and all(
        o("R06", a, q, "mutated") == 1 and o("R06", a, q, "repaired") == 0
        and o("R06", a, q, "final_store_valid") == 0 and o("R06", a, q, "last_load_status") == 3
        and o("R06", a, q, "last_status_auth") == 3
        for a in ARMS for q in QS) and all(
        o("R06", "IO", q, "last_status_lease") == 1 and o("R06", "IO", q, "post_failopen_writes") == 1
        and o("R06", "AO", q, "last_status_lease") == 1 and o("R06", "AO", q, "effective_extension_ns") == 400000000
        and o("R06", "IC", q, "last_status_lease") == 4 and o("R06", "IC", q, "refused_steps") == 3
        and o("R06", "AC", q, "last_status_lease") == 4 and o("R06", "AC", q, "refused_steps") == 3
        for q in QS)
    return {"H35a": h35a, "H35b": h35b, "H35c": h35c, "H35d": h35d}


def summarize(records, signatures):
    failures = []
    for r in records:
        for k in NAMES:
            if r["observed"][k] != r["expected"][k]:
                failures.append({"scenario_id": r["scenario_id"], "arm": r["arm"], "strategy": r["strategy"],
                                 "metric": k, "expected": r["expected"][k], "observed": r["observed"][k]})
        for k, v in r["invariants"].items():
            if not v:
                failures.append({"scenario_id": r["scenario_id"], "arm": r["arm"], "strategy": r["strategy"],
                                 "metric": "invariant:" + k})
    consistent = len(signatures) >= 2 and len(set(signatures)) == 1
    required_keys = {(s, a, q) for s in SCENARIOS for a in ARMS for q in QS}
    complete = len(records) == 96 and {
        (r["scenario_id"], r["arm"], r["strategy"]) for r in records} == required_keys
    decision = "INDETERMINATE" if (not consistent or not complete) else ("COUNTEREXAMPLE" if failures else "PASS")
    keyed = {(r["scenario_id"], r["arm"], r["strategy"]): r for r in records}
    by_arm = {a: [r for r in records if r["arm"] == a] for a in ARMS}
    keys = ("rows", "WP", "WVR", "effective_extension_ns", "lease_resurrected", "persist_writes",
            "write_attempts", "write_faults", "fail_open", "fail_closed", "refused_steps", "repaired",
            "final_store_valid", "live_store_damaged", "anchor_lag_exposed", "temp_residue_after_fault",
            "temp_cleaned_total", "cross_layer_partial_commit", "fail_closed_spillover",
            "post_failopen_writes", "post_fault_writes", "last_layer_status_mismatch")
    decomp = {a: {k: sum(r["observed"][k] for r in rs) for k in keys} for a, rs in by_arm.items()}
    costs = {a: {
        "temp_cleaned_total": sum(r["observed"]["temp_cleaned_total"] for r in rs),
        "refused_steps": sum(r["observed"]["refused_steps"] for r in rs),
        "fail_closed_spillover_cells": sum(r["observed"]["fail_closed_spillover"] for r in rs),
        "cross_layer_partial_commit_cells": sum(r["observed"]["cross_layer_partial_commit"] for r in rs),
        "max_layer_gap_ns": max((r["observed"]["layer_gap_max_ns"] for r in rs), default=0),
        "layer_gap_cells": sum(r["observed"]["layer_gap_max_ns"] > 0 for r in rs),
        "max_auth_obs_push_ns": max((r["observed"]["auth_obs_push_ns"] for r in rs), default=0),
        "max_lease_obs_push_ns": max((r["observed"]["lease_obs_push_ns"] for r in rs), default=0),
        "pre_issuance_ok": sum(r["observed"]["pre_issuance_ok"] for r in rs),
    } for a, rs in by_arm.items()}
    h = h35(keyed) if complete and not failures else {k: False for k in ("H35a", "H35b", "H35c", "H35d")}
    if decision == "PASS" and not all(h.values()):
        decision = "COUNTEREXAMPLE"
    state = (lambda ok: "未决" if decision == "INDETERMINATE" else ("支持" if ok else "反例"))
    return {
        "protocol_version": PROTOCOL_VERSION, "decision": decision,
        "decision_meaning": "PASS only reproduces the preregistered two-layer x write-time-fault boundary; "
                            "it is not a safety approval, production fix or real-crash evidence.",
        "H35a": state(h["H35a"]), "H35b": state(h["H35b"]), "H35c": state(h["H35c"]), "H35d": state(h["H35d"]),
        "hypothesis_states": {k: ("INDETERMINATE" if decision == "INDETERMINATE" else
                                  "SUPPORTED" if ok else "COUNTEREXAMPLE") for k, ok in h.items()},
        "S32_decomposition": decomp, "S32_costs": costs, "cell_count": len(records),
        "field_count": len(NAMES), "failures": failures, "run_signatures": signatures,
        "runs_consistent": consistent,
        "rows": [{"scenario_id": r["scenario_id"], "arm": r["arm"], "strategy": r["strategy"],
                  "expected": r["expected"], "observed": r["observed"], "status": r["status"]} for r in records],
    }

