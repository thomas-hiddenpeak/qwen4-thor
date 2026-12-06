import copy
import csv
import io
from pathlib import Path
import unittest

from tools.serve_audit import media_message_recovery as recovery


class StoredMessageRecoveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        evidence = Path(__file__).resolve().parents[2] / 'docs/evidence'
        cls.source = evidence / recovery.DIRECTORY
        cls.parent = evidence / recovery.PARENT
        cls.record = recovery.read(cls.source / 'media-recovery.json')

    def test_only_observed_method_versions_change(self):
        baseline = (self.parent / 'matrix.csv').read_text()
        table, counts = recovery.annotate(self.source, self.parent, baseline)
        self.assertEqual(counts, recovery.read(self.source / 'recovery-matrix.json'))
        self.assertEqual(table, (self.source / 'matrix.csv').read_text())
        changed = []
        for before, after in zip(csv.DictReader(io.StringIO(baseline)),
                                 csv.DictReader(io.StringIO(table)), strict=True):
            if before != after:
                self.assertEqual({k for k in before if before[k] != after[k]}, {'post_recovery_http'})
                self.assertTrue(after['post_recovery_http'].startswith(before['post_recovery_http']))
                changed.append((after['method'], after['path'], after['sdk']))
        self.assertCountEqual(changed, [('GET', recovery.LIST, name) for name in recovery.CLIENTS] +
                              [('POST', '/chat/completions', 'python-3.55.1')])

    def test_reject_wrong_generation_cursor_tenant_and_source(self):
        for name in ('engine', 'generation', 'cursor', 'peer', 'bytes', 'duplicate_trace'):
            with self.subTest(name=name):
                case = copy.deepcopy(self.record)
                reader = case['after_fault']['python-2.8.1']
                first, second, peer = reader['requests']
                if name == 'engine':
                    case['device']['fallback_engine'] = '0' * 64
                elif name == 'generation':
                    case['device']['generations'] = [1, 1]
                elif name == 'cursor':
                    second['query'] = first['query']
                elif name == 'peer':
                    peer['role'] = 'owner'
                elif name == 'bytes':
                    first['wire_sha256'] = second['wire_sha256']
                else:
                    first['id'] = case['before_fault']['requests'][0]['id']
                with self.assertRaises(ValueError):
                    recovery.verify(self.source, self.parent, case)
