import copy, tempfile, unittest
from pathlib import Path
from experiments.exp027.audit import safety_signature, summarize
from experiments.exp027.harness import EXPECTATIONS, run_all, run_cell

class Exp027Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows=run_all(); cls.keyed={(r["scenario_id"],r["arm"],r["strategy"]):r for r in cls.rows}
    def test_all_80_cells_match_frozen_oracle(self):
        self.assertEqual(80,len(self.rows))
        for (s,a,q),r in self.keyed.items(): self.assertEqual(EXPECTATIONS[s][a][q],list(r["observed"].values()))
    def test_frozen_decomposition(self):
        s=summarize(self.rows,[safety_signature(self.rows)]*2)
        self.assertEqual({"N":16,"M":12,"D":0,"W":4},{a:v["WVR"] for a,v in s["S27_decomposition"].items()})
        self.assertEqual({"N":4,"M":4,"D":0,"W":0},{a:v["lease_resurrected"] for a,v in s["S27_decomposition"].items()})
    def test_crash_window_is_auditable(self):
        r=self.keyed[("R04","W","Q0")]; self.assertEqual((1,1),(r["observed"]["WVR"],r["observed"]["persist_lost"]))
        self.assertTrue(any(e["op"]=="crash" for e in r["timeline"]))
    def test_sync_arm_survives_crash(self):
        o=self.keyed[("R04","D","Q0")]["observed"]; self.assertEqual((0,2,1),(o["WVR"],o["persist_writes"],o["loaded_ok"]))
    def test_single_run_is_indeterminate(self):
        self.assertEqual("INDETERMINATE",summarize(self.rows,[safety_signature(self.rows)])["decision"])
    def test_tamper_is_counterexample(self):
        rows=copy.deepcopy(self.rows); rows[0]["expected"]["WVR"]+=1
        self.assertEqual("COUNTEREXAMPLE",summarize(rows,[safety_signature(rows)]*2)["decision"])
    def test_temporary_storage_is_self_contained(self):
        with tempfile.TemporaryDirectory() as tmp:
            r=run_cell("R05","D","Q0",Path(tmp)); self.assertEqual(1,r["observed"]["loaded_ok"]); self.assertTrue((Path(tmp)/"watermark.db").exists())

if __name__=="__main__": unittest.main()
