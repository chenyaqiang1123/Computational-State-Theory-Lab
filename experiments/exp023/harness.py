"""Deterministic execution harness using the real SQLiteArtifactManager."""

from __future__ import annotations

import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from cst.backends import SQLiteArtifactManager
from cst.federation import ArtifactRef
from .audit import audit_record

T0 = 100_000_000_000
TTL = 1_000_000_000
U = 100_000_000
PROTOCOL_VERSION = "EXP-023-v1"


class ControllableClock:
    def __init__(self, now=T0): self.now = now
    def set(self, now): self.now = now
    def __call__(self): return self.now


class MonotonicClock:
    def __init__(self, source): self.source, self.high = source, source()
    def __call__(self):
        self.high = max(self.high, self.source())
        return self.high


E = {
"S01": dict(restore_ok=1,rejected=1,reaped=0,token_present_final=0,effective_extension_ns=0,resurrected=0),
"S02": dict(restore_ok=1,rejected=1,reaped=1,token_present_final=0,effective_extension_ns=0,resurrected=0),
"S03": dict(restore_ok=2,rejected=0,reaped=0,effective_extension_ns=500000000,resurrected=0,token_present_final=1),
"S04": dict(restore_ok=1,rejected=1,reaped=0,effective_extension_ns=0,resurrected=0,token_present_final=1),
"S05": dict(restore_ok=1,rejected=1,reaped=0,token_present_final=1,resurrected=1,effective_extension_ns=500000000),
"S06": dict(restore_ok=0,rejected=1,reaped=1,token_present_final=0,resurrected=0,effective_extension_ns=0),
"S07": dict(restore_ok=1,rejected=3,reaped_by_acquire=1,token_present_L1=0,resurrected=0,new_lease_valid=1,effective_extension_ns=0),
"S08": dict(restore_ok=1,rejected=2,reaped=1,resurrected=0,new_lease_valid=1,token_present_L1=0,effective_extension_ns=0),
"S09": dict(restore_ok=2,rejected=0,reaped=0,effective_extension_ns=0,resurrected=0),
"S10": dict(restore_ok=5,rejected=0,reaped=0,effective_extension_ns=900000000,resurrected=0),
"S11": dict(restore_ok=2,rejected=2,reaped=0,token_present_final=1,resurrected=2,effective_extension_ns=1500000000),
"S12": dict(restore_ok=2,rejected=4,reaped=1,token_present_L1=0,token_present_L2=0,resurrected=0,effective_extension_ns=600000000),
"S03-M": dict(restore_ok=2,rejected=0,effective_extension_ns=0,resurrected=0),
"S04-M": dict(restore_ok=2,rejected=0,effective_extension_ns=0),
"S05-M": dict(restore_ok=0,rejected=2,resurrected=0,reaped=0,token_present_final=1),
"S08-M": dict(restore_ok=2,rejected=1,new_lease_valid=1,resurrected=0),
"S11-M": dict(restore_ok=0,rejected=3,resurrected=0,reaped=0,token_present_final=1),
}

SCRIPTS = {
"S01":[("a",0,"L1"),("r",5,"L1"),("x",5,"L1"),("r",5,"L1")],
"S02":[("a",0,"L1"),("rns",TTL-1,"L1"),("r",10,"L1"),("p",10,None)],
"S03":[("a",0,"L1"),("rhalf",750,"L1"),("rhalf",250,"L1"),("phalf",250,None)],
"S04":[("a",0,"L1"),("rns",-1,"L1"),("pns",-1,None),("r",5,"L1")],
"S05":[("a",0,"L1"),("r",10,"L1"),("r",5,"L1")],
"S06":[("a",0,"L1"),("p",10,None),("r",5,"L1")],
"S07":[("a",0,"L1"),("a",10,"L2"),("r",5,"L1"),("r",5,"L2"),("r",15,"L1"),("r",15,"L2")],
"S08":[("a",0,"L1"),("r",20,"L1"),("p",20,None),("a",20,"L2"),("r",20,"L2"),("r",15,"L2")],
"S09":[("a",0,"L1"),("r",9,"L1"),("p",9,None),("rhalf",950,"L1")],
"S10":[("a",0,"L1"),("r",8,"L1"),("r",4,"L1"),("r",6,"L1"),("r",1,"L1"),("r",7,"L1"),("p",7,None)],
"S11":[("a",0,"L1"),("set",9,None),("r",12,"L1"),("r",3,"L1"),("r",13,"L1"),("r",2,"L1")],
"S12":[("a",0,"L1"),("a",3,"L2"),("r",11,"L1"),("r",11,"L2"),("p",11,None),("r",5,"L1"),("r",5,"L2"),("x",5,"L2"),("r",5,"L2"),("r",14,"L2")],
}
SCENARIOS = tuple(E)


def _at(kind, value):
    if kind.endswith("ns"): return T0 + value
    if kind.endswith("half"): return T0 + value * 1_000_000
    return T0 + value * U


def _rows(path, roles):
    with closing(sqlite3.connect(path)) as db:
        data = db.execute("SELECT token,issued_ns,expires_ns FROM leases ORDER BY issued_ns,token").fetchall()
    reverse = {token: role for role, token in roles.items()}
    return [{"token_role": reverse.get(token, "UNKNOWN"), "issued_ns": issued, "expires_ns": expires}
            for token, issued, expires in data]


def run_scenario(scenario_id, root):
    base = scenario_id[:-2] if scenario_id.endswith("-M") else scenario_id
    monotonic = scenario_id.endswith("-M")
    path = Path(root) / f"{scenario_id}.sqlite"
    clock = ControllableClock()
    manager = SQLiteArtifactManager(path, lease_seconds=1, clock_ns=MonotonicClock(clock) if monotonic else clock)
    ref = ArtifactRef("sqlite", "state", "1")
    manager.register("state", "t", "1", b"payload")
    digest = manager.validate(ref, "t", "plan").digest
    roles, timeline, payload_ok = {}, [], True
    for step, (op, value, role) in enumerate(SCRIPTS[base], 1):
        clock.set(_at(op, value))
        before = _rows(path, roles)
        outcome, count = "OK", None
        if op.startswith("a"):
            roles[role] = manager.acquire(ref, "plan", tenant="t", digest=digest)
        elif op.startswith("r"):
            try: payload_ok &= manager.restore(ref, roles[role]) == b"payload"
            except PermissionError: outcome = "REJ"
        elif op.startswith("p"):
            count = manager.reap_expired()
        elif op.startswith("x"):
            manager.release(roles[role])
        event = {"step": step, "op": {"a":"acquire","r":"restore","p":"reap","x":"release","s":"set"}[op[0]],
                 "clock_ns": clock.now, "token_role": role, "outcome": outcome,
                 "lease_rows_before": before, "lease_rows_snapshot": _rows(path, roles)}
        if count is not None: event["count"] = count
        timeline.append(event)
    record = {"scenario_id": scenario_id, "arm": "monotonic" if monotonic else "baseline",
              "clock_mode": "high-water" if monotonic else "controllable", "protocol_version": PROTOCOL_VERSION,
              "timeline": timeline, "issued_ns": T0, "expires_ns": T0 + TTL,
              "expected_metrics": E[scenario_id], "restored_payload_ok": payload_ok}
    observed, witness, status, reason = audit_record(record)
    record.update(observed_metrics=observed, witness_sha256=witness, status=status, reason=reason)
    return record


def run_all():
    with tempfile.TemporaryDirectory(prefix="exp023-") as tmp:
        return [run_scenario(s, tmp) for s in SCENARIOS]
