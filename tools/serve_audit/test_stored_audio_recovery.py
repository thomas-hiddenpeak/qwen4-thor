import copy
import csv
import io
import json
from pathlib import Path
import unittest

from . import stored_audio_recovery as audit


class StoredAudioRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        evidence = Path(__file__).resolve().parents[2] / 'docs/evidence'
        cls.directory = evidence / 'serve-stored-audio-sdk-20261205'
        cls.record, cls.wire = audit.load(cls.directory)
        cls.baseline = (evidence / 'serve-inference-sdk-matrix-20261204/matrix.csv').read_bytes()

    def setUp(self):
        self.case = copy.deepcopy(self.record)
        self.bodies = self.wire.copy()
        self.actor = self.case['readers']['python-3.55.1']

    def replace(self, row, field, value):
        key = audit.digest(value.encode())
        self.bodies[key] = value
        row[field] = key

    def test_observed_retrieval_and_streams_update_only_twelve_cells(self):
        new = audit.matrix(self.baseline, self.case, self.bodies)
        self.assertEqual(new, (self.directory / 'matrix.csv').read_text())
        before = list(csv.DictReader(io.StringIO(self.baseline.decode())))
        after = list(csv.DictReader(io.StringIO(new)))
        self.assertEqual(len(before), len(after))
        changes = {}
        for left, right in zip(before, after, strict=True):
            if left != right:
                key = right['sdk'], right['method'], right['path']
                changes[key] = {k for k in left if left[k] != right[k]}
        expected = {(s, 'GET', audit.STORED): {'post_recovery_http'} for s in audit.CLIENTS}
        expected.update({(s, 'POST', audit.CHAT): {'post_recovery_http', 'post_recovery_stream'}
                         for s in audit.CLIENTS})
        self.assertEqual(changes, expected)
        for row in after:
            if row['method'] == 'POST' and row['path'] == audit.CHAT:
                submitted = 2 if row['sdk'] == 'python-3.55.1' else 1
                self.assertIn(f'{audit.CAMPAIGN}/200={submitted}', row['post_recovery_http'].split())

    def test_replayed_generation_cannot_count_as_live_recovery(self):
        self.case['device']['fallback']['model_pid'] = self.case['device']['primary']['model_pid']
        with self.assertRaisesRegex(ValueError, 'version change'):
            audit.verify(self.case, self.bodies)

    def test_public_matrix_rebuilds_the_earlier_and_current_observations(self):
        from .inference_contract_cases import verify
        from .sdk_business_matrix import published_matrix
        table, counts = published_matrix(self.directory.parent, self.directory, verify)
        self.assertEqual(table, (self.directory / 'matrix.csv').read_text())
        self.assertEqual(counts['baseline_matrix_sha256'], audit.digest(self.baseline))
        self.assertEqual(counts['stored_chat_recovery']['private_404s'], 6)
        self.assertEqual(counts['post_recovery_http_pairs'], 29)
        self.assertEqual(counts['post_recovery_stream_pairs'], 12)

    def test_duplicate_request_cannot_be_credited_to_another_reader(self):
        self.actor['requests'][1]['id'] = self.actor['requests'][0]['id']
        with self.assertRaisesRegex(ValueError, 'request identity'):
            audit.verify(self.case, self.bodies)

    def test_private_exercise_must_leave_the_installed_registration_intact(self):
        self.case['production_registration_changed_by_test'] = True
        with self.assertRaisesRegex(ValueError, 'managed recovery'):
            audit.verify(self.case, self.bodies)

    def test_other_customer_must_read_the_same_chat_id(self):
        self.actor['requests'][1]['path'] += '-missing'
        with self.assertRaisesRegex(ValueError, 'route or status'):
            audit.verify(self.case, self.bodies)

    def test_changed_stored_transcript_is_detected(self):
        row = self.actor['requests'][0]
        reply = json.loads(self.bodies[row['wire']])
        reply['choices'][0]['message']['audio']['transcript'] += '.'
        self.replace(row, 'wire', json.dumps(reply))
        with self.assertRaisesRegex(ValueError, 'original audio'):
            audit.verify(self.case, self.bodies)

    def test_continuation_cannot_supply_transcript_as_text(self):
        row = self.actor['requests'][2]
        request = json.loads(self.bodies[row['body']])
        request['messages'][0]['content'] = 'copied transcript'
        self.replace(row, 'body', json.dumps(request))
        with self.assertRaisesRegex(ValueError, 'audio ID alone'):
            audit.verify(self.case, self.bodies)

    def test_missing_stream_terminator_is_detected(self):
        row = self.actor['requests'][2]
        self.replace(row, 'wire', self.bodies[row['wire']].replace('data: [DONE]', ''))
        with self.assertRaisesRegex(ValueError, 'SSE terminal'):
            audit.verify(self.case, self.bodies)


if __name__ == '__main__':
    unittest.main()
