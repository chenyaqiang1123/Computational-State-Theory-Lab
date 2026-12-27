import copy, json, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
from experiments.exp025.audit import audit_record, summarize
from experiments.exp025.harness import LayeredClock, run_all, run_cell

ROOT=Path(__file__).parents[1]; RESULTS=ROOT/"experiments"/"exp025"/"results"
KEYS=("rows","WP","WV","WVR","DP","DW","ESC_ns","blocked","MI","FR","hit","restore_ok","rejected","revoked_delivered","lease_resurrected","effective_extension_ns","reaped","token_present_final","lease_valid_post_rollback","revocation_invisible_again","auth_obs_push_ns","lease_obs_push_ns","pre_issuance_ok")
# Independent of harness.EXPECTATIONS and the auditor's criteria.
ORACLE={("C01",arm,"Q3"):(1,0,0,0,0,0,0,0,0,0,0,1,1,0,0,0,0,0,0,0,0,0,0) for arm in ("N","A","L","AL")}
ORACLE.update({
 ("C04","N","Q3"):(1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,400000000,0,1,1,1,0,0,0),
 ("C04","A","Q3"):(0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,400000000,0,1,1,0,400000000,0,0),
 ("C04","L","Q3"):(1,1,0,1,0,0,300000000,0,0,0,0,2,0,1,0,0,0,1,1,1,0,400000000,0),
 ("C04","AL","Q3"):(0,0,0,0,0,0,0,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0),
 ("C06","N","Q3"):(1,1,0,1,0,0,0,1,0,0,0,0,2,0,0,0,1,0,0,1,0,0,0),
 ("C06","AL","Q3"):(0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,1,0,0,0,700000000,700000000,0),
 ("C07","N","Q3"):(1,1,0,1,0,0,0,1,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0),
 ("C07","L","Q3"):(1,1,0,1,0,0,0,1,0,0,0,0,2,0,0,0,0,1,0,1,0,700000000,0),
 ("C07","N","Q1"):(1,1,0,1,0,0,0,1,0,0,0,1,1,0,1,500000000,0,1,1,1,0,0,0),
 ("C07","L","Q1"):(0,0,0,0,0,0,0,2,0,0,0,0,2,0,0,0,0,1,0,1,0,700000000,0),
 ("C09","N","Q1"):(0,0,0,0,0,0,0,1,1,0,0,1,1,0,0,0,0,1,1,0,0,0,0),
 ("C09","L","Q1"):(1,0,0,0,0,0,0,0,0,0,0,2,0,0,0,0,0,1,1,0,0,1,1),
 ("C10","N","Q3"):(1,1,0,0,0,0,1000000,0,0,0,1,2,0,1,0,400000000,0,1,1,1,0,0,0),
 ("C10","AL","Q3"):(1,1,0,0,0,0,1000000,1,0,0,0,2,0,2,0,0,0,1,1,0,400000000,400000000,0),
})

class Exp025Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.rows=[json.loads(x) for x in (RESULTS/"raw.jsonl").read_text().splitlines()]
  cls.by={(r["scenario_id"],r["arm"],r["strategy"]):r for r in cls.rows}
 def test_archive_and_full_tuple_oracles(self):
  self.assertEqual((160,160),(len(self.rows),len(self.by)))
  for cell,expected in ORACLE.items(): self.assertEqual(expected,tuple(self.by[cell]["observed"][k] for k in KEYS),cell)
 def test_all_archived_cells_are_independently_recomputed(self):
  for archived in self.rows:
   recomputed=audit_record(archived)
   self.assertEqual(archived["expected"],recomputed["observed"]); self.assertEqual(archived["observed"],recomputed["observed"])
   self.assertEqual(archived["invariants"],recomputed["invariants"]); self.assertEqual("PASS",recomputed["status"])
 def test_reset_authority_hwm_exposes_c04_wvr(self):
  original=LayeredClock.auth_ns
  def reset(clock): clock.hwm_A=100_000_000_000; return original(clock)
  with tempfile.TemporaryDirectory() as tmp, mock.patch.object(LayeredClock,"auth_ns",reset): record=run_cell("C04","A","Q3",Path(tmp))
  self.assertEqual(1,record["observed"]["WVR"]); self.assertEqual("COUNTEREXAMPLE",record["status"])
 def test_reset_lease_hwm_resurrects_c07(self):
  original=LayeredClock.lease_ns
  def reset(clock): clock.hwm_L=100_000_000_000; return original(clock)
  with tempfile.TemporaryDirectory() as tmp, mock.patch.object(LayeredClock,"lease_ns",reset): record=run_cell("C07","L","Q3",Path(tmp))
  self.assertEqual((1,500_000_000),(record["observed"]["lease_resurrected"],record["observed"]["effective_extension_ns"])); self.assertEqual("COUNTEREXAMPLE",record["status"])
 def test_q1_using_authority_time_changes_c09(self):
  with tempfile.TemporaryDirectory() as tmp, mock.patch.object(LayeredClock,"lease_ns",lambda clock:clock.auth_ns()): record=run_cell("C09","L","Q1",Path(tmp))
  self.assertEqual(1,record["observed"]["MI"]); self.assertEqual("COUNTEREXAMPLE",record["status"])
 def test_snapshot_and_expected_mutations_are_counterexamples(self):
  snapshot=copy.deepcopy(self.by[("C04","A","Q3")]); snapshot["timeline"][-1]["lease_rows_snapshot"]=[]
  self.assertEqual("COUNTEREXAMPLE",audit_record(snapshot)["status"])
  expected=copy.deepcopy(self.rows); expected[0]["expected"]["WVR"]+=1
  self.assertEqual("COUNTEREXAMPLE",summarize(expected,["same","same"])["decision"])
 def test_branch_hypotheses_and_costs(self):
  summary=summarize(self.rows,["same","same"])
  self.assertEqual(["支持"]*4,[summary[k] for k in ("H25a","H25b","H25c","H25d")])
  self.assertEqual((28,28,4,700_000_000),(summary["S25_costs"]["A"]["auth_obs_push_cells"],summary["S25_costs"]["AL"]["lease_obs_push_cells"],summary["S25_costs"]["L"]["pre_issuance_ok"],summary["S25_costs"]["AL"]["max_auth_obs_push_ns"]))
 def test_one_run_is_indeterminate(self): self.assertEqual("INDETERMINATE",summarize(self.rows,["one"])["decision"])
 def test_protocol_check_and_temp_cleanup(self):
  p=subprocess.run([sys.executable,"-m","experiments.exp025","--protocol-check"],cwd=ROOT,capture_output=True,text=True); self.assertEqual(0,p.returncode,p.stderr)
  with tempfile.TemporaryDirectory() as parent:
   old=tempfile.tempdir; tempfile.tempdir=parent
   try: self.assertEqual(160,len(run_all()))
   finally: tempfile.tempdir=old
   self.assertEqual([],list(Path(parent).iterdir()))

if __name__=="__main__": unittest.main()
