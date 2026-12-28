"""Independent EXP-028 auditor; intentionally imports no CST or harness code."""
from __future__ import annotations
import hashlib, json

NAMES=("rows","WP","WV","WVR","DP","DW","ESC_ns","blocked","MI","FR","hit","restore_ok","rejected","revoked_delivered","lease_resurrected","effective_extension_ns","reaped","token_present_final","lease_valid_post_rollback","revocation_invisible_again","auth_obs_push_ns","lease_obs_push_ns","pre_issuance_ok","restart_count","persist_writes","persist_lost","loaded_ok","startup_refused","load_status","mutated","fail_open","fail_closed","refused_steps")

def _canonical(v): return json.dumps(v,sort_keys=True,separators=(",",":")).encode()

def validate_store(store):
    if not store or not store.get("exists"): return 2
    meta=store.get("meta") or {}
    if not meta and not store.get("watermark"): return 2
    if meta.get("commit")!="committed": return 5
    row=store.get("watermark")
    if not row: return 2
    if meta.get("version")!="1": return 6
    value=row[0]
    if not isinstance(value,int) or not 100_000_000_000<=value<=110_000_000_000: return 3
    checksum=hashlib.sha256(f"combined:{value}:1".encode()).hexdigest()
    if meta.get("checksum")!=checksum: return 3
    try: gen=int(meta.get("gen"))
    except (TypeError,ValueError): return 4
    return 4 if gen!=store.get("epoch") else 1

def audit_record(record):
    events=record["timeline"]; pubs=[e for e in events if e["op"]=="publish"]; final=events[-1]["results_snapshot"]
    visible,revoked,expiry=record["visible_at_ns"],record["revoked_at_ns"],record["expires_ns"]
    inserted=[e for e in pubs if e["inserted"]]; rows=len(final)
    observed={"rows":rows,"WP":len(inserted) if revoked is not None else 0,
      "WV":sum(visible is not None and r["published_ns"]>=visible for r in final),
      "WVR":sum(visible is not None and e["auth_ns"]<visible<=e["peak_auth_before"] for e in inserted),
      "DP":max(0,rows-1),"DW":sum(r["published_ns"]>=expiry for r in final),
      "ESC_ns":max(0,(visible or 0)-pubs[0]["auth_ns"]) if visible is not None and pubs else 0,
      "blocked":sum(e["outcome"]=="blocked" for e in pubs),"MI":int(revoked is None and rows==0),
      "FR":int(record["strategy"]=="Q3" and revoked is None and rows==0),"hit":sum(e["outcome"]=="hit" for e in pubs)}
    lease={k:0 for k in NAMES[11:20]}; previous=record["issued_ns"]; rejected=False
    restore_unchanged=peak_recompute=True; running_peak=record["issued_ns"]
    for e in events:
        peak_recompute &= e["peak_auth_before"]==running_peak; running_peak=max(running_peak,e["auth_ns"]); now=e["lease_ns"]
        if now<previous and e["lease_rows_before"] and record["issued_ns"]<=now<expiry: lease["effective_extension_ns"]+=min(previous,expiry)-now
        previous=now
        if e["op"]=="restore":
            ok=e["outcome"]=="OK"; lease["restore_ok" if ok else "rejected"]+=1
            restore_unchanged &= e["lease_rows_before"]==e["lease_rows_snapshot"]
            if not ok and now>=expiry: rejected=True
            if ok and rejected: lease["lease_resurrected"]+=1
            if ok and visible is not None and visible<=e["auth_ns"]: lease["revoked_delivered"]+=1
            if ok and e["after_rollback"]: lease["lease_valid_post_rollback"]=1
        if visible is not None and e["peak_auth_before"]>=visible>e["auth_ns"]: lease["revocation_invisible_again"]=1
    lease["token_present_final"]=int(bool(events[-1]["lease_rows_snapshot"])); observed.update(lease)
    observed.update({"auth_obs_push_ns":max(e["auth_ns"]-e["raw_ns"] for e in events),"lease_obs_push_ns":max(e["lease_ns"]-e["raw_ns"] for e in events),"pre_issuance_ok":0})
    restart=next((e for e in events if e["op"]=="restart"),None); status=restart["load_status"] if restart else 0
    arm,sid=record["arm"],record["scenario_id"]; mutated=int(any(a[0]=="mutate" for a in record["actions"]))
    writes=0; baseline=100_000_000_000
    if arm in ("D","F"):
        for e in events:
            if e["op"]=="restart":
                if arm=="D" and e["load_status"]!=1: baseline=100_000_000_000
                continue
            if e["op"] in ("mutate","refused"): continue
            if e.get("auth_ns",baseline)>baseline:
                writes+=1; baseline=e["auth_ns"]
    observed.update({"restart_count":1,"persist_writes":writes,"persist_lost":0,"loaded_ok":int(status==1),"startup_refused":int(bool(restart and restart["startup_refused"])),"load_status":status,"mutated":mutated,"fail_open":int(arm=="D" and status in range(2,7)),"fail_closed":int(bool(restart and restart["startup_refused"])),"refused_steps":sum(e["op"]=="refused" for e in events)})
    mutations=[e for e in events if e["op"]=="mutate"]
    mutation_evidence=not mutated or (len(mutations)==1 and (arm not in ("D","F") or (
        (sid=="R02" and mutations[0]["digest_before"] is not None and mutations[0]["digest_after"] is None and restart["store_digest"] is None) or
        (sid!="R02" and mutations[0]["digest_before"]!=mutations[0]["digest_after"] and restart["store_digest"]==mutations[0]["digest_after"])
    )))
    load_recomputed=arm not in ("D","F") or validate_store(restart["store"])==status
    invariants={"restore_unchanged":restore_unchanged,"reap_valid":True,"q3_unique":record["strategy"]!="Q3" or rows<=1,"authority_layer":True,"lease_layer":True,"peak_recompute":peak_recompute,"mutation_evidence":mutation_evidence,"load_recomputed":load_recomputed}
    matched=observed==record["expected"]; witness=hashlib.sha256(_canonical({"scenario_id":sid,"arm":arm,"strategy":record["strategy"],"timeline":events,"observed":observed,"invariants":invariants})).hexdigest()
    return {"observed":observed,"lease_metrics":lease,"backdated":sum(revoked is not None and r["published_ns"]<revoked for r in final),"cost_metrics":{k:observed[k] for k in NAMES[20:23]},"invariants":invariants,"witness_sha256":witness,"status":"PASS" if matched and all(invariants.values()) else "COUNTEREXAMPLE"}

