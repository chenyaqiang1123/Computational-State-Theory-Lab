import json
import unittest

from experiments.exp018b_019b.diagnose import analyze, contrast
from experiments.exp018b_019b.records import ROOT, Trace


class Diagnostic(unittest.TestCase):
    def test_missing_steps_never_join(self):
        trace = Trace("small", bytes(32), (50, 100, 150), (1, None, 0))
        counts, _ = contrast(trace)
        self.assertEqual(counts["known_tail_hits"], 0)
        self.assertEqual(counts["known_tail_pairs"], 0)

    def test_posthoc_archive(self):
        r = analyze()
        self.assertEqual(r, json.loads((ROOT / "results/posthoc.json").read_text()))
        for p in r["panels"].values():
            s = p["counts"]
            self.assertEqual(s["known_tail_lost"], 0)
            self.assertEqual(s["more"] + s["same"] + s["less"], 500)
            self.assertEqual(
                s["extra_hits"] - s["missed_hits"],
                s["guarded_hits"] - s["known_tail_hits"],
            )
            e = p["same_count_other_questions"]
            if e:
                self.assertEqual(len(e["tail"]), len(e["transitions_first"]))
                self.assertNotEqual(e["tail"], e["transitions_first"])
