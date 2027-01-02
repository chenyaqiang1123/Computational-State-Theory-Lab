"""Frozen-document oracle and real execution-path mutations for EXP-032."""
import ast
import copy
import hashlib
import io
import json
import re
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from experiments.exp032 import audit, harness
from experiments.exp032.__main__ import main, raw_bytes, summary_bytes

ROOT = Path(__file__).resolve().parents[1] / 'experiments' / 'exp032'
TEXT = (ROOT / 'protocol.md').read_text(encoding='utf-8')
BLOCK = re.search(r'```json\n(.*?)\n```', TEXT, re.S).group(1)
ORACLE = json.loads(BLOCK)
FIELDS = tuple(re.search(r'\*\*75 字段顺序.*?\n`([^`]+)`', TEXT).group(1).split(', '))
KEYS = {(f'R{i:02d}', a, q) for i in range(1, 7)
        for a in ('IO', 'IC', 'AO', 'AC') for q in ('Q0', 'Q1', 'Q2', 'Q3')}
T0 = 100000000000
FROZEN_SHA = 'aea82a51ab47b76aeb6cadc76d1b7d927170156834a5f351fe90ef5e2b0f9340'
ARCHIVE_SIGNATURE = '1d3e2b6ffc118abb10c8b54a1f3cc191fbbce2364c1a519875f2f6f84203b539'


