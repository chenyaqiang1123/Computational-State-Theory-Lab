import copy, json, subprocess, sys, tempfile, unittest
from pathlib import Path
from experiments.exp024.audit import summarize
from experiments.exp024.harness import run_all

ROOT=Path(__file__).parents[1]; RESULTS=ROOT/"experiments"/"exp024"/"results"
class Exp024Tests(unittest.TestCase):
    def rows(self): return [json.loads(x) for x in (RESULTS/"raw.jsonl").read_text().splitlines()]
    def test_archive_and_oracles(self):
        rows=self.rows(); self.assertEqual(72,len(rows)); by={(r["scenario_id"],r["strategy"]):r for r in rows}
        oracle={("S02","Q3"):("blocked",1),("S04","Q3"):("WVR",1),("S07","Q3"):("blocked",1),
                ("S09","Q3"):("WVR",1),("S10","Q1"):("MI",1),("S10-M","Q1"):("MI",0),
                ("S06","Q3"):("DP",0),("S06","Q0"):("DP",1),("S12","Q2"):("WV",1)}
        for cell,(key,value) in oracle.items(): self.assertEqual(value,by[cell]["observed"][key])
        self.assertEqual(1,by[("S08","Q0")]["lease_metrics"]["lease_resurrected"])
        self.assertEqual(1,by[("S09","Q0")]["lease_metrics"]["reaped"])
    def test_raw_recomputation_invariants(self):
        for r in self.rows():
            self.assertTrue(all(r["invariants"].values())); self.assertEqual(r["expected"],r["observed"])
            self.assertEqual(r["expected_lease_metrics"],r["lease_metrics"])
    def test_mutation_is_counterexample(self):
        rows=copy.deepcopy(self.rows()); rows[0]["observed"]["WVR"]+=1
        self.assertEqual("COUNTEREXAMPLE",summarize(rows,["x","x"])["decision"])
    def test_protocol_check(self):
        p=subprocess.run([sys.executable,"-m","experiments.exp024","--protocol-check"],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(0,p.returncode,p.stderr)
    def test_cleanup(self):
        with tempfile.TemporaryDirectory() as parent:
            old=tempfile.tempdir; tempfile.tempdir=parent
            try: self.assertEqual(72,len(run_all()))
            finally: tempfile.tempdir=old
            self.assertEqual([],list(Path(parent).iterdir()))
if __name__=="__main__": unittest.main()
