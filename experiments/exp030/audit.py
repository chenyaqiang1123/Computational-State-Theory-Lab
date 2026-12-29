"""Independent EXP-030 auditor; imports no CST or harness code."""
from __future__ import annotations
import hashlib, json

NAMES = ("rows","WP","WV","WVR","DP","DW","ESC_ns","blocked","MI","FR","hit",
         "restore_ok","rejected","revoked_delivered","lease_resurrected","effective_extension_ns",
         "reaped","token_present_final","lease_valid_post_rollback","revocation_invisible_again",
         "auth_obs_push_ns","lease_obs_push_ns","pre_issuance_ok","restart_count","persist_writes",
         "persist_lost","loaded_ok","startup_refused","load_status","mutated","fail_open","fail_closed",
         "refused_steps","first_load_status","last_load_status","fail_open_restarts","refused_restarts",
         "repaired","second_mutation","final_store_valid","post_failopen_writes",
         "write_attempts","write_faults","fault_code","live_store_damaged","anchor_lag_exposed",
         "temp_residue_after_fault","temp_cleaned_total","temp_residue_final")
T0, T1 = 100_000_000_000, 110_000_000_000
FAULT_CODE = {"pre_write": 1, "mid_write": 2, "pre_anchor": 3, "pre_rename": 4}
SKIP_OPS = ("restart", "mutate", "refused", "write_fault")


def _canonical(v): return json.dumps(v, sort_keys=True, separators=(",", ":")).encode()


def _base_status(store):
    if not store or not store.get("exists"): return 2
    meta = store.get("meta") or {}
    if not meta and not store.get("watermark"): return 2
    if meta.get("commit") != "committed": return 5
    row = store.get("watermark")
    if not row: return 2
    if meta.get("version") != "1": return 6
    value = row[0]
    if not isinstance(value, int) or not T0 <= value <= T1: return 3
    checksum = hashlib.sha256(f"combined:{value}:1".encode()).hexdigest()
    if meta.get("checksum") != checksum: return 3
    try: int(meta.get("gen"))
    except (TypeError, ValueError): return 4
    return 1


def validate_store(store):
    s = _base_status(store)
    if s != 1: return s
    return 4 if int(store["meta"]["gen"]) != store.get("epoch") else 1


