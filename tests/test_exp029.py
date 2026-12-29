import copy, hashlib, json, re, sqlite3, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from experiments.exp029 import harness
from experiments.exp029.audit import NAMES, audit_record, safety_signature, summarize, validate_store
from experiments.exp029.harness import run_all, run_cell

def protocol_oracle():
    text=(Path(__file__).parents[1]/"experiments/exp029/protocol.md").read_text()
    return json.loads(re.search(r"```json\n(\{\"R01\".*\})\n```",text,re.S).group(1))

class Exp029Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows=run_all(); cls.oracle=protocol_oracle()
        cls.archived=[json.loads(x) for x in (Path(__file__).parents[1]/"experiments/exp029/results/raw.jsonl").read_text().splitlines()]
    def summary(self,rows=None,runs=2):
        rows=rows or self.rows; return summarize(rows,[safety_signature(rows)]*runs)
    def test_frozen_oracle_and_hypotheses(self):
        self.assertEqual(96,len(self.rows))
        for r in self.rows:
            self.assertEqual(self.oracle[r["scenario_id"]][r["arm"]][r["strategy"]],[r["observed"][k] for k in NAMES]); self.assertEqual("PASS",r["status"])
        s=self.summary(); self.assertEqual(("PASS","支持","支持","支持","支持"),(s["decision"],s["H31a"],s["H31b"],s["H31c"],s["H31d"]))
        self.assertEqual((16,20,68),(s["S29_decomposition"]["D"]["repaired"],s["S29_decomposition"]["D"]["post_failopen_writes"],s["S29_decomposition"]["D"]["persist_writes"]))
        self.assertEqual((40,60,48),(s["S29_decomposition"]["F"]["refused_restarts"],s["S29_decomposition"]["F"]["refused_steps"],s["S29_decomposition"]["F"]["persist_writes"]))
    def test_two_restarts_and_validation_order(self):
        for r in self.rows: self.assertEqual(2,sum(e["op"]=="restart" for e in r["timeline"]))
        base={"exists":True,"watermark":[100_900_000_000],"meta":{"commit":"committed","version":"1","checksum":hashlib.sha256(b"combined:100900000000:1").hexdigest(),"gen":"2"},"epoch":2}
        cases=[(base,1),({"exists":False},2),({**base,"watermark":[-1]},3),({**base,"meta":{**base["meta"],"gen":"0"}},4),({**base,"meta":{}},5),({**base,"watermark":[-1],"meta":{**base["meta"],"version":"99"}},6)]
        for store,code in cases: self.assertEqual(code,validate_store(store))
        for arm in "DF":
            r=next(x for x in self.rows if x["scenario_id"]=="R06" and x["arm"]==arm and x["strategy"]=="Q0")
            self.assertEqual((6,3 if arm=="D" else 6),tuple(e["load_status"] for e in r["timeline"] if e["op"]=="restart"))
    def test_real_sqlite_and_archived_digest_prefixes(self):
        prefixes={"R01":("78731eab","78731eab"),"R02":("78731eab",None),"R03":("78731eab","8bcfc167"),"R04":("78731eab","965aa71b"),"R05":("78731eab","33219fda"),"R06":("8ef58a5a","9adb63f4")}
        for sid,(before,after) in prefixes.items():
            r=next(x for x in self.archived if x["scenario_id"]==sid and x["arm"]=="D" and x["strategy"]=="Q0")
            if sid=="R01": self.assertEqual([before,after],[e["store_digest"][:8] for e in r["timeline"] if e["op"]=="restart"])
            else:
                m=next(e for e in r["timeline"] if e["op"]=="mutate"); self.assertEqual(before,m["digest_before"][:8]); self.assertEqual(after,None if m["digest_after"] is None else m["digest_after"][:8])
        with tempfile.TemporaryDirectory() as tmp:
            run_cell("R01","D","Q0",Path(tmp))
            with sqlite3.connect(Path(tmp)/"watermark.db") as db: self.assertEqual({"checksum","commit","gen","version"},{r[0] for r in db.execute("SELECT k FROM meta")})
    def test_validate_store_checksum_mismatch(self):
        store={"exists":True,"watermark":[100_900_000_000],"meta":{"commit":"committed","version":"1","checksum":hashlib.sha256(b"combined:100000000000:1").hexdigest(),"gen":"2"},"epoch":2}
        self.assertEqual(3,validate_store(store))
        store["meta"]["checksum"]=hashlib.sha256(b"combined:100900000000:1").hexdigest()
        self.assertEqual(1,validate_store(store))
    def test_validate_store_committed_missing_watermark(self):
        store={"exists":True,"watermark":None,"meta":{"commit":"committed","version":"1","checksum":hashlib.sha256(b"combined:100900000000:1").hexdigest(),"gen":"2"},"epoch":2}
        self.assertEqual(2,validate_store(store))
        store["meta"]["version"]="99"
        self.assertEqual(2,validate_store(store))
        del store["meta"]["commit"]
        self.assertEqual(5,validate_store(store))

    # Harness-level mutations execute real cells/SQLite; no returned records are edited.
    # Each patch is scoped to its run, then the same cell must pass without the patch.
    def assert_harness_mutation_detected(self,method,replacement,sid,arm):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(harness.LayeredClock,method,replacement):
                row=harness.run_cell(sid,arm,"Q0",Path(tmp))
            self.assertEqual("COUNTEREXAMPLE",audit_record(row)["status"])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual("PASS",harness.run_cell(sid,arm,"Q0",Path(tmp))["status"])
        return row
    def test_harness_stale_accepted_mutation(self):
        original=harness.LayeredClock._validate
        def accept_stale(clock,store):
            status=original(clock,store)
            return 1 if status==4 else status
        for arm in "DF":
            with self.subTest(arm=arm):
                row=self.assert_harness_mutation_detected("_validate",accept_stale,"R04",arm)
                self.assertFalse(row["invariants"]["load_recomputed"])
                self.assertEqual(1,row["observed"]["first_load_status"])
    def test_harness_f_refusal_latch_removed_mutation(self):
        original=harness.LayeredClock.restart
        def drop_latch(clock):
            result=original(clock)
            if clock.arm=="F": clock.refused_latched=0
            return result
        row=self.assert_harness_mutation_detected("restart",drop_latch,"R02","F")
        self.assertEqual(0,row["observed"]["refused_steps"])
        self.assertEqual(3,row["expected"]["refused_steps"])
    def test_harness_d_failopen_removed_mutation(self):
        original=harness.LayeredClock.restart
        def fail_closed(clock):
            arm=clock.arm
            try:
                if arm=="D": clock.arm="F"
                return original(clock)
            finally:
                clock.arm=arm
        for sid in ("R02","R03"):
            with self.subTest(sid=sid):
                row=self.assert_harness_mutation_detected("restart",fail_closed,sid,"D")
                self.assertEqual(3,row["observed"]["refused_steps"])
                self.assertEqual(0,row["expected"]["refused_steps"])
    def test_harness_validation_order_mutation(self):
        original=harness.LayeredClock._validate
        def value_before_version(clock,store):
            row=store.get("watermark")
            if row and not harness.T0<=row[0]<=harness.T0+10*harness.TTL: return 3
            return original(clock,store)
        row=self.assert_harness_mutation_detected("_validate",value_before_version,"R06","F")
        self.assertFalse(row["invariants"]["load_recomputed"])
        self.assertEqual(3,row["observed"]["last_load_status"])
        self.assertEqual(6,row["expected"]["last_load_status"])
    def test_expectation_digest_snapshot_and_second_mutation_tamper(self):
        rows=copy.deepcopy(self.rows); rows[0]["expected"]["rows"]+=1; self.assertEqual("COUNTEREXAMPLE",self.summary(rows)["decision"])
        r=copy.deepcopy(next(x for x in self.rows if x["scenario_id"]=="R04" and x["arm"]=="D")); next(e for e in r["timeline"] if e["op"]=="mutate")["digest_after"]="0"*64; self.assertEqual("COUNTEREXAMPLE",audit_record(r)["status"])
        r=copy.deepcopy(next(x for x in self.rows if x["scenario_id"]=="R06" and x["arm"]=="D")); r["timeline"].remove([e for e in r["timeline"] if e["op"]=="mutate"][1]); self.assertEqual("COUNTEREXAMPLE",audit_record(r)["status"])
    def test_repair_failopen_and_latch_mutations_detected(self):
        d=copy.deepcopy(next(x for x in self.rows if x["scenario_id"]=="R02" and x["arm"]=="D")); d["timeline"][-1]["load_status"]=4
        f=copy.deepcopy(next(x for x in self.rows if x["scenario_id"]=="R03" and x["arm"]=="F")); f["timeline"][-1]["load_status"]=1
        order=copy.deepcopy(next(x for x in self.rows if x["scenario_id"]=="R06" and x["arm"]=="F")); order["timeline"][-1]["load_status"]=3
        for row in (d,f,order): self.assertEqual("COUNTEREXAMPLE",audit_record(row)["status"])
    def test_single_run_indeterminate_and_cli_protocol(self):
        self.assertEqual("INDETERMINATE",summarize(self.rows,[safety_signature(self.rows)])["decision"])
        p=subprocess.run([sys.executable,"-m","experiments.exp029","--protocol-check"],check=True,capture_output=True,text=True); self.assertIn("EXP-029",p.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable,"-m","experiments.exp029","--runs","1","--out",tmp],check=True,capture_output=True)
            self.assertEqual("INDETERMINATE",json.loads((Path(tmp)/"summary.json").read_text())["decision"])

if __name__=="__main__": unittest.main()
