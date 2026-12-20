"""Small counterexamples validate policy semantics, not a desired winner."""
import unittest

from experiments.exp002_robustness import (POLICIES, SEEDS, interval,
                                          simulate, workload)


class RobustnessTests(unittest.TestCase):
    def test_gdsf_rejected_candidate_keeps_entire_cache_and_clock(self):
        # Candidate 2 first selects object 0, then itself; object 0 must survive.
        for policy in ("gdsf_1998", "gdsf_avoided"):
            r = simulate([0, 1, 2, 0, 1], [1, 1, 2], [9, 99, 49], 2, policy)
            self.assertEqual(r["total_cost"], 162)
            self.assertEqual(r["final_resident"], [0, 1])
            self.assertEqual(r["admission_bypasses"], 1)
            self.assertEqual(r["final_inflation"], 0)

    def test_gdsf_candidate_priority_uses_pre_eviction_clock(self):
        r = simulate([0, 1], [1, 1], [9, 19], 1, "gdsf_1998", debug=True)
        self.assertEqual(r["final_inflation"], 10)
        self.assertEqual(r["resident_details"][1]["priority"], 20)

    def test_forced_gdsf_variant_clock_never_moves_backwards(self):
        args = ([1, 1, 1], [99, 9, 1], 1, "gdsf_always")
        before = simulate([0, 0, 1], *args)
        after = simulate([0, 0, 1, 2], *args)
        self.assertEqual(before["final_inflation"], 198)
        self.assertEqual(after["final_inflation"], 207)

    def test_shared_gate_gdsf_variant_clock_never_moves_backwards(self):
        trace = [0, 0] + [1, 2] * 30
        clocks = [simulate(trace[:n], [1, 1, 1], [99, 9, 9], 1,
                           "gdsf_gate_250")["final_inflation"]
                  for n in range(1, len(trace) + 1)]
        self.assertEqual(clocks, sorted(clocks))

    def test_gdsf_frequency_resets_on_readmission(self):
        r = simulate([0, 0, 1, 0], [1, 1], [9, 29], 1, "gdsf_1998", debug=True)
        self.assertEqual(r["resident_details"][0]["frequency"], 1)
        self.assertEqual(r["resident_details"][0]["priority"], 30)
        self.assertEqual(r["final_inflation"], 30)

    def test_all_policies_budget_and_oversize_invariant(self):
        for policy in POLICIES:
            with self.subTest(policy=policy):
                r = simulate([0, 1, 0], [2, 3], [9, 99], 2, policy)
                self.assertEqual(r["total_cost"], 111)
                self.assertEqual(r["peak_payload_units"], 2)
                self.assertEqual(r["final_resident"], [0])
                self.assertEqual(r["oversized_bypasses"], 1)

    def test_common_admission_gate_preserves_all_victims(self):
        for policy in ("gdsf_gate_250", "value_gate_250"):
            r = simulate([0, 1, 2, 0, 1], [1, 1, 2], [99, 99, 149], 2, policy)
            self.assertEqual(r["total_cost"], 352)
            self.assertEqual(r["admission_bypasses"], 1)
            self.assertEqual(r["final_resident"], [0, 1])

    def test_empty_and_zero_capacity(self):
        for policy in POLICIES:
            self.assertEqual(simulate([], [1], [9], 0, policy)["total_cost"], 0)
            r = simulate([0, 0], [1], [9], 0, policy)
            self.assertEqual((r["total_cost"], r["oversized_bypasses"]), (20, 2))

    def test_invalid_inputs(self):
        cases = [([0], [0], [9], 1, "lru"),
                 ([0], [1], [float("nan")], 1, "lru"),
                 ([1], [1], [9], 1, "lru"),
                 ([0], [1], [9], -1, "lru"),
                 ([0], [1], [9], True, "lru"),
                 ([0], [1], [9], 1, "typo")]
        for args in cases:
            with self.subTest(args=args), self.assertRaises(ValueError):
                simulate(*args)

    def test_payload_budget_does_not_hide_history_overhead(self):
        trace = list(range(12))
        a = simulate(trace, [1] * 12, [9] * 12, 2, "gdsf_1998")
        b = simulate(trace, [1] * 12, [9] * 12, 2, "value_gate_250")
        self.assertEqual(a["history_records"], 0)
        self.assertEqual(b["history_records"], 12)
        self.assertLessEqual(b["peak_payload_units"], 2)

    def test_protocol_is_deterministic_and_interval_is_not_a_win_test(self):
        self.assertEqual(workload("short_bursts", 1000), workload("short_bursts", 1000))
        i = interval([-0.5] * len(SEEDS))
        self.assertEqual((i["mean"], i["ci95_low"], i["ci95_high"]), (-0.5,) * 3)
        with self.assertRaises(ValueError):
            interval([1, 2])


if __name__ == "__main__":
    unittest.main()
