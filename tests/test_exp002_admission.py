import unittest

from experiments.check_results import check
from experiments.exp002 import run
from experiments.exp002_admission import simulate


class AdmissionTests(unittest.TestCase):
    def test_counterexample_both_rankings(self):
        trace, sizes, costs = [0, 0, 0, 1, 0], [1, 1], [100, 10]
        self.assertEqual(sum(run(trace, sizes, costs, 1, "value")), 212)
        for rank in ("cst", "gdsf"):
            with self.subTest(rank=rank):
                forced, count = simulate(trace, sizes, costs, 1, rank, "always")
                gated, bypassed = simulate(trace, sizes, costs, 1, rank, "shared_gate")
                self.assertEqual((sum(forced), count), (212, 0))
                self.assertEqual((sum(gated), bypassed), (113, 1))

    def test_bypass_keeps_entire_victim_set(self):
        for rank in ("cst", "gdsf"):
            with self.subTest(rank=rank):
                costs, bypassed = simulate(
                    [0, 1, 2, 0, 1], [1, 1, 2], [100, 100, 150],
                    2, rank, "shared_gate"
                )
                self.assertEqual((sum(costs), bypassed), (352, 1))

    def test_gate_admits_new_valuable_and_oversize_is_not_eviction(self):
        for rank in ("cst", "gdsf"):
            with self.subTest(rank=rank):
                costs, bypassed = simulate(
                    [0, 1, 2, 1], [1, 1, 2], [10, 100, 1000],
                    1, rank, "shared_gate"
                )
                self.assertEqual((sum(costs), bypassed), (1111, 0))

    def test_snapshot_checker_flags_regressions(self):
        check({"x": [1, 2.0]}, {"x": [1, 2.0 + 1e-13]})
        for actual in ({"x": [1, 2.001]}, {"x": [True, 2]}, {"x": []}, {"y": []}):
            with self.subTest(actual=actual), self.assertRaises(ValueError):
                check({"x": [1, 2]}, actual)
