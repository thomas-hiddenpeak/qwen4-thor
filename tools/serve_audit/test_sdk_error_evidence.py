"""Keep device observations, captured response replays and previous SDK evidence distinct."""
import copy
import csv
import io
import json
from pathlib import Path
import unittest

from tools.serve_audit import sdk_error_evidence as audit


class SdkErrorEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evidence = Path(__file__).resolve().parents[2] / 'docs/evidence'
        cls.stage = cls.evidence / audit.CAMPAIGN
        parent = cls.evidence / audit.BASELINE
        cls.baseline = (parent / 'matrix.csv').read_bytes().decode()
        cls.clients = json.loads((parent / 'session-speech.json').read_bytes())['sdk_versions']
        cls.chatkit = json.loads((cls.stage / 'chatkit.json').read_bytes())
        cls.qualification = json.loads((cls.evidence / audit.CHATKIT / 'qualification.json').read_bytes())

    def test_published_matrix_preserves_every_existing_cell(self):
        result, metrics = audit.build(self.evidence, self.stage, self.baseline, self.clients)
        self.assertEqual(result.encode(), (self.stage / 'matrix.csv').read_bytes())
        self.assertEqual(metrics, json.loads((self.stage / 'sdk-errors.json').read_bytes()))
        self.assertEqual(metrics['method_version_rows'], 1386)
        self.assertEqual(metrics['historical_error_pairs'], 453)
        self.assertEqual((metrics['device_observations'], metrics['scoped_device_pairs']), (7, 3))
        self.assertEqual((metrics['replay_observations'], metrics['scoped_replay_pairs']), (18, 18))
        old = csv.DictReader(io.StringIO(self.baseline))
        new = csv.DictReader(io.StringIO(result))
        for left, right in zip(old, new, strict=True):
            device = right.pop('device_error_context')
            replay = right.pop('replayed_sdk_error')
            self.assertEqual(left, right)
            if left['method'] == 'POST' and left['path'] in ('/audio/transcriptions', '/audio/speech'):
                self.assertTrue(replay.startswith('pressure/503/'))
                self.assertEqual(len(device.split()), 3 if left['sdk'] == 'python-2.8.1' else 0)
            elif left['method'] == 'GET' and left['path'] == audit.THREAD:
                self.assertEqual(replay, 'managed_fallback/404/object_not_found')
                self.assertEqual(bool(device), left['sdk'] == 'node-7.47.0')
                self.assertIn('404=', left['historical_http_status_counts'])
            else:
                self.assertEqual((device, replay), ('', ''))

    def test_fallback_body_trace_lease_and_client_are_bound(self):
        for field in ('body_utf8', 'request_id', 'path', 'http_status', 'native_client', 'lease_sha256'):
            with self.subTest(field=field):
                changed = copy.deepcopy(self.chatkit)
                obj = changed if field in ('native_client', 'lease_sha256') else changed['captured_denial']
                obj[field] = 'changed'
                with self.assertRaises(ValueError):
                    audit.thread_errors(self.qualification, changed, self.clients)

    def test_replayed_denial_requires_same_body_source_and_zero_device_requests(self):
        for name in ('native_requests', 'model_starts', 'versions', 'captured_device_responses'):
            with self.subTest(name=name):
                changed = copy.deepcopy(self.chatkit)
                replay = changed['replay']
                if name == 'versions':
                    replay[name]['python-3.55.1']['original_traces'][-1] = 'different-request'
                elif name == 'captured_device_responses':
                    replay[name][-1]['sha256'] = 'a' * 64
                else:
                    replay[name] = 1
                with self.assertRaises(ValueError):
                    audit.thread_errors(self.qualification, changed, self.clients)

    def test_duplicate_and_unknown_observations_cannot_inflate_coverage(self):
        key = ('GET', audit.THREAD, 'node-7.47.0')
        with self.assertRaisesRegex(ValueError, 'duplicate error observation'):
            audit.annotate(self.baseline, [(key, 'same'), (key, 'same')], [])
        with self.assertRaisesRegex(ValueError, 'missing from the parent matrix'):
            audit.annotate(self.baseline, [], [(('GET', '/missing', 'node-7.47.0'), 'unknown')])


if __name__ == '__main__':
    unittest.main()