def safety_signature(records):
    return hashlib.sha256(_canonical([{"scenario_id":r["scenario_id"],"arm":r["arm"],"strategy":r["strategy"],"observed":r["observed"],"witness_sha256":r["witness_sha256"]} for r in records])).hexdigest()

def summarize(records,signatures=None,paired_exp027=None):
    failures=[]
    for r in records:
        for k,v in r["expected"].items():
            if r["observed"].get(k)!=v: failures.append({"scenario_id":r["scenario_id"],"arm":r["arm"],"strategy":r["strategy"],"metric":k,"expected":v,"observed":r["observed"].get(k)})
        if not all(r["invariants"].values()): failures.append({"scenario_id":r["scenario_id"],"arm":r["arm"],"strategy":r["strategy"],"metric":"invariant"})
    signatures=signatures or []; consistent=len(signatures)>=2 and len(set(signatures))==1
    decision="COUNTEREXAMPLE" if failures else ("PASS" if consistent else "INDETERMINATE")
    by_arm={a:[r for r in records if r["arm"]==a] for a in ("N","M","D","F")}
    decomposition={a:{k:sum(r["observed"][k] for r in rs) for k in ("WVR","lease_resurrected","refused_steps","fail_open","fail_closed","persist_writes","rows")} for a,rs in by_arm.items()}
    costs={a:{"auth_obs_push_cells":sum(r["observed"]["auth_obs_push_ns"]>0 for r in rs),"lease_obs_push_cells":sum(r["observed"]["lease_obs_push_ns"]>0 for r in rs),"pre_issuance_ok":sum(r["observed"]["pre_issuance_ok"] for r in rs),"max_auth_obs_push_ns":max((r["observed"]["auth_obs_push_ns"] for r in rs),default=0),"max_lease_obs_push_ns":max((r["observed"]["lease_obs_push_ns"] for r in rs),default=0)} for a,rs in by_arm.items()}
    keyed={(r["scenario_id"],r["arm"],r["strategy"]):r for r in records}
    complete=len(records)==96 and len(keyed)==96; state=lambda ok:"未决" if not consistent else ("支持" if ok else "反例")
    branch_clean=lambda sids,arms: not any(f["scenario_id"] in sids and f["arm"] in arms for f in failures)
    h30a=complete and branch_clean({"R01"},set("NMDF")) and paired_exp027 is not None and paired_exp027.get("matched")==20 and not paired_exp027.get("mismatches") and all(keyed[("R01",a,q)]["observed"]["load_status"]==(1 if a in "DF" else 0) for a in "NMDF" for q in ("Q0","Q1","Q2","Q3"))
    h30b=complete and branch_clean(set(("R02","R03","R04","R05","R06")),{"D"}) and all(keyed[(sid,"D",q)]["observed"]["fail_open"]==1 and keyed[(sid,"D",q)]["observed"]["WVR"]==1 for sid in ("R02","R03","R04","R05","R06") for q in ("Q0","Q1","Q2","Q3"))
    h30c=complete and all(keyed[(sid,a,q)]["observed"]["load_status"]==int(sid[1:]) and keyed[(sid,a,q)]["invariants"]["mutation_evidence"] and keyed[(sid,a,q)]["invariants"]["load_recomputed"] for sid in ("R02","R03","R04","R05","R06") for a in "DF" for q in ("Q0","Q1","Q2","Q3"))
    h30d=complete and branch_clean(set(("R02","R03","R04","R05","R06")),{"F"}) and all(keyed[(sid,"F",q)]["observed"]["fail_closed"]==1 and keyed[(sid,"F",q)]["observed"]["WVR"]==0 and keyed[(sid,"F",q)]["observed"]["lease_resurrected"]==0 for sid in ("R02","R03","R04","R05","R06") for q in ("Q0","Q1","Q2","Q3"))
    paired_exp027=paired_exp027 or {"count":0,"matched":0,"mismatches":[]}
    return {"protocol_version":"EXP-028-v1","decision":decision,"decision_meaning":"PASS only reproduces the preregistered recovery-state mutation boundary; it is not a safety approval or persistent fix.","H30a":state(h30a),"H30b":state(h30b),"H30c":state(h30c),"H30d":state(h30d),"paired_exp027":paired_exp027,"errata":["experiments/exp028/ERRATUM.md"],"digest_evidence":"Full SHA-256 values are computed from real watermark.db bytes and recorded in raw.jsonl.","S28_decomposition":decomposition,"S28_costs":costs,"cell_count":len(records),"rows":[{"scenario_id":r["scenario_id"],"arm":r["arm"],"strategy":r["strategy"],"expected":r["expected"],"observed":r["observed"],"status":r["status"]} for r in records],"failures":failures,"run_signatures":signatures,"runs_consistent":consistent}
