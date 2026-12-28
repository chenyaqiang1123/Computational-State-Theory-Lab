import copy
import unittest

from experiments.exp028.audit import audit_record, safety_signature, summarize, validate_store
from experiments.exp028.harness import EXPECTATIONS, run_all

class Exp028Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.rows=run_all()

    def test_full_oracle(self):
        self.assertEqual(96,len(self.rows))
        for r in self.rows:
            self.assertEqual(EXPECTATIONS[r["scenario_id"]][r["arm"]][r["strategy"]],list(r["observed"].values()))
            self.assertEqual("PASS",r["status"])

    def test_decomposition(self):
        s=summarize(self.rows,[safety_signature(self.rows)]*2)
        self.assertEqual("PASS",s["decision"])
        self.assertEqual([24,24,20,0],[s["S28_decomposition"][a]["WVR"] for a in "NMDF"])
        self.assertEqual((60,68,48),(s["S28_decomposition"]["F"]["refused_steps"],s["S28_decomposition"]["D"]["persist_writes"],s["S28_decomposition"]["F"]["persist_writes"]))

    def test_validation_codes(self):
        b={"exists":True,"watermark":[100_900_000_000],"meta":{"commit":"committed","version":"1","gen":"2"},"epoch":2}
        cases=[(b,1),({"exists":False},2),({**b,"watermark":[-1]},3),({**b,"meta":{**b["meta"],"gen":"0"}},4),({**b,"meta":{}},5),({**b,"meta":{**b["meta"],"version":"99"}},6)]
        for capture,code in cases: self.assertEqual(code,validate_store(capture))

    def test_fail_open_closed(self):
        for r in self.rows:
            if r["scenario_id"]!="R01" and r["arm"]=="D": self.assertEqual((1,1),(r["observed"]["fail_open"],r["observed"]["WVR"]))
            if r["scenario_id"]!="R01" and r["arm"]=="F": self.assertEqual((1,0,3),(r["observed"]["startup_refused"],r["observed"]["WVR"],r["observed"]["refused_steps"]))

    def test_digest_tamper(self):
        r=copy.deepcopy(next(x for x in self.rows if x["scenario_id"]=="R04" and x["arm"]=="D"))
        e=next(x for x in r["timeline"] if x["op"]=="mutate"); e["digest_after"]=e["digest_before"]
        self.assertEqual("COUNTEREXAMPLE",audit_record(r)["status"])

    def test_expectation_tamper(self):
        rows=copy.deepcopy(self.rows); rows[0]["expected"]["rows"]+=1
        self.assertEqual("COUNTEREXAMPLE",summarize(rows,[safety_signature(rows)]*2)["decision"])

    def test_single_run_indeterminate(self):
        self.assertEqual("INDETERMINATE",summarize(self.rows,[safety_signature(self.rows)])["decision"])

if __name__=="__main__": unittest.main()
