import csv
import itertools
import json
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from random import Random

from experiments.exp014b.replay import PrefixLRU, Read
from experiments.exp014c.__main__ import decide, score
from experiments.exp017_019 import rank, source
from experiments.exp017_019 import retention as rt
from experiments.exp017_019.__main__ import generate
from experiments.exp017_019.source import ROOT, Session, Turn


def sample(codes):
    return Session(
        "sample",
        "01" * 32,
        tuple(Turn(i * 2500, i * 2500 + 2300, 100, c) for i, c in enumerate(codes)),
    )


class Inputs(unittest.TestCase):
    def test_nested_and_literal_status(self):
        tagged = "<returncode>-9</returncode>\n<output>0</output>"
        messages = [
            {"role": "user", "content": "start"},
            {"role": "assistant", "content": "中"},
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": tagged,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
            },
            {"role": "assistant", "content": "try"},
            {"role": "user", "content": "prefix " + tagged},
            {"role": "assistant", "content": "stop"},
        ]
        rows = list(source.parse(messages))
        self.assertEqual([r[3] for r in rows], [-9, None, None])
        self.assertEqual(rows[0][2], 3)
        self.assertEqual(rows[0][1], rows[1][0])
        self.assertEqual(
            rows[-1][1],
            sum(
                1
                + len(
                    json.dumps(
                        [m["role"], m["content"]],
                        separators=(",", ":"),
                        ensure_ascii=False,
                    ).encode()
                )
                for m in messages
            ),
        )

    def test_sessions_never_share_identical_prefix_ids(self):
        series = list(source.schedule([sample([0, 1, 2])] * 2, 2))
        self.assertEqual(len(series), 3)
        paths = [p for _, p in series[2][1]]
        self.assertTrue(set(paths[0]).isdisjoint(paths[1]))
        self.assertEqual(series[1][1][0][1], paths[0][:1])

    def test_invalid_and_unpaired(self):
        with self.assertRaises(ValueError):
            source.validate(Session("ok", "ab" * 32, (Turn(3, 2, 1, None),)))
        with tempfile.TemporaryDirectory() as d:
            for name in source.SLUGS:
                (Path(d) / f"{name}.jsonl").write_text("")
            with self.assertRaisesRegex(ValueError, "paired"):
                source.load(Path(d))


class RankingTests(unittest.TestCase):
    def setUp(self):
        self.reads = [
            Read(0, 0, 9, 1, 11, [0, 1]),
            Read(1, 1, 3, 1, 4, [2]),
            Read(31, 1, 3, 2, 5, [3]),
            Read(32, 0, 9, 2, 17, list(range(4, 10))),
            Read(33, 2, 6, 1, 7, [10]),
            Read(55, 2, 6, 2, 14, list(range(11, 18))),
        ]

    def test_causal_boundary_and_bruteforce(self):
        events = self.reads
        before = rank.snapshot(events[:3], {0, 1, 2})
        self.assertEqual(before, rank.snapshot(events, {0, 1, 2}))
        self.assertEqual(before["weighted"], [1, 0])
        self.assertEqual(before["window_count"], [0, 1])
        self.assertEqual(rank.snapshot(events, {0})["recent"], [0])
        for (b, p), stats in rank.compare(events, {0, 1, 2}, {}):

            def cost(actions, p=p):
                return score(events, actions)["reads"] + len(actions) * p

            best = min(
                cost(dict.fromkeys(keys, 31))
                for n in range(3)
                for keys in itertools.combinations((0, 1), n)
            )
            self.assertEqual(stats["delayed"], best)
            earliest = {0: 0, 1: 1, 2: 33}
            self.assertEqual(
                stats["lower"],
                min(
                    cost({k: earliest[k] for k in pick})
                    for n in range(4)
                    for pick in itertools.combinations(earliest, n)
                ),
            )
            self.assertLess(stats["lower"], stats["delayed"])

    def test_evicted_and_recreated_during_observation(self):
        cache = PrefixLRU(1)
        cache.cache[0] = 2
        rows = [(i, [(2048, (1 if i == 1 else 0,))]) for i in range(33)]
        epoch, live = rank.observe(cache, rows, [0, 0])
        self.assertIn(0, cache.cache)
        self.assertNotIn(0, live)
        self.assertEqual([r.tick for r in epoch.groups[0]], [0])
        self.assertFalse(rank.snapshot(epoch.groups[0], live)["weighted"])

    def test_after_cut_eviction_cannot_change_pool(self):
        cache = PrefixLRU(1)
        cache.cache[0] = 2
        _, live = rank.observe(
            cache, [(i, [(2048, (int(i > 31),))]) for i in range(33)], [0, 0]
        )
        self.assertEqual(live, {0})

    def test_legacy_decisions(self):
        model = {e.bucket(): 5 for e in self.reads}
        for arm, old in [("freq8", "freq8"), ("gap8", "gap8"), ("updated", "gated")]:
            self.assertEqual(
                rank.online(self.reads, arm, 32, 3, model),
                decide(self.reads, old, model, gate_price=3),
            )
        self.assertFalse(rank.online(self.reads, "gap8", 1, 3, {}))