def audit_record(record):
    events = record["timeline"]
    pubs = [e for e in events if e["op"] == "publish"]
    final = events[-1]["results_snapshot"]
    visible, revoked, expiry = record["visible_at_ns"], record["revoked_at_ns"], record["expires_ns"]
    inserted = [e for e in pubs if e["inserted"]]; rows = len(final)
    observed = {"rows": rows, "WP": len(inserted) if revoked is not None else 0,
      "WV": sum(visible is not None and r["published_ns"] >= visible for r in final),
      "WVR": sum(visible is not None and e["auth_ns"] < visible <= e["peak_auth_before"] for e in inserted),
      "DP": max(0, rows - 1), "DW": sum(r["published_ns"] >= expiry for r in final),
      "ESC_ns": max(0, (visible or 0) - pubs[0]["auth_ns"]) if visible is not None and pubs else 0,
      "blocked": sum(e["outcome"] == "blocked" for e in pubs), "MI": int(revoked is None and rows == 0),
      "FR": int(record["strategy"] == "Q3" and revoked is None and rows == 0), "hit": sum(e["outcome"] == "hit" for e in pubs)}
    lease = {k: 0 for k in NAMES[11:20]}; previous = record["issued_ns"]; rejected = False
    restore_unchanged = peak_recompute = True; running_peak = record["issued_ns"]
    for e in events:
        peak_recompute &= e["peak_auth_before"] == running_peak; running_peak = max(running_peak, e["auth_ns"]); now = e["lease_ns"]
        if e["op"] in SKIP_OPS:
            continue
        if now < previous and e["lease_rows_before"] and record["issued_ns"] <= now < expiry:
            lease["effective_extension_ns"] += min(previous, expiry) - now
        previous = now
        if e["op"] == "restore":
            ok = e["outcome"] == "OK"; lease["restore_ok" if ok else "rejected"] += 1
            restore_unchanged &= e["lease_rows_before"] == e["lease_rows_snapshot"]
            if not ok and now >= expiry: rejected = True
            if ok and rejected: lease["lease_resurrected"] += 1
            if ok and visible is not None and visible <= e["auth_ns"]: lease["revoked_delivered"] += 1
            if ok and e["after_rollback"]: lease["lease_valid_post_rollback"] = 1
        if visible is not None and e["peak_auth_before"] >= visible > e["auth_ns"]: lease["revocation_invisible_again"] = 1
    lease["token_present_final"] = int(bool(events[-1]["lease_rows_snapshot"])); observed.update(lease)
    observed.update({"auth_obs_push_ns": max(e["auth_ns"] - e["raw_ns"] for e in events), "lease_obs_push_ns": max(e["lease_ns"] - e["raw_ns"] for e in events), "pre_issuance_ok": 0})
    restarts = [e for e in events if e["op"] == "restart"]
    faults = [e for e in events if e["op"] == "write_fault"]
    arm, sid = record["arm"], record["scenario_id"]
    fail_open_arm = arm[1] == "O"
    mutated = int(any(a[0] == "mutate" for a in record["actions"]))
    writes = attempts = post_writes = 0; baseline = T0; failed_restart = False
    for e in events:
        if e["op"] == "restart":
            if e["load_status"] == 1: baseline = e["load_value"]
            elif fail_open_arm: baseline = T0; failed_restart = True
            continue
        if e["op"] in ("mutate", "refused"): continue
        if e["op"] == "write_fault":
            attempts += 1
            continue
        if e.get("auth_ns", baseline) > baseline:
            attempts += 1; writes += 1; post_writes += int(failed_restart); baseline = e["auth_ns"]
    first = restarts[0]["load_status"] if restarts else 0
    last = restarts[-1]["load_status"] if restarts else 0
    observed.update({"restart_count": len(restarts), "persist_writes": writes, "persist_lost": 0,
      "loaded_ok": int(first == 1), "startup_refused": int(any(e["startup_refused"] for e in restarts)),
      "load_status": first, "mutated": mutated, "fail_open": int(fail_open_arm and first in range(2, 7)),
      "fail_closed": int(any(e["startup_refused"] for e in restarts)), "refused_steps": sum(e["op"] == "refused" for e in events),
      "first_load_status": first, "last_load_status": last,
      "fail_open_restarts": sum(fail_open_arm and e["load_status"] != 1 for e in restarts),
      "refused_restarts": sum((not fail_open_arm) and e["load_status"] != 1 for e in restarts),
      "repaired": int(fail_open_arm and first in range(2, 7) and last == 1),
      "second_mutation": int(sum(a[0] == "mutate" for a in record["actions"]) >= 2),
      "final_store_valid": int(last == 1), "post_failopen_writes": post_writes if fail_open_arm else 0,
      "write_attempts": attempts, "write_faults": len(faults),
      "fault_code": FAULT_CODE[faults[0]["kind"]] if faults else 0,
      "live_store_damaged": int(any(_base_status(f["store"]) != 1 for f in faults)),
      "anchor_lag_exposed": int(any(_base_status(f["store"]) == 1 and validate_store(f["store"]) == 4 for f in faults)),
      "temp_residue_after_fault": max((len(f.get("temp_files", [])) for f in faults), default=0),
      "temp_cleaned_total": sum(len(e.get("cleaned", [])) for e in restarts),
      "temp_residue_final": len(events[-1].get("temp_files", []))})
    mutations = [e for e in events if e["op"] == "mutate"]
    mutation_evidence = not mutated or len(mutations) == sum(a[0] == "mutate" for a in record["actions"])
    if mutated:
        for mutation in mutations:
            following = next((e for e in events if e["op"] == "restart" and e["step"] > mutation["step"]), None)
            changed = (mutation["digest_before"] is not None and mutation["digest_after"] is None) if mutation["kind"] == "missing" else mutation["digest_before"] != mutation["digest_after"]
            mutation_evidence &= bool(changed and following and following["store_digest"] == mutation["digest_after"])
    load_recomputed = all(
        validate_store(e["store"]) == e["load_status"]
        and e["load_value"] == (e["store"]["watermark"][0] if e["store"].get("watermark") else None)
        for e in restarts)
    # Reconstruct both clock layers from raw observations and validated loads.
    authority_layer = lease_layer = True
    hwm, latched = T0, False
    for e in events:
        if e["op"] == "restart":
            status = validate_store(e["store"])
            latched |= not fail_open_arm and status != 1
            if status == 1 and not latched:
                hwm = e["store"]["watermark"][0]
            elif fail_open_arm:
                hwm = T0
            continue
        if e["op"] in ("mutate", "refused"):
            if e["op"] == "refused":
                authority_layer &= latched
                lease_layer &= e["lease_rows_before"] == e["lease_rows_snapshot"]
            continue
        hwm = max(hwm, e["raw_ns"])
        authority_layer &= not latched and e["auth_ns"] == hwm
        lease_layer &= e["lease_ns"] == hwm
    reap_valid = all(
        all(r["expires_ns"] > e["lease_ns"] for r in e["lease_rows_snapshot"])
        for e in events if e["op"] == "reap")
    fault_evidence = True; temp_cleanup = True
    for f in faults:
        idx = events.index(f)
        fault_evidence &= bool(f.get("store") is not None and f.get("store_digest") and idx + 1 < len(events) and events[idx + 1]["op"] == "restart")
        if idx + 1 < len(events) and events[idx + 1]["op"] == "restart":
            following = events[idx + 1]
            fault_evidence &= (f["store"] == following["store"]
                               and f["store_digest"] == following["store_digest"]
                               and f["temp_files"] == following["temp_before"])
        action = record["actions"][f["step"] - 1]
        fault_evidence &= len(action) == 3 and action[0] == "set" and action[2] == f["kind"]
    fault_evidence &= len(faults) == sum(a[0] == "set" and len(a) == 3 for a in record["actions"])
    for r in restarts:
        names_before = sorted(t["name"] for t in r.get("temp_before", []))
        temp_cleanup &= bool(r.get("temp_after") == [] and sorted(r.get("cleaned", [])) == names_before and r.get("temp_files") == r.get("temp_after"))
    invariants = {"restore_unchanged": restore_unchanged, "reap_valid": reap_valid, "q3_unique": record["strategy"] != "Q3" or rows <= 1,
      "authority_layer": authority_layer, "lease_layer": lease_layer, "peak_recompute": peak_recompute, "mutation_evidence": mutation_evidence,
      "load_recomputed": load_recomputed, "fault_evidence": fault_evidence, "temp_cleanup": temp_cleanup}
    matched = observed == record["expected"]
    witness = hashlib.sha256(_canonical({"scenario_id": sid, "arm": arm, "strategy": record["strategy"], "timeline": events, "observed": observed, "invariants": invariants})).hexdigest()
    return {"observed": observed, "lease_metrics": lease, "cost_metrics": {k: observed[k] for k in NAMES[20:23]}, "invariants": invariants, "witness_sha256": witness, "status": "PASS" if matched and all(invariants.values()) else "COUNTEREXAMPLE"}


