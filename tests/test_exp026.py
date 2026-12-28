import copy, json, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

from experiments.exp026.audit import audit_record, summarize
from experiments.exp026.harness import SCRIPTS, run_all, run_cell

ROOT=Path(__file__).parents[1]
RESULTS=ROOT/"experiments"/"exp026"/"results"
KEYS=("rows","WP","WV","WVR","DP","DW","ESC_ns","blocked","MI","FR","hit","restore_ok","rejected","revoked_delivered","lease_resurrected","effective_extension_ns","reaped","token_present_final","lease_valid_post_rollback","revocation_invisible_again","auth_obs_push_ns","lease_obs_push_ns","pre_issuance_ok","restart_count")
R01_N=(1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,0)
R02=(1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0,1)
R04_Q0=(2,2,1,1,1,1,0,0,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0,1)
R05=(1,0,0,0,0,0,0,0,0,0,0,1,0,0,0,0,0,1,0,0,0,0,0,1)

class Exp026Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.rows=[json.loads(x) for x in (RESULTS/"raw.jsonl").read_text().splitlines()]
  cls.by={(r["scenario_id"],r["arm"],r["strategy"]):r for r in cls.rows}
 def values(self, cell): return tuple(self.by[cell]["observed"][k] for k in KEYS)
 def test_archive_and_independent_oracles(self):
  self.assertEqual((96,96),(len(self.rows),len(self.by)))
  self.assertEqual(R01_N,self.values(("R01","N","Q0")))
  for arm in ("N","A","L","AL"):
   for q in ("Q0","Q1","Q2","Q3"):
    self.assertEqual(R02,self.values(("R02",arm,q)))
    self.assertEqual(R05,self.values(("R05",arm,q)))
  for arm in ("N","A","L","AL"): self.assertEqual(R04_Q0,self.values(("R04",arm,"Q0")))
 def test_all_cells_recomputed_and_r06_equals_r01(self):
  for row in self.rows:
   recomputed=audit_record(row)
   self.assertEqual(row["expected"],recomputed["observed"])
   self.assertEqual("PASS",recomputed["status"])
  for arm in ("N","A","L","AL"):
   for q in ("Q0","Q1","Q2","Q3"):
    self.assertEqual(self.values(("R01",arm,q))[:-1],self.values(("R06",arm,q))[:-1])
 def test_restart_position_mutation_is_counterexample(self):
  mutated=list(SCRIPTS["R02"]); mutated.remove(("restart",)); mutated.insert(-1,("restart",))
  with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(SCRIPTS,{"R02":mutated}):
   row=run_cell("R02","A","Q0",Path(tmp))
  self.assertEqual(0,row["observed"]["WVR"]); self.assertEqual("COUNTEREXAMPLE",row["status"])
 def test_manager_clock_not_repointed_mutation(self):
  # A retained old lease high-water is modeled by deleting restart from actions/runtime.
  mutated=[a for a in SCRIPTS["R04"] if a != ("restart",)]
  with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(SCRIPTS,{"R04":mutated}):
   row=run_cell("R04","L","Q0",Path(tmp))
  self.assertEqual(0,row["observed"]["lease_resurrected"]); self.assertEqual("COUNTEREXAMPLE",row["status"])
 def test_restart_count_and_snapshot_mutations(self):
  count=copy.deepcopy(self.by[("R02","N","Q0")]); count["actions"]=[]
  self.assertEqual("COUNTEREXAMPLE",audit_record(count)["status"])
  snapshot=copy.deepcopy(self.by[("R01","A","Q0")]); snapshot["timeline"][-1]["lease_rows_snapshot"]=[]
  self.assertEqual("COUNTEREXAMPLE",audit_record(snapshot)["status"])
 def test_expected_mutation_and_one_run(self):
  rows=copy.deepcopy(self.rows); rows[0]["expected"]["WVR"]+=1
  self.assertEqual("COUNTEREXAMPLE",summarize(rows,["same","same"])["decision"])
  self.assertEqual("INDETERMINATE",summarize(self.rows,["one"])["decision"])
 def test_hypotheses_costs_and_protocol_check(self):
  summary=summarize(self.rows,["same","same"])
  self.assertEqual(["支持"]*4,[summary[k] for k in ("H26a","H26b","H26c","H26d")])
  p=subprocess.run([sys.executable,"-m","experiments.exp026","--protocol-check"],cwd=ROOT,capture_output=True,text=True)
  self.assertEqual(0,p.returncode,p.stderr)
 def test_temp_cleanup(self):
  with tempfile.TemporaryDirectory() as parent:
   old=tempfile.tempdir; tempfile.tempdir=parent
   try: self.assertEqual(96,len(run_all()))
   finally: tempfile.tempdir=old
   self.assertEqual([],list(Path(parent).iterdir()))

if __name__=="__main__": unittest.main()
