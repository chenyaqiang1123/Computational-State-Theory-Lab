import csv
import itertools
import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

from experiments.exp018b_019b import records as rec
from experiments.exp018b_019b import retention as rt
from experiments.exp018b_019b import training as tr
from experiments.exp018b_019b.__main__ import generate


def sample(codes, ends=None):
    return rec.Trace(
        "sample",
        b"x" * 32,
        ends or tuple((i + 1) * 1000 for i in range(len(codes))),
        tuple(codes),
    )


class Training(unittest.TestCase):
    def test_continue_and_ablate(self):
        model = tr.Model(512, 99)
        model.advance(80)
        frozen = model.freeze()
        expected = model.advance(20)
        duplicate = tr.Model.restore(frozen)
        self.assertEqual(duplicate.advance(20), expected)
        self.assertEqual(duplicate.freeze(), model.freeze())
        for part in tr.OMIT:
            self.assertNotEqual(tr.Model.restore(frozen, part).advance(20), expected)
        with self.assertRaises(ValueError):
            tr.Model.restore(frozen[:-1])

    def test_live_publish_and_faults(self):
        with (
            tempfile.TemporaryDirectory() as d,
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            self.assertTrue(all(tr.faults(d).values()))
            row = tr.trial(Path(d), pool, 512, 8, reverse=True)
            for mode in tr.MODES:
                self.assertTrue(
                    all(
                        row[mode][k]
                        for k in ("unchanged", "continued", "loss_equal", "state_equal")
                    )
                )
                self.assertGreaterEqual(
                    row[mode]["both_ns"],
                    max(row[mode]["stall_ns"], row[mode]["save_ns"]),
                )

    def test_archived_clocks_and_missing_trial(self):
        folder = rec.ROOT / "timing"
        raw = json.loads((folder / "trials.json").read_text())
        self.assertEqual(
            tr.analyze(raw), json.loads((folder / "timings.json").read_text())
        )
        broken = deepcopy(raw)
        broken["rows"].pop()
        with self.assertRaises(ValueError):
            tr.analyze(broken)
        broken = deepcopy(raw)
        broken["rows"][0]["async"]["both_ns"] = 1
        with self.assertRaises(ValueError):
            tr.analyze(broken)
        broken = deepcopy(raw)
        broken["rows"][0]["async"]["loss_equal"] = False
        self.assertFalse(tr.analyze(broken)["H18T_R"])
        broken = deepcopy(raw)
        for row in broken["rows"]:
            row["async"]["stall_ns"] = 1
            row["async"]["load_ns"] = row["sync"]["load_ns"] * 2
        self.assertFalse(tr.analyze(broken)["H18T_P"])


class ArchiveLogic(unittest.TestCase):
    def test_visible_boundaries_and_unknown(self):
        messages = [
            {"role": r, "content": s}
            for r, s in (
                ("user", "start"),
                ("assistant", "一"),
                ("user", "<returncode>-1</returncode>"),
                ("assistant", "two"),
                ("user", "text<returncode>0</returncode>"),
                ("assistant", "three"),
                ("user", "<returncode>+0</returncode>"),
                ("assistant", "four"),
            )
        ]
        rows = rec.derive(messages)
        self.assertEqual([r[1] for r in rows], [-1, None, 0, None])
        self.assertEqual(
            rows[-1][0],
            sum(
                len(
                    json.dumps(
                        [m["role"], m["content"]],
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ).encode()
                )
                + 1
                for m in messages
            ),
        )
        with self.assertRaises(ValueError):
            sample((1, 2), (200, 100))
        with self.assertRaises(ValueError):
            sample((True,))
        with self.assertRaises(ValueError):
            sample((rec.MISSING,))

    def test_threshold_and_unchanged_boundary(self):
        t = sample((0, 1, 0), (6144, 8192, 9400))
        full = rt.capacity(t, 8, "prefix")
        self.assertEqual(full["answered"], 2)
        self.assertEqual(rt.capacity(t, 8, "conditional"), full)
        self.assertGreater(rt.capacity(t, 8, "fixed")["redo"], full["redo"])
        t = sample((0, 1, 0), (6144, 8193, 9400))
        self.assertEqual(rt.capacity(t, 8, "conditional")["answered"], 3)
        self.assertEqual(rt.capacity(t, 8, "conditional")["gaps"], 0)
        many = sample([1] * 70)
        self.assertEqual(rt.capacity(many, 8, "fixed")["answered"], 6 + 32)

    def test_identity_and_wrong_code(self):
        t = sample([1, 0, 1, 0, 1, 0])
        rows = list(t.rows())
        self.assertTrue(all(len(x) == 64 for x in rows))
        self.assertEqual(rec.FORMAT.size, 64)
        p, _ = rt.assess(t, {0: rows[0], 1: rows[1]})
        q, _ = rt.assess(t, {4: rows[4], 5: rows[5]})
        self.assertEqual(len(p), len(q))
        self.assertTrue(q - p)
        self.assertEqual(rt.lookup(None, t.origin, 0)[0], "unknown")
        self.assertEqual(rt.lookup(rows[1], t.origin, 0)[0], "rejected")
        self.assertEqual(rt.lookup(rows[0], b"y" * 32, 0)[0], "rejected")
        self.assertEqual(rt.lookup(rows[0][:-1], t.origin, 0)[0], "rejected")
        self.assertEqual(
            rt.assess(t, {0: next(sample([0]).rows()), 1: rows[1]}), (set(), 1)
        )

    def test_guard_and_bound_against_exhaustive_sets(self):
        for codes in itertools.product((None, 0, 1), repeat=6):
            trace = sample(codes)
            for b in (2, 3, 4, 5):
                needed = {
                    i for i in range(7 - b, 6) if None not in codes[i - 1 : i + 1]
                }
                opt = 0
                for subset in itertools.combinations(range(6), b):
                    pairs = {
                        i
                        for i in subset
                        if i - 1 in subset and None not in codes[i - 1 : i + 1]
                    }
                    if needed <= pairs:
                        opt = max(
                            opt, sum(codes[i - 1 : i + 1] == (1, 0) for i in pairs)
                        )
                self.assertEqual(rt.ceiling(codes, b), opt)
                bank = {}
                for end, raw in enumerate(trace.rows()):
                    available = set(bank) | {end}
                    bank = rt.append(bank, raw, b, "guarded")
                    self.assertLessEqual(len(bank), b)
                    self.assertLessEqual(set(bank), available)
                    for j in range(max(1, end - b + 2), end + 1):
                        if None not in codes[j - 1 : j + 1]:
                            self.assertTrue({j - 1, j} <= set(bank))
                result = rt.archive(trace, b, "guarded")
                self.assertEqual(result["lost"], 0)
                self.assertLessEqual(result["hits"], opt)

    def test_no_target_is_unresolved(self):
        x = rt.evaluate(sample([0, 0, None]))
        x["known"] = 2
        self.assertIsNone(rt.verdict(x)["H19B"])


class Rebuild(unittest.TestCase):
    def test_all_inputs_and_all_panels(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "replay"
            generate(rec.ROOT / "inputs", out)
            for name in ("summary.json", "tasks.csv"):
                self.assertEqual(
                    (out / name).read_bytes(),
                    (rec.ROOT / "results" / name).read_bytes(),
                )

    def test_task_aggregation(self):
        folder = rec.ROOT / "results"
        report = json.loads((folder / "summary.json").read_text())
        with (folder / "tasks.csv").open() as f:
            rows = list(csv.DictReader(f))
        for name, x in report["panels"].items():
            subset = [r for r in rows if r["model"] == name]
            self.assertEqual(len(subset), 500)
            self.assertEqual(len({r["task"] for r in subset}), 500)
            for field in ("calls", "known", "targets", "upper"):
                target = x[field] if field != "upper" else x["upper"]["8"]
                self.assertEqual(sum(int(r[field]) for r in subset), target)
            for group in ("receipts", "pages"):
                for label, values in x[group].items():
                    cap, arm = label.split("/")
                    if cap != ("8" if group == "receipts" else "32"):
                        continue
                    for key, num in values.items():
                        self.assertEqual(
                            sum(int(r[f"{arm}_{key}"]) for r in subset), num
                        )
            for r in subset:
                self.assertEqual(r["conditional_redo"], r["prefix_redo"])
                self.assertEqual(int(r["guarded_lost"]), 0)
                self.assertLessEqual(int(r["guarded_hits"]), int(r["upper"]))

    @unittest.skipUnless(
        os.getenv("CST_REPLICATION_RAW"),
        "supply the paired raw files for source verification",
    )
    def test_originals(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "new"
            rec.extract(Path(os.environ["CST_REPLICATION_RAW"]), out)
            for name in rec.MODELS:
                f = name + ".jsonl"
                self.assertEqual(
                    (out / f).read_bytes(), (rec.ROOT / "inputs" / f).read_bytes()
                )
