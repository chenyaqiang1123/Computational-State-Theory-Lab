import json
import mmap
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from experiments.exp015.analyze import analyze, forecast, price
from experiments.exp015.measure import RAW, STRIDE, flash_chunk, payload, roundtrip

ROOT = Path(__file__).resolve().parents[1] / "experiments/exp015/results"


class PhysicalCost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads((ROOT / "rounds.json").read_text())

    def test_all_cells_and_verdict(self):
        report = analyze(self.raw)
        self.assertEqual(report, json.loads((ROOT / "summary.json").read_text()))
        self.assertEqual(price(), 549)
        self.assertFalse(report["H15a"])
        self.assertFalse(report["H15b"])
        self.assertEqual(
            [flash_chunk(n)["six_chunks_B"] for n in (RAW - 1, RAW)],
            [168 * 1024, 192 * 1024],
        )

    def test_reject_incomplete_or_corrupt_samples(self):
        for kind in ("duplicate", "duration", "codec", "trips"):
            r = deepcopy(self.raw)
            p = r["paths"]["direct"]
            if kind == "duplicate":
                p["io"][0] = p["io"][1]
            elif kind == "duration":
                p["io"][0][-1] = 0
            elif kind == "codec":
                p["trips"][0][-2] = p["trips"][0][-1]
            else:
                p["trips"].pop()
            with self.assertRaises(ValueError):
                analyze(r)

    def test_held_out_means_held_out(self):
        times = {x: 1200 + 2 * x for x in (4, 16, 28, 32, 64, 128)}
        a = forecast(times)
        times[32] = 1
        b = forecast(times)
        self.assertEqual(a["affine_ns"], 1264)
        self.assertTrue(a["passed"])
        for k in ("affine_ns", "pure_ns", "intercept_ns", "ns_per_KiB"):
            self.assertEqual(a[k], b[k])
        self.assertFalse(b["passed"])

    def test_real_bytes_round_trip(self):
        with (
            tempfile.TemporaryFile() as file,
            mmap.mmap(-1, STRIDE) as src,
            mmap.mmap(-1, STRIDE) as dst,
        ):
            for kind in ("periodic", "random"):
                for codec in (False, True):
                    n, _, _ = roundtrip(file.fileno(), payload(kind), codec, src, dst)
                    self.assertGreater(n, 0)
                    self.assertLessEqual(n, STRIDE)
                    if not codec:
                        self.assertEqual(n, RAW)
