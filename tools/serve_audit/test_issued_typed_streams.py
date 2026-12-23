"""Check attribution of issued typed streams, including the standard Responses selector."""
import copy
import csv
import io
import json
from pathlib import Path
import unittest

from . import issued_typed_streams as streams
from .inference_contract_cases import verify
from .sdk_business_evidence import CLIENTS
from .sdk_business_matrix import published_matrix


class IssuedStreamMatrixTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evidence = Path(__file__).resolve().parents[2] / 'docs/evidence'
        cls.current = cls.evidence / 'serve-issued-stream-matrix-20261205'
        previous = cls.evidence / 'serve-stored-audio-sdk-20261205/matrix.csv'
        cls.baseline = previous.read_text()
        cls.exchanges = list(streams.issued_exchanges(cls.evidence, CLIENTS))

    def test_public_reconstruction_changes_only_previously_uncredited_streams(self):
        table, summary = published_matrix(self.evidence, self.current, verify)
        self.assertEqual(table, (self.current / 'matrix.csv').read_text())
        receipt = json.loads((self.current / 'issued-streams.json').read_bytes())
        self.assertEqual((receipt['typed_stream_pairs'], receipt['newly_credited_pairs'],
                          summary['reused_issued_streams']), (30, 11, 12))
        before = csv.DictReader(io.StringIO(self.baseline))
        after = csv.DictReader(io.StringIO(table))
        for old, new in zip(before, after, strict=True):
            route = old['method'], old['path']
            if route in streams.FORMATS:
                self.assertIn(streams.FORMATS[route], new['typed_device_stream'].split())
            self.assertEqual({**new, 'typed_device_stream': old['typed_device_stream']}, old)
        self.assertEqual((summary['post_recovery_http_pairs'], summary['post_recovery_stream_pairs']),
                         (29, 12))

    def test_unrecorded_query_and_beta_query_cannot_count_as_standard_responses(self):
        for query in (None, 'beta=true'):
            sample = copy.deepcopy(self.exchanges)
            _, _, wire, _ = next(row for row in sample if row[0] == streams.RESPONSES)
            if query is None:
                del wire['query']
            else:
                wire['query'] = query
            with self.subTest(query=query), self.assertRaisesRegex(ValueError, 'operation'):
                streams.annotate(self.baseline, CLIENTS, sample)

    def test_one_stream_cannot_cover_two_sdk_versions(self):
        sample = copy.deepcopy(self.exchanges)
        sample[1][2]['trace'] = sample[0][2]['trace']
        with self.assertRaisesRegex(ValueError, 'identity'):
            streams.annotate(self.baseline, CLIENTS, sample)
        with self.assertRaisesRegex(ValueError, 'missing issued stream'):
            streams.annotate(self.baseline, CLIENTS, self.exchanges[1:])

    def test_recorded_client_and_http_status_must_match(self):
        for field in ('sdk', 'status'):
            sample = copy.deepcopy(self.exchanges)
            if field == 'sdk':
                sample[0][3]['sdk'] = sample[1][1]
            else:
                sample[0][2]['status'] = 404
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'SDK or operation'):
                streams.annotate(self.baseline, CLIENTS, sample)


if __name__ == '__main__':
    unittest.main()
