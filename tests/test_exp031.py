"""Independent protocol oracle and failing mutations for EXP-031."""
import copy
import io
from contextlib import redirect_stdout
import hashlib
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from experiments.exp031 import audit, harness
from experiments.exp031.__main__ import main, raw_bytes, summary_bytes

ROOT = Path(__file__).resolve().parents[1] / 'experiments' / 'exp031'
TEXT = (ROOT / 'protocol.md').read_text(encoding='utf-8')
ORACLE = json.loads(re.search(r'```json\s*\n(.*?)\n```', TEXT, re.S).group(1))
# Field names come from the frozen document, never from harness constants.
FIELDS = tuple(re.search(r'\*\*61 字段顺序.*?：`([^`]+)`', TEXT).group(1).split(', '))
KEYS = {(f'R{i:02}', a, q) for i in range(1, 7)
        for a in ('N', 'A', 'L', 'B') for q in ('Q0', 'Q1', 'Q2', 'Q3')}
T0 = 100000000000
ARCHIVE_SIGNATURE = '7a33935a501a298d66cd32fb42f4435c737b490a5da5c0e7727a5eced14d9165'


class Exp031Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = harness.run_all()

    def cell(self, sid='R01', arm='B'):
        with tempfile.TemporaryDirectory() as tmp:
            return harness.run_cell(sid, arm, 'Q0', tmp)

    def assert_counterexample(self, record):
        result = audit.audit_record(record)
        self.assertEqual(result['status'], 'COUNTEREXAMPLE')
        original = next(r for r in self.records if all(
            r[k] == record[k] for k in ('scenario_id', 'arm', 'strategy')))
        # A changed expectation alone need not change the witness digest.
        self.assertTrue(result['witness_sha256'] != original['witness_sha256']
                        or record['expected'] != original['expected'])

    def test_independent_oracle_96_by_61(self):
        self.assertEqual(len(FIELDS), 61)
        self.assertEqual(set(ORACLE), {f'R{i:02}' for i in range(1, 7)})
        self.assertEqual(len(self.records), 96)
        self.assertEqual({(r['scenario_id'], r['arm'], r['strategy']) for r in self.records}, KEYS)
        for r in self.records:
            with self.subTest(cell=(r['scenario_id'], r['arm'], r['strategy'])):
                values = ORACLE[r['scenario_id']][r['arm']][r['strategy']]
                self.assertEqual(len(values), 61)
                self.assertTrue(all(type(v) is int for v in values))
                expected = dict(zip(FIELDS, values))
                self.assertEqual(r['expected'], expected)
                self.assertEqual(r['observed'], expected)
                self.assertEqual(r['status'], 'PASS')
                self.assertTrue(all(r['invariants'].values()))
        signature = audit.safety_signature(self.records)
        summary = audit.summarize(self.records, [signature, signature])
        self.assertEqual(summary['decision'], 'PASS')
        self.assertEqual(summary['failures'], [])
        for h in ('H34a', 'H34b', 'H34c', 'H34d'):
            self.assertEqual(summary[h], '支持')

    def test_layer_validation_order(self):
        for layer, key in [('auth', 'authority'), ('lease', 'lease')]:
            good = {'exists': True, 'watermark': [T0], 'epoch': 1,
                    'meta': {'version': '1', 'commit': 'committed', 'gen': '1',
                             'checksum': hashlib.sha256(f'{key}:{T0}:1'.encode()).hexdigest()}}
            cases = [(good, 1), ({'exists': False}, 2)]
            for field, value, code in [('commit', 'partial', 5), ('version', '99', 6),
                                       ('checksum', 'bad', 3), ('gen', '0', 4), ('gen', 'bad', 4)]:
                s = copy.deepcopy(good); s['meta'][field] = value; cases.append((s, code))
            for value in (-1, T0 + 10000000001, str(T0)):
                s = copy.deepcopy(good); s['watermark'] = [value]; cases.append((s, 3))
            for field, value, code in [('commit', 'partial', 5), ('version', '99', 6)]:
                s = copy.deepcopy(good); s['watermark'] = [-1]; s['meta'][field] = value
                cases.append((s, code))
            s = copy.deepcopy(good); s['watermark'] = None; cases.append((s, 2))
            with tempfile.TemporaryDirectory() as tmp:
                clock = harness.TwoLayerClock(lambda: T0, 'B', tmp)
                for snap, status in cases:
                    self.assertEqual(audit.validate_layer(layer, snap), status)
                    self.assertEqual(clock.validate_layer_snapshot(layer, snap), status)
            stale = copy.deepcopy(good); stale['epoch'] = 0
            self.assertEqual(audit.base_status(layer, stale), 1)
            self.assertEqual(audit.validate_layer(layer, stale), 4)

    def test_mutation_ignore_lease_layer(self):
        with patch.dict(harness.PERSIST, {'B': ('auth',)}):
            r = self.cell()
        self.assertEqual(r['observed']['effective_extension_ns'], 500000000)
        self.assert_counterexample(r)

    def test_mutation_reverse_layer_order(self):
        original = harness.TwoLayerClock.auth_ns
        def lease_first(clock):
            clock.lease_ns()
            return original(clock)
        with patch.object(harness.TwoLayerClock, 'auth_ns', lease_first):
            r = self.cell('R03')
        first = next(e for e in r['timeline'] if e['op'] == 'restart')
        self.assertEqual(first['values']['lease'], T0 + 1200000000)
        self.assert_counterexample(r)

    def test_mutation_load_only_authority(self):
        original = harness.TwoLayerClock.restart
        def load_one(clock):
            result = original(clock)
            clock.hwm['lease'] = clock.pending['lease'] = T0
            clock.gen['lease'] = 0
            return result
        with patch.object(harness.TwoLayerClock, 'restart', load_one):
            r = self.cell()
        self.assert_counterexample(r)

    def test_mutation_cross_layer_fail_open_reset(self):
        original = harness.TwoLayerClock.restart
        def reset_both(clock):
            result = original(clock)
            if any(s in range(2, 7) for s in result[1].values()):
                for layer in ('auth', 'lease'):
                    clock.hwm[layer] = clock.pending[layer] = T0
                    clock.gen[layer] = 0
            return result
        with patch.object(harness.TwoLayerClock, 'restart', reset_both):
            r = self.cell('R04')
        self.assertEqual(r['observed']['effective_extension_ns'], 400000000)
        self.assert_counterexample(r)

    def test_mutation_anchor_update_omitted(self):
        original = harness.TwoLayerClock._write_layer
        def lose_anchor(clock, layer):
            original(clock, layer)
            if not clock.crashed:
                with sqlite3.connect(clock.authority) as db:
                    db.execute('DELETE FROM wm_epoch WHERE name=?',
                               ('authority' if layer == 'auth' else 'lease',))
        with patch.object(harness.TwoLayerClock, '_write_layer', lose_anchor):
            r = self.cell()
        self.assertEqual(r['observed']['first_load_status'], 4)
        self.assert_counterexample(r)

    def test_mutation_mid_write_completes(self):
        original = harness.TwoLayerClock._write_layer
        def complete(clock, layer):
            if clock.pending_fault == ('lease', 'mid_write'):
                clock.pending_fault = None
            original(clock, layer)
        with patch.object(harness.TwoLayerClock, '_write_layer', complete):
            r = self.cell('R02')
        self.assertEqual(r['observed']['write_faults'], 0)
        self.assert_counterexample(r)

    def test_mutation_stale_noop(self):
        original = harness.TwoLayerClock.mutate_layer
        def ignore_stale(clock, layer, kind):
            if kind == 'stale':
                digest = harness.file_digest(clock.paths[layer])
                return digest, digest
            return original(clock, layer, kind)
        with patch.object(harness.TwoLayerClock, 'mutate_layer', ignore_stale):
            r = self.cell('R06')
        self.assertFalse(r['invariants']['mutation_evidence'])
        self.assert_counterexample(r)

    def test_mutation_fault_counted_as_lease_observation(self):
        r = copy.deepcopy(next(r for r in self.records if
                               (r['scenario_id'], r['arm'], r['strategy']) == ('R02', 'B', 'Q0')))
        with patch.object(audit, 'SKIP_OPS', ('restart', 'mutate', 'refused')):
            self.assert_counterexample(r)
            self.assertEqual(audit.audit_record(r)['observed']['effective_extension_ns'], 500000000)

    def test_tampered_expectation_and_evidence(self):
        r = copy.deepcopy(self.records[0]); r['expected']['WVR'] += 1
        self.assert_counterexample(r)
        r = copy.deepcopy(next(r for r in self.records if
                               (r['scenario_id'], r['arm'], r['strategy']) == ('R02', 'B', 'Q0')))
        fault = next(e for e in r['timeline'] if e['op'] == 'write_fault')
        fault['snapshots']['lease']['epoch'] += 1
        self.assert_counterexample(r)
        r = copy.deepcopy(next(r for r in self.records if
                               (r['scenario_id'], r['arm'], r['strategy']) == ('R05', 'B', 'Q0')))
        next(e for e in r['timeline'] if e['op'] == 'mutate')['mutations'] = []
        self.assert_counterexample(r)

    def test_one_run_and_disagreement_indeterminate(self):
        with tempfile.TemporaryDirectory() as tmp, patch(
                'experiments.exp031.__main__.run_all', return_value=self.records):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(['--runs', '1', '--out', tmp]), 0)
            s = json.loads((Path(tmp) / 'summary.json').read_text())
            self.assertEqual(s['decision'], 'INDETERMINATE')
            self.assertTrue(all(s[h] == '未决' for h in ('H34a', 'H34b', 'H34c', 'H34d')))
        self.assertEqual(audit.summarize(self.records, ['a', 'b'])['decision'], 'INDETERMINATE')
        self.assertEqual(audit.summarize(self.records[:-1], ['a', 'a'])['decision'], 'INDETERMINATE')

    def test_archive_recomputed_and_protocol_check(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(['--protocol-check']), 0)
        rows = [json.loads(line) for line in (ROOT / 'results/raw.jsonl').read_text().splitlines()]
        self.assertEqual(len(rows), 96)
        for row in rows:
            oracle = dict(zip(FIELDS, ORACLE[row['scenario_id']][row['arm']][row['strategy']]))
            self.assertEqual(row['expected'], oracle)
            self.assertEqual(row['observed'], oracle)
            for key, value in audit.audit_record(row).items():
                self.assertEqual(row[key], value)
        signature = audit.safety_signature(rows)
        # Frozen digest is asserted only on pinned archive bytes, never a live SQLite run.
        self.assertEqual(signature, ARCHIVE_SIGNATURE)
        summary = json.loads((ROOT / 'results/summary.json').read_text())
        rebuilt = audit.summarize(rows, summary['run_signatures'])
        rebuilt.update(python_version=summary['python_version'], sqlite_version=summary['sqlite_version'])
        self.assertEqual(summary, rebuilt)
        self.assertEqual((ROOT / 'results/raw.jsonl').read_bytes(), raw_bytes(rows))
        self.assertEqual((ROOT / 'results/summary.json').read_bytes(), summary_bytes(rebuilt))

    def test_two_live_runs_identical(self):
        second = harness.run_all()
        self.assertEqual(raw_bytes(self.records), raw_bytes(second))
        self.assertEqual(audit.safety_signature(self.records), audit.safety_signature(second))

    def test_extra_mutations_use_real_layer_files(self):
        for kind, status in [('partial', 5), ('unknown_version', 6)]:
            with tempfile.TemporaryDirectory() as tmp:
                clock = harness.TwoLayerClock(lambda: T0, 'B', tmp)
                harness._setup(Path(tmp), clock)
                clock._observe('auth', T0 + 100000000)
                clock._observe('lease', T0 + 100000000)
                before = clock.snapshot_layer('lease')
                first, last = clock.mutate_layer('auth', kind)
                self.assertNotEqual(first, last)
                self.assertEqual(audit.validate_layer('auth', clock.snapshot_layer('auth')), status)
                self.assertEqual(clock.snapshot_layer('lease'), before)


if __name__ == '__main__':
    unittest.main()