def safety_signature(records):
    return hashlib.sha256(_canonical([{"scenario_id": r["scenario_id"], "arm": r["arm"], "strategy": r["strategy"], "observed": r["observed"], "witness_sha256": r["witness_sha256"]} for r in records])).hexdigest()


def summarize(records, signatures=None):
    failures = []
    for r in records:
        for k, v in r["expected"].items():
            if r["observed"].get(k) != v: failures.append({"scenario_id": r["scenario_id"], "arm": r["arm"], "strategy": r["strategy"], "metric": k, "expected": v, "observed": r["observed"].get(k)})
        if not all(r["invariants"].values()): failures.append({"scenario_id": r["scenario_id"], "arm": r["arm"], "strategy": r["strategy"], "metric": "invariant"})
    signatures = signatures or []; consistent = len(signatures) >= 2 and len(set(signatures)) == 1
    decision = "INDETERMINATE" if not consistent else ("COUNTEREXAMPLE" if failures else "PASS")
    by_arm = {a: [r for r in records if r["arm"] == a] for a in ("IO", "IC", "AO", "AC")}
    keys = ("WVR","lease_resurrected","refused_steps","fail_open","fail_closed","persist_writes","rows","effective_extension_ns","fail_open_restarts","refused_restarts","repaired","final_store_valid","post_failopen_writes","write_attempts","write_faults","live_store_damaged","anchor_lag_exposed","temp_cleaned_total")
    decomposition = {a: {k: sum(r["observed"][k] for r in rs) for k in keys} for a, rs in by_arm.items()}
    costs = {a: {"auth_obs_push_cells": sum(r["observed"]["auth_obs_push_ns"] > 0 for r in rs), "lease_obs_push_cells": sum(r["observed"]["lease_obs_push_ns"] > 0 for r in rs), "pre_issuance_ok": sum(r["observed"]["pre_issuance_ok"] for r in rs), "max_auth_obs_push_ns": max((r["observed"]["auth_obs_push_ns"] for r in rs), default=0), "max_lease_obs_push_ns": max((r["observed"]["lease_obs_push_ns"] for r in rs), default=0)} for a, rs in by_arm.items()}
    keyed = {(r["scenario_id"], r["arm"], r["strategy"]): r for r in records}
    complete = len(records) == 96 and set(keyed) == {
        (f"R{i:02d}", a, q) for i in range(1, 7)
        for a in ("IO", "IC", "AO", "AC") for q in ("Q0", "Q1", "Q2", "Q3")}
    if not complete:
        decision = "INDETERMINATE"
    state = lambda ok: "未决" if not consistent else ("支持" if ok else "反例")
    branch_clean = lambda sids, arms: not any(f["scenario_id"] in sids and f["arm"] in arms for f in failures)
    # H32a: atomic arms preserve old valid value on pre-write/mid-write/pre-rename faults (R02/R03/R05) vs in-place mid-write damage
    h32a = complete and branch_clean({"R02", "R03", "R05"}, {"AO", "AC"}) and branch_clean({"R02", "R03"}, {"IO", "IC"}) \
        and all(keyed[(sid, a, q)]["observed"]["loaded_ok"] == 1 and keyed[(sid, a, q)]["observed"]["WVR"] == 0
                and keyed[(sid, a, q)]["observed"]["live_store_damaged"] == 0
                for sid in ("R02", "R03", "R05") for a in ("AO", "AC") for q in ("Q0", "Q1", "Q2", "Q3")) \
        and all(keyed[("R03", a, q)]["observed"]["temp_cleaned_total"] == 1
                for a in ("AO", "AC") for q in ("Q0", "Q1", "Q2", "Q3")) \
        and all(keyed[("R03", "IO", q)]["observed"]["live_store_damaged"] == 1 and keyed[("R03", "IO", q)]["observed"]["loaded_ok"] == 0
                for q in ("Q0", "Q1", "Q2", "Q3"))
    # H32b: pre_anchor window detected as stale(4) on both load strategies; stale window metric
    h32b = complete and branch_clean({"R04"}, {"IO", "IC", "AO", "AC"}) \
        and all(keyed[("R04", a, q)]["observed"]["anchor_lag_exposed"] == 1 and keyed[("R04", a, q)]["observed"]["first_load_status"] == 4
                for a in ("IO", "IC", "AO", "AC") for q in ("Q0", "Q1", "Q2", "Q3"))
    # H32c: temp residue only in atomic pre_rename/mid_write, cleaned on restart, live validation ok in R05
    h32c = complete and branch_clean({"R03", "R05"}, {"IO", "IC", "AO", "AC"}) and all(r["observed"]["temp_residue_final"] == 0 for r in records) \
        and all(keyed[("R03", a, q)]["observed"]["temp_residue_after_fault"] == 1 and keyed[("R03", a, q)]["observed"]["temp_cleaned_total"] == 1
                and keyed[("R03", a, q)]["observed"]["live_store_damaged"] == 0 and keyed[("R03", a, q)]["observed"]["loaded_ok"] == 1
                and keyed[("R03", a, q)]["observed"]["temp_residue_final"] == 0
                for a in ("AO", "AC") for q in ("Q0", "Q1", "Q2", "Q3")) \
        and all(keyed[("R05", a, q)]["observed"]["temp_residue_after_fault"] == 1 and keyed[("R05", a, q)]["observed"]["temp_cleaned_total"] == 1
                and keyed[("R05", a, q)]["observed"]["temp_residue_final"] == 0 and keyed[("R05", a, q)]["observed"]["first_load_status"] == 1
                for a in ("AO", "AC") for q in ("Q0", "Q1", "Q2", "Q3"))
    # H32d: R06 recovery + re-mutation
    h32d = complete and branch_clean({"R06"}, {"IO", "AO"}) and branch_clean({"R06"}, {"IC", "AC"}) \
        and all(keyed[("R06", a, q)]["observed"]["first_load_status"] == 4 and keyed[("R06", a, q)]["observed"]["last_load_status"] == 3
                for a in ("IO", "AO", "IC", "AC") for q in ("Q0", "Q1", "Q2", "Q3"))
    return {"protocol_version": "EXP-030-v1", "decision": decision, "decision_meaning": "PASS only reproduces the preregistered write-time fault boundary; it is not a safety approval or production fix.",
            "H32a": state(h32a), "H32b": state(h32b), "H32c": state(h32c), "H32d": state(h32d),
            "S30_decomposition": decomposition, "S30_costs": costs, "cell_count": len(records),
            "rows": [{"scenario_id": r["scenario_id"], "arm": r["arm"], "strategy": r["strategy"], "expected": r["expected"], "observed": r["observed"], "status": r["status"]} for r in records],
            "failures": failures, "run_signatures": signatures, "runs_consistent": consistent}