class RetentionTests(unittest.TestCase):
    def test_fixed_size_and_missing_source_injection(self):
        s = sample([1, 0, None, 1])
        raw = rt.encode(s)
        self.assertEqual([len(r) for r in raw], [64] * 4)
        self.assertEqual(rt.audit(s, dict(enumerate(raw)))["changes_ok"], 1)
        self.assertEqual(rt.audit(s, {0: raw[0]})["changes_ok"], 0)
        bad = {0: bytes(32) + raw[0][32:], 1: raw[1]}
        self.assertEqual(rt.audit(s, bad)["mismatches"], 1)
        self.assertEqual(rt.audit(s, bad)["changes_ok"], 0)
        bad[0] = raw[1]
        self.assertEqual(rt.audit(s, bad)["mismatches"], 1)
        bad[0] = rt.encode(sample([0]))[0]
        self.assertEqual(rt.audit(s, bad)["wrong"], 1)
        self.assertEqual(rt.audit(s, bad)["changes_ok"], 0)

    def test_one_page_cost_and_exact_boundary(self):
        self.assertEqual(
            rt.layout([6144, 8192, 11000], 2, 4, "conditional"), (2, 8192, 0)
        )
        self.assertEqual(
            rt.layout([6144, 8193, 11000], 2, 4, "conditional"), (1, 6144, 2)
        )
        self.assertEqual(rt.layout([6144, 8193], 1, 4, "conditional"), (1, 6144, 1))
        self.assertEqual(rt.layout([6144, 8192], 1, 4, "prefix"), (2, 8192, 0))
        self.assertEqual(rt.layout([6144, 8192], 1, 4, "fixed"), (1, 6144, 1))

    def test_equal_budget_and_recovery(self):
        s = sample([1, 0, None, 2, 0] * 12)
        for b in rt.BUDGETS:
            for rule in rt.RULES:
                self.assertEqual(
                    len(rt.choose([t.status for t in s.turns], b, rule, Random(0))), b
                )
        for p in rt.PAGES:
            base = rt.compete(s, p, "prefix")
            c = rt.compete(s, p, "conditional")
            self.assertEqual(base["redo"], c["redo"])
            self.assertLessEqual(c["reusable"], base["reusable"])
            self.assertLessEqual(base["answered"], c["answered"])
        self.assertEqual(
            rt.choose([0, 1, 0, None, 2, 0], 2, "transition", Random(1)), {4, 5}
        )

    def test_no_transition_inconclusive(self):
        shared, archive, _ = rt.run([sample([0, None, 0, 0])])
        self.assertIsNone(rt.verdict(shared, archive)["H19"])


class Archive(unittest.TestCase):
    def test_complete_rebuild(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "out"
            generate(ROOT / "inputs", out)
            for name in ("summary.json", "tasks.csv", "windows.csv"):
                self.assertEqual(
                    (out / name).read_bytes(), (ROOT / "results" / name).read_bytes()
                )

    def test_totals_independent_of_summary_writer(self):
        results = ROOT / "results"
        with (results / "windows.csv").open() as f:
            windows = list(csv.DictReader(f))
        with (results / "tasks.csv").open() as f:
            tasks = list(csv.DictReader(f))
        report = json.loads((results / "summary.json").read_text())
        for name, panel in report["panels"].items():
            sample_rows = [r for r in tasks if r["model"] == name]
            self.assertEqual(len({r["task"] for r in sample_rows}), 500)
            self.assertEqual(
                sum(int(r["single"]) + int(r["unknown_input"]) for r in sample_rows),
                panel["calls"],
            )
            for a in rt.PLANS:
                for field in ("reusable", "redo", "answered"):
                    self.assertEqual(
                        sum(int(r[a + "_" + field]) for r in sample_rows),
                        panel["shared"]["32/" + a][field],
                    )
            for a in rt.RULES:
                for field in ("single_ok", "pairs_ok", "changes_ok"):
                    self.assertEqual(
                        sum(int(r[a + "_" + field]) for r in sample_rows),
                        panel["archive"]["8/" + a][field],
                    )
            for slots, stats in panel["rank"].items():
                for point, total in stats["grid"].items():
                    counts = Counter()
                    b, p = point.split("/")
                    rows = [
                        r
                        for r in windows
                        if (r["model"], r["slots"], r["budget"], r["price"])
                        == (name, slots, b, p)
                    ]
                    self.assertEqual(
                        [int(r["window"]) for r in rows], list(range(stats["windows"]))
                    )
                    self.assertEqual(sum(int(r["calls"]) for r in rows), stats["test"])
                    for r in rows:
                        counts.update({key: int(r[key]) for key in total})
                        self.assertLessEqual(int(r["lower"]), int(r["delayed"]))
                        for a in (*rank.RANKS, *rank.ONLINE):
                            self.assertLessEqual(int(r[a + "_writes"]), int(b) * 8)
                            self.assertGreaterEqual(
                                int(r[a]),
                                int(r["delayed" if a in rank.RANKS else "lower"]),
                            )
                    self.assertEqual(dict(counts), total)

    @unittest.skipUnless(
        os.environ.get("CST_SWE_TRAJECTORIES"),
        "supply raw trajectories to verify extraction",
    )
    def test_optional_extract(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "derived"
            source.extract(Path(os.environ["CST_SWE_TRAJECTORIES"]), out)
            for name in source.SLUGS:
                self.assertEqual(
                    (out / f"{name}.jsonl").read_bytes(),
                    (ROOT / f"inputs/{name}.jsonl").read_bytes(),
                )