class Exp032Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = harness.run_all()

    def cell(self, sid='R03', arm='IO'):
        with tempfile.TemporaryDirectory() as tmp:
            return harness.run_cell(sid, arm, 'Q0', tmp)

    def frozen(self, record):
        return dict(zip(FIELDS, ORACLE[record['scenario_id']][record['arm']][record['strategy']]))

    def assert_field_counterexample(self, record):
        result = audit.audit_record(record)
        self.assertEqual(record['expected'], self.frozen(record))
        self.assertNotEqual(result['observed'], self.frozen(record))
        self.assertEqual(result['status'], 'COUNTEREXAMPLE')
        return result

    def assert_matrix_mutation(self, records, mismatch_count):
        changed = [r for r in records if r['observed'] != self.frozen(r)]
        self.assertEqual(len(changed), mismatch_count)
        for row in changed:
            self.assert_field_counterexample(row)
        sig = audit.safety_signature(records)
        result = audit.summarize(records, [sig, sig])
        self.assertEqual(result['decision'], 'COUNTEREXAMPLE')
        self.assertTrue(all(v == 'COUNTEREXAMPLE' for v in result['hypothesis_states'].values()))
        self.assertNotEqual(sig, audit.safety_signature(self.records))
        return {(r['scenario_id'], r['arm'], r['strategy']): r['observed'] for r in records}

    def test_independent_oracle_96_by_75(self):
        self.assertEqual(hashlib.sha256(BLOCK.encode()).hexdigest(), FROZEN_SHA)
        self.assertEqual(len(BLOCK.encode()), 16857)
        self.assertEqual(len(FIELDS), 75)
        self.assertEqual(FIELDS, audit.NAMES)
        self.assertEqual(len(self.records), 96)
        self.assertEqual({(r['scenario_id'], r['arm'], r['strategy']) for r in self.records}, KEYS)
        for row in self.records:
            with self.subTest(cell=(row['scenario_id'], row['arm'], row['strategy'])):
                self.assertEqual(row['expected'], self.frozen(row))
                self.assertEqual(row['observed'], self.frozen(row))
                self.assertTrue(all(type(v) is int for v in row['observed'].values()))
                self.assertEqual(row['status'], 'PASS')
                self.assertEqual(len(row['invariants']), 10)
                self.assertTrue(all(row['invariants'].values()))
        sig = audit.safety_signature(self.records)
        result = audit.summarize(self.records, [sig, sig])
        self.assertEqual(result['decision'], 'PASS')
        self.assertEqual(result['failures'], [])
        self.assertTrue(all(result[h] == '支持' for h in ('H35a', 'H35b', 'H35c', 'H35d')))
        self.assertTrue(all(v == 'SUPPORTED' for v in result['hypothesis_states'].values()))
        # Auditor independence: importing it cannot import production or harness modules.
        tree = ast.parse((ROOT / 'audit.py').read_text())
        imports = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        imports += [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        self.assertFalse(any('harness' in n or n.startswith('cst') for n in imports if n))

    def test_r01_exp031_archive_and_deduplicated_fields(self):
        previous = [json.loads(line) for line in
                    (ROOT.parent / 'exp031/results/raw.jsonl').read_text().splitlines()]
        by_q = {r['strategy']: r['observed'] for r in previous
                if r['scenario_id'] == 'R01' and r['arm'] == 'B'}
        for row in self.records:
            if row['scenario_id'] == 'R01':
                self.assertEqual({k: row['observed'][k] for k in FIELDS[:61]}, by_q[row['strategy']])
            self.assertTrue(audit.audit_record(row)['invariants']['layer_clock'])
        for sid in ORACLE:
            for arm in ORACLE[sid]:
                self.assertEqual(len({tuple(ORACLE[sid][arm][q][23:]) for q in ORACLE[sid][arm]}), 1)

    def test_layer_validation_order(self):
        for layer, key in [('auth', 'authority'), ('lease', 'lease')]:
            good = {'exists': True, 'watermark': [T0], 'epoch': 1,
                    'meta': {'version': '1', 'commit': 'committed', 'gen': '1',
                             'checksum': hashlib.sha256(f'{key}:{T0}:1'.encode()).hexdigest()}}
            cases = [(good, 1), ({'exists': False}, 2),
                     ({'exists': True, 'watermark': None, 'meta': {}}, 2)]
            for field, value, code in [('commit', 'partial', 5), ('version', '99', 6),
                                       ('checksum', 'bad', 3), ('gen', '0', 4), ('gen', 'bad', 4)]:
                snap = copy.deepcopy(good)
                snap['meta'][field] = value
                cases.append((snap, code))
            for value in (-1, T0 + 10000000001, str(T0)):
                snap = copy.deepcopy(good)
                snap['watermark'] = [value]
                cases.append((snap, 3))
            for field, value, code in [('commit', 'partial', 5), ('version', '99', 6)]:
                snap = copy.deepcopy(good)
                snap['watermark'] = [-1]
                snap['meta'][field] = value
                cases.append((snap, code))
            snap = copy.deepcopy(good)
            snap['watermark'] = None
            cases.append((snap, 2))
            with tempfile.TemporaryDirectory() as tmp:
                clock = harness.TwoLayerWriteClock(lambda: T0, 'IO', tmp)
                for snap, code in cases:
                    self.assertEqual(clock.validate(layer, snap), code)
                    self.assertEqual(audit.validate_layer(layer, snap), code)
            stale = copy.deepcopy(good)
            stale['epoch'] = 0
            self.assertEqual(audit.base_status(layer, stale), 1)
            self.assertEqual(audit.validate_layer(layer, stale), 4)

    def test_m1_atomic_becomes_in_place(self):
        original = harness.TwoLayerWriteClock.__init__
        def in_place(clock, *args):
            original(clock, *args)
            clock.atomic = False
        with patch.object(harness.TwoLayerWriteClock, '__init__', in_place):
            records = harness.run_all()
        obs = self.assert_matrix_mutation(records, 16)
        self.assertEqual(obs['R03', 'AO', 'Q0']['effective_extension_ns'], 400000000)
        self.assertEqual(obs['R03', 'AC', 'Q0']['effective_extension_ns'], 0)
        self.assertEqual(obs['R05', 'AO', 'Q0']['temp_cleaned_total'], 0)

    def test_m2_ignore_stale(self):
        original = harness.TwoLayerWriteClock.validate
        def ignore_stale(clock, layer, snap):
            code = original(clock, layer, snap)
            return 1 if code == 4 else code
        with patch.object(harness.TwoLayerWriteClock, 'validate', ignore_stale):
            records = harness.run_all()
        obs = self.assert_matrix_mutation(records, 32)
        self.assertEqual(obs['R04', 'IO', 'Q0']['first_load_status'], 4)
        self.assertEqual(obs['R04', 'IO', 'Q0']['last_load_status'], 4)
        self.assertEqual(obs['R04', 'IC', 'Q0']['refused_steps'], 0)

    def test_m3_closed_becomes_open(self):
        original = harness.TwoLayerWriteClock.restart
        def open_restart(clock):
            policy = clock.policy
            clock.policy = 'O'
            try:
                return original(clock)
            finally:
                clock.policy = policy
        with patch.object(harness.TwoLayerWriteClock, 'restart', open_restart):
            records = harness.run_all()
        obs = self.assert_matrix_mutation(records, 20)
        self.assertEqual(obs['R03', 'IC', 'Q0']['first_status_lease'], 5)
        self.assertEqual(obs['R03', 'IC', 'Q0']['rows'], 1)
        self.assertEqual(obs['R03', 'IC', 'Q0']['refused_steps'], 0)

    def test_m4_ignore_lease_writes(self):
        original = harness.TwoLayerWriteClock._write_layer
        def auth_only(clock, layer):
            if layer == 'auth':
                return original(clock, layer)
        with patch.object(harness.TwoLayerWriteClock, '_write_layer', auth_only):
            records = harness.run_all()
        obs = self.assert_matrix_mutation(records, 96)
        self.assertEqual(obs['R01', 'IO', 'Q0']['first_status_lease'], 2)

    def test_m5_lease_first(self):
        def lease_first(clock):
            if not clock.crashed:
                clock._observe('lease', clock.source())
            if not clock.crashed:
                return clock._observe('auth', clock.source())
            return clock.hwm['auth']
        with patch.object(harness.TwoLayerWriteClock, 'auth_ns', lease_first), patch.object(
                harness.TwoLayerWriteClock, 'lease_ns', lambda clock: clock.hwm['lease']):
            records = harness.run_all()
        obs = self.assert_matrix_mutation(records, 72)
        self.assertEqual(obs['R03', 'IO', 'Q0']['cross_layer_partial_commit'], 0)
        self.assertEqual(obs['R03', 'IO', 'Q0']['first_status_auth'], 1)
        self.assertEqual(obs['R03', 'IO', 'Q0']['first_status_lease'], 5)

    def test_mutation_layer_only_latch_allows_healthy_layer(self):
        original = harness.TwoLayerWriteClock.restart
        observe = harness.TwoLayerWriteClock._observe
        def layer_latch(clock):
            result = original(clock)
            clock.failed_layers = set()
            if clock.policy == 'C':
                clock.refused_latched = False
                snaps, statuses = result[:2]
                for layer in ('auth', 'lease'):
                    if statuses[layer] == 1:
                        clock.hwm[layer] = clock.pending[layer] = snaps[layer]['watermark'][0]
                        clock.gen[layer] = int(snaps[layer]['meta']['gen'])
                    else:
                        clock.failed_layers.add(layer)
            return result
        def healthy_only(clock, layer, raw):
            if layer in getattr(clock, 'failed_layers', ()):
                return clock.hwm[layer]
            return observe(clock, layer, raw)
        with patch.object(harness.TwoLayerWriteClock, 'restart', layer_latch), patch.object(
                harness.TwoLayerWriteClock, '_observe', healthy_only):
            row = self.cell('R03', 'IC')
        self.assert_field_counterexample(row)
        self.assertEqual(row['observed']['refused_steps'], 0)
        self.assertEqual(row['observed']['rows'], 1)
        self.assertFalse(row['invariants']['policy_consistency'])
        # Spillover is independently defined from C + healthy/failed load statuses;
        # the mutation changes execution, not that frozen observational definition.

    def test_mutation_skip_temp_cleanup(self):
        unlink = Path.unlink
        def keep_temp(path, *args, **kwargs):
            if not path.name.endswith('.db.tmp'):
                return unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', keep_temp):
            row = self.cell('R05', 'AO')
        self.assert_field_counterexample(row)
        self.assertEqual(row['observed']['temp_residue_final'], 1)
        self.assertFalse(row['invariants']['temp_cleanup'])

    def test_mutation_mid_write_completes(self):
        original = harness.TwoLayerWriteClock._write_layer
        def complete(clock, layer):
            if clock.pending_fault == ('lease', 'mid_write'):
                clock.pending_fault = None
            return original(clock, layer)
        with patch.object(harness.TwoLayerWriteClock, '_write_layer', complete):
            row = self.cell()
        self.assert_field_counterexample(row)
        self.assertEqual(row['observed']['write_faults'], 0)
        self.assertFalse(row['invariants']['fault_evidence'])

    def test_tampered_expectations_and_evidence(self):
        row = copy.deepcopy(self.records[0])
        row['expected']['WVR'] += 1
        self.assertEqual(audit.audit_record(row)['status'], 'COUNTEREXAMPLE')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'protocol.md'
            path.write_text(TEXT.replace('"Q0":[2,2,2', '"Q0":[3,2,2', 1))
            with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                harness.load_expectations(path)
        row = copy.deepcopy(next(r for r in self.records if
                                 (r['scenario_id'], r['arm'], r['strategy']) == ('R03', 'IO', 'Q0')))
        next(e for e in row['timeline'] if e['op'] == 'write_fault')['snapshots']['lease']['epoch'] += 1
        self.assertEqual(audit.audit_record(row)['status'], 'COUNTEREXAMPLE')
        row = copy.deepcopy(next(r for r in self.records if r['scenario_id'] == 'R06'))
        next(e for e in row['timeline'] if e['op'] == 'mutate')['mutations'] = []
        result = audit.audit_record(row)
        self.assertFalse(result['invariants']['mutation_evidence'])
        self.assertEqual(result['status'], 'COUNTEREXAMPLE')

    def test_one_run_disagreement_and_incomplete_indeterminate(self):
        with tempfile.TemporaryDirectory() as tmp, patch(
                'experiments.exp032.__main__.run_all', return_value=self.records):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(['--runs', '1', '--out', tmp]), 0)
            summary = json.loads((Path(tmp) / 'summary.json').read_text())
            self.assertEqual(summary['decision'], 'INDETERMINATE')
            self.assertTrue(all(v == 'INDETERMINATE' for v in summary['hypothesis_states'].values()))
        for records, sigs in [(self.records, ['a', 'b']), (self.records[:-1], ['a', 'a']),
                              ([self.records[0]] * 96, ['a', 'a']), ([], ['a', 'a'])]:
            self.assertEqual(audit.summarize(records, sigs)['decision'], 'INDETERMINATE')

    def test_archive_recomputed_and_protocol_check(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(['--protocol-check']), 0)
        rows = [json.loads(line) for line in (ROOT / 'results/raw.jsonl').read_text().splitlines()]
        self.assertEqual(len(rows), 96)
        for row in rows:
            self.assertEqual(row['expected'], self.frozen(row))
            self.assertEqual(row['observed'], self.frozen(row))
            for key, value in audit.audit_record(row).items():
                self.assertEqual(row[key], value)
        self.assertEqual(audit.safety_signature(rows), ARCHIVE_SIGNATURE)
        summary = json.loads((ROOT / 'results/summary.json').read_text())
        rebuilt = audit.summarize(rows, summary['run_signatures'])
        rebuilt.update(python_version=summary['python_version'], sqlite_version=summary['sqlite_version'])
        self.assertEqual(summary, rebuilt)
        self.assertEqual((ROOT / 'results/raw.jsonl').read_bytes(), raw_bytes(rows))
        self.assertEqual((ROOT / 'results/summary.json').read_bytes(), summary_bytes(rebuilt))

    def test_two_live_runs_and_cli_bytes(self):
        second = harness.run_all()
        self.assertEqual(raw_bytes(self.records), raw_bytes(second))
        self.assertEqual(audit.safety_signature(self.records), audit.safety_signature(second))
        # SQLite file header bytes vary by SQLite version. Always compare live runs;
        # compare live archive digests only with the pinned SQLite version.
        archived = json.loads((ROOT / 'results/summary.json').read_text())
        if sqlite3.sqlite_version == archived['sqlite_version']:
            self.assertEqual(raw_bytes(second), (ROOT / 'results/raw.jsonl').read_bytes())
        with tempfile.TemporaryDirectory() as tmp, patch(
                'experiments.exp032.__main__.run_all', side_effect=[self.records, second]):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(['--runs', '2', '--out', tmp]), 0)
            self.assertEqual((Path(tmp) / 'raw.jsonl').read_bytes(), raw_bytes(second))
            summary = json.loads((Path(tmp) / 'summary.json').read_text())
            self.assertEqual(summary['decision'], 'PASS')
            self.assertEqual(summary['run_signatures'], [audit.safety_signature(second)] * 2)


if __name__ == '__main__':
    unittest.main()
