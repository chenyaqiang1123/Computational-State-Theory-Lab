from __future__ import annotations
import argparse, json, platform, re, sqlite3
from pathlib import Path
from .audit import audit_record, safety_signature, summarize
from .harness import ARMS, COST_KEYS, EXPECTATIONS, LEASE_KEYS, METRICS, PERS_KEYS, RECOVERY_KEYS, PROTOCOL_VERSION, RESTART_KEY, SCENARIOS, STRATEGIES, run_all

def raw_bytes(records):
    return b"".join((json.dumps(r,sort_keys=True,separators=(",",":"))+"\n").encode() for r in records)
def summary_bytes(value): return (json.dumps(value,sort_keys=True,indent=2)+"\n").encode()

def paired_exp027(records):
    archive=Path(__file__).parents[1]/"exp027"/"results"/"raw.jsonl"
    old=[json.loads(x) for x in archive.read_text().splitlines()]
    old_by={(r["scenario_id"],r["arm"],r["strategy"]):r for r in old}
    mapping={"R01":("R02",("N","M","D")),"R06":("R03",("N","M"))}
    mismatches=[]; count=0
    for r in records:
        pair=mapping.get(r["scenario_id"])
        if pair is None or r["arm"] not in pair[1]: continue
        sid=pair[0]
        count+=1; prior=old_by[(sid,r["arm"],r["strategy"])]
        expected=prior["observed"]
        observed={k:r["observed"][k] for k in expected}
        if observed!=expected: mismatches.append({"cell":[r["scenario_id"],r["arm"],r["strategy"]],"exp027":sid})
    return {"count":count,"matched":count-len(mismatches),"mismatches":mismatches}

def protocol_check():
    text=Path(__file__).with_name("protocol.md").read_text()
    required=[PROTOCOL_VERSION,"100000000000","1000000000","2000000","COUNTEREXAMPLE","INDETERMINATE",*SCENARIOS]
    missing=[x for x in required if x not in text]
    matrix_ok = set(EXPECTATIONS)==set(SCENARIOS) and all(set(EXPECTATIONS[s])==set(ARMS) and all(set(EXPECTATIONS[s][a])==set(STRATEGIES) and all(len(v)==33 for v in EXPECTATIONS[s][a].values()) for a in ARMS) for s in SCENARIOS)
    if missing or not matrix_ok:
        raise SystemExit(f"protocol check failed: {missing or 'matrix'}")
    results=Path(__file__).with_name("results")
    if (results/"raw.jsonl").exists():
        rows=[json.loads(x) for x in (results/"raw.jsonl").read_text().splitlines()]
        summary=json.loads((results/"summary.json").read_text())
        if len(rows)!=96 or summary.get("protocol_version")!=PROTOCOL_VERSION: raise SystemExit("protocol check failed: archive")
        for row in rows:
            expected=dict(zip(METRICS + LEASE_KEYS + COST_KEYS + RESTART_KEY + PERS_KEYS + RECOVERY_KEYS, EXPECTATIONS[row["scenario_id"]][row["arm"]][row["strategy"]]))
            recomputed=audit_record(row)
            if row["expected"] != expected or row["observed"] != recomputed["observed"]:
                raise SystemExit(f"protocol check failed: archive cell {row['scenario_id']}/{row['arm']}/{row['strategy']}")

def main():
    p=argparse.ArgumentParser(); p.add_argument("--protocol-check",action="store_true"); p.add_argument("--out",type=Path,default=Path(__file__).with_name("results")); p.add_argument("--runs",type=int,default=2); ns=p.parse_args()
    protocol_check()
    if ns.protocol_check: print("EXP-028 protocol OK"); return 0
    records=run_all(); signatures=[safety_signature(records)]
    for _ in range(1,ns.runs): signatures.append(safety_signature(run_all()))
    summary=summarize(records,signatures,paired_exp027(records)); summary.update(python_version=platform.python_version(),sqlite_version=sqlite3.sqlite_version,cell_count=len(records))
    if ns.runs<2: summary["decision"]="INDETERMINATE"
    ns.out.mkdir(parents=True,exist_ok=True); (ns.out/"raw.jsonl").write_bytes(raw_bytes(records)); (ns.out/"summary.json").write_bytes(summary_bytes(summary))
    print(f"wrote {len(records)} rows to {ns.out}; decision={summary['decision']}"); return 0
if __name__=="__main__": raise SystemExit(main())
