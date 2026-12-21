import json
import tempfile
import unittest
from pathlib import Path

from experiments.exp014b.replay import Read
from experiments.exp016.evidence import (
    FILES,
    ROOT,
    diagnose,
    integrity,
    prefix_comparison,
    regret,
)


class PostHocEvidence(unittest.TestCase):
    def test_recreate_attribution_and_witnesses(self):
        record = json.loads((ROOT / "results/evidence.json").read_text())
        self.assertEqual(diagnose(), record)
        self.assertEqual(
            integrity(ROOT.parent, record["input_sha256"])["status"], "matched"
        )
        for row in record["agent16"]["regret"].values():
            self.assertEqual(
                row["cost_milli"] - row["lower_milli"],
                row["selection_milli"] + row["delay_milli"],
            )

    def test_unknown_and_stale_are_not_confirmed(self):
        saved = json.loads((ROOT / "results/evidence.json").read_text())["input_sha256"]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.assertEqual(integrity(root, saved)["status"], "unknown")
            f = root / FILES[0]
            f.parent.mkdir()
            f.write_text("different evidence")
            result = integrity(root, saved)
            self.assertEqual(result["status"], "changed")
            self.assertEqual(result["changed"], [FILES[0]])
            self.assertEqual(len(result["missing"]), len(FILES) - 1)

    def test_equal_length_is_not_prefix_identity(self):
        result = prefix_comparison([[(0, 4, 0, 0), (1, 4, 0, 0)]])
        self.assertEqual(result["overstated_blocks"], 3)

    def test_independent_selection_and_delay_costs(self):
        rows = [
            Read(0, 1, 0, 1, 1, [0]),
            Read(1, 2, 0, 1, 1, [1]),
            Read(2, 1, 0, 2, 3, [2, 3]),
            Read(3, 1, 0, 3, 4, [4]),
        ]
        self.assertEqual(regret(rows, {2: 1}, 1, 500)["selection_milli"], 3000)
        self.assertEqual(regret(rows, {1: 2}, 1, 500)["delay_milli"], 2000)
        with self.assertRaises(ValueError):
            regret(rows, {2: 0}, 1, 500)
        with self.assertRaises(ValueError):
            regret(rows, {1: 1}, 1, 500)
