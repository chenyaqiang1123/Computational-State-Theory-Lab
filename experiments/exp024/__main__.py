from __future__ import annotations
import argparse, json, platform, re, sqlite3
from pathlib import Path
from .audit import safety_signature, summarize
from .harness import EXPECTATIONS, PROTOCOL_VERSION, SCENARIOS, STRATEGIES, run_all

def raw_bytes(records):
    return b"".join((json.dumps(r,sort_keys=True,separators=(",",":"))+"\n").encode() for r in records)
def summary_bytes(value): return (json.dumps(value,sort_keys=True,indent=2)+"\n").encode()

def protocol_check():
    text=Path(__file__).with_name("protocol.md").read_text()
    required=[PROTOCOL_VERSION,"100000000000","TTL = 1000000000","Q2_GAP_NS = 2000000","COUNTEREXAMPLE","INDETERMINATE",*SCENARIOS]
    missing=[x for x in required if x not in text]
    if missing or set(EXPECTATIONS)!=set(SCENARIOS) or any(set(EXPECTATIONS[s])!=set(STRATEGIES) for s in SCENARIOS):
        raise SystemExit(f"protocol check failed: {missing or 'matrix'}")
    results=Path(__file__).with_name("results")
    if (results/"raw.jsonl").exists():
        rows=[json.loads(x) for x in (results/"raw.jsonl").read_text().splitlines()]
        summary=json.loads((results/"summary.json").read_text())
        if len(rows)!=72 or summary.get("protocol_version")!=PROTOCOL_VERSION: raise SystemExit("protocol check failed: archive")

def main():
    p=argparse.ArgumentParser(); p.add_argument("--protocol-check",action="store_true"); p.add_argument("--out",type=Path,default=Path(__file__).with_name("results")); p.add_argument("--runs",type=int,default=2); ns=p.parse_args()
    protocol_check()
    if ns.protocol_check: print("EXP-024 protocol OK"); return 0
    records=run_all(); signatures=[safety_signature(records)]
    for _ in range(1,ns.runs): signatures.append(safety_signature(run_all()))
    summary=summarize(records,signatures); summary.update(python_version=platform.python_version(),sqlite_version=sqlite3.sqlite_version,cell_count=len(records))
    if ns.runs<2: summary["decision"]="INDETERMINATE"
    ns.out.mkdir(parents=True,exist_ok=True); (ns.out/"raw.jsonl").write_bytes(raw_bytes(records)); (ns.out/"summary.json").write_bytes(summary_bytes(summary))
    print(f"wrote {len(records)} rows to {ns.out}; decision={summary['decision']}"); return 0
if __name__=="__main__": raise SystemExit(main())
