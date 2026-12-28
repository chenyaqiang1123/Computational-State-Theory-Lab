import copy
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from experiments.exp028.__main__ import paired_exp027
from experiments.exp028.audit import audit_record, safety_signature, summarize, validate_store
from experiments.exp028.harness import EXPECTATIONS, T0, run_all, run_cell


def checksum(value):
    return hashlib.sha256(f"combined:{value}:1".encode()).hexdigest()


class Exp028Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows=run_all()
        cls.archived_rows=[json.loads(line) for line in (Path(__file__).parents[1]/"experiments/exp028/results/raw.jsonl").read_text().splitlines()]

    def summary(self, rows=None):
        rows=rows or self.rows
        return summarize(rows,[safety_signature(rows)]*2,paired_exp027(rows))

    def test_full_oracle_and_decomposition(self):
        self.assertEqual(96,len(self.rows))
        for r in self.rows:
            self.assertEqual(EXPECTATIONS[r["scenario_id"]][r["arm"]][r["strategy"]],list(r["observed"].values()))
            self.assertEqual("PASS",r["status"])
        s=self.summary()
        self.assertEqual(("PASS","支持","支持","支持","支持"),(s["decision"],s["H30a"],s["H30b"],s["H30c"],s["H30d"]))
        self.assertEqual([24,24,20,0],[s["S28_decomposition"][a]["WVR"] for a in "NMDF"])
        self.assertEqual((60,68,48),(s["S28_decomposition"]["F"]["refused_steps"],s["S28_decomposition"]["D"]["persist_writes"],s["S28_decomposition"]["F"]["persist_writes"]))

    def test_validation_codes_and_frozen_order(self):
        b={"exists":True,"watermark":[100_900_000_000],"meta":{"commit":"committed","version":"1","checksum":checksum(100_900_000_000),"gen":"2"},"epoch":2}
        cases=[(b,1),({"exists":False},2),({**b,"watermark":[-1]},3),({**b,"meta":{**b["meta"],"gen":"0"}},4),({**b,"meta":{}},5),({**b,"meta":{**b["meta"],"version":"99"}},6),({**b,"watermark":None,"meta":{}},2)]
        for capture,code in cases: self.assertEqual(code,validate_store(capture))
        bad=copy.deepcopy(b); bad["meta"]["checksum"]="0"*64
        self.assertEqual(3,validate_store(bad))
        r=next(x for x in self.rows if x["scenario_id"]=="R03" and x["arm"]=="D")
        self.assertEqual(3,next(e for e in r["timeline"] if e["op"]=="restart")["load_status"])

    def test_real_sqlite_store_and_mutations(self):
        prefixes={"R02":("78731eab",None),"R03":("78731eab","8bcfc167"),"R04":("78731eab","965aa71b"),"R05":("78731eab","33219fda"),"R06":("8ef58a5a","9adb63f4")}
        is_digest=lambda value: isinstance(value,str) and len(value)==64 and all(c in "0123456789abcdef" for c in value)
        for sid in ("R01","R02","R03","R04","R05","R06"):
            with self.subTest(sid=sid), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp); r=run_cell(sid,"F","Q0",root); restart=next(e for e in r["timeline"] if e["op"]=="restart")
                self.assertIn("load_value",restart)
                if sid=="R02":
                    self.assertFalse((root/"watermark.db").exists()); self.assertIsNone(restart["store_digest"])
                else:
                    self.assertTrue((root/"watermark.db").exists())
                    self.assertEqual(hashlib.sha256((root/"watermark.db").read_bytes()).hexdigest(),restart["store_digest"])
                    with sqlite3.connect(root/"watermark.db") as db:
                        self.assertTrue(db.execute("SELECT 1 FROM sqlite_master WHERE name='watermark'").fetchone())
                if sid!="R01":
                    mutation=next(e for e in r["timeline"] if e["op"]=="mutate")
                    self.assertTrue(is_digest(mutation["digest_before"]))
                    if sid=="R02": self.assertIsNone(mutation["digest_after"])
                    else:
                        self.assertTrue(is_digest(mutation["digest_after"]))
                        self.assertNotEqual(mutation["digest_before"],mutation["digest_after"])
                        self.assertEqual(mutation["digest_after"],restart["store_digest"])
        for sid in prefixes:
            evidence=[]
            for arm in "DF":
                r=next(x for x in self.rows if x["scenario_id"]==sid and x["arm"]==arm and x["strategy"]=="Q0")
                mutation=next(e for e in r["timeline"] if e["op"]=="mutate")
                evidence.append((mutation["digest_before"],mutation["digest_after"]))
            self.assertEqual(evidence[0],evidence[1])
            evidence=[]
            for arm in "DF":
                r=next(x for x in self.archived_rows if x["scenario_id"]==sid and x["arm"]==arm and x["strategy"]=="Q0")
                mutation=next(e for e in r["timeline"] if e["op"]=="mutate")
                restart=next(e for e in r["timeline"] if e["op"]=="restart")
                self.assertEqual(prefixes[sid][0],mutation["digest_before"][:8])
                self.assertEqual(prefixes[sid][1],None if mutation["digest_after"] is None else mutation["digest_after"][:8])
                self.assertEqual(mutation["digest_after"],restart["store_digest"])
                evidence.append((mutation["digest_before"],mutation["digest_after"]))
            self.assertEqual(evidence[0],evidence[1])

    def test_fail_open_closed_and_write_recompute_tamper(self):
        for r in self.rows:
            if r["scenario_id"]!="R01" and r["arm"]=="D": self.assertEqual((1,1),(r["observed"]["fail_open"],r["observed"]["WVR"]))
            if r["scenario_id"]!="R01" and r["arm"]=="F": self.assertEqual((1,0,3),(r["observed"]["startup_refused"],r["observed"]["WVR"],r["observed"]["refused_steps"]))
        r=copy.deepcopy(next(x for x in self.rows if x["scenario_id"]=="R02" and x["arm"]=="D"))
        for e in r["timeline"]:
            if e["op"] in ("mutate","restart"): break
            e["auth_ns"]=T0
        self.assertNotEqual(r["expected"]["persist_writes"],audit_record(r)["observed"]["persist_writes"])

    def test_digest_snapshot_and_expectation_tamper(self):
        r=copy.deepcopy(next(x for x in self.rows if x["scenario_id"]=="R04" and x["arm"]=="D"))
        next(x for x in r["timeline"] if x["op"]=="mutate")["digest_after"]="0"*64
        self.assertEqual("COUNTEREXAMPLE",audit_record(r)["status"])
        rows=copy.deepcopy(self.rows); rows[0]["expected"]["rows"]+=1
        self.assertEqual("COUNTEREXAMPLE",self.summary(rows)["decision"])

    def test_exp027_pairing_and_independent_hypotheses(self):
        self.assertEqual({"count":20,"matched":20,"mismatches":[]},paired_exp027(self.rows))
        rows=copy.deepcopy(self.rows); target=next(r for r in rows if r["scenario_id"]=="R02" and r["arm"]=="D" and r["strategy"]=="Q0")
        target["observed"]["fail_open"]=0
        s=self.summary(rows)
        self.assertEqual("反例",s["H30b"]); self.assertEqual("支持",s["H30d"])

    def test_cli_single_run_indeterminate(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable,"-m","experiments.exp028","--runs","1","--out",tmp],check=True,capture_output=True,text=True)
            self.assertEqual("INDETERMINATE",json.loads((Path(tmp)/"summary.json").read_text())["decision"])


if __name__=="__main__": unittest.main()
