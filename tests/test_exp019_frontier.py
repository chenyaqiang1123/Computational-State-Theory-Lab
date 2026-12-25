import itertools
import json
import unittest

from experiments.exp017_019.frontier import ROOT, best, report


class ExactBound(unittest.TestCase):
    def test_every_five_turn_pattern(self):
        for codes in itertools.product((None, 0, 1), repeat=5):
            for b in (0, 1, 2, 3, 4, 5):
                candidates = []
                for idx in itertools.combinations(range(5), b):
                    pairs = [
                        (codes[j - 1], codes[j])
                        for j in idx
                        if j > 0
                        and j - 1 in idx
                        and None not in (codes[j - 1], codes[j])
                    ]
                    candidates.append((pairs.count((1, 0)), len(pairs), idx))
                for floor in range(5):
                    feasible = [row for row in candidates if row[1] >= floor]
                    if feasible:
                        self.assertEqual(best(codes, b, floor), max(feasible))
                    else:
                        with self.assertRaises(ValueError):
                            best(codes, b, floor)

    def test_archive(self):
        self.assertEqual(
            report(), json.loads((ROOT / "results/posthoc.json").read_text())
        )
