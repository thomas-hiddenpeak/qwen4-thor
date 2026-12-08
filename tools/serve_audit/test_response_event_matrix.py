"""Verify the event matrix distinguishes real frames, SDK behavior and missing evidence."""
import copy
import csv
import gzip
import io
import json
import unittest
from pathlib import Path

from . import response_event_matrix as matrix
from .sdk_business_matrix import LATEST_CAMPAIGN


class ResponseEventCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parents[2]
        cls.directory = cls.root / 'docs/evidence' / matrix.DIRECTORY
        cls.spec = json.loads((cls.directory / 'sources.json').read_bytes())
        cls.tags, cls.cases = matrix.load_corpus(cls.root, cls.spec)
        cls.sdk = json.loads(gzip.decompress((cls.directory / 'sdk-observations.json.gz').read_bytes()))

    def test_rebuild_saved_matrix(self):
        table, summary = matrix.render(self.tags, self.cases, self.spec['sdk_versions'], self.sdk)
        self.assertEqual(table.encode(), (self.directory / 'matrix.csv').read_bytes())
        rows = list(csv.DictReader(io.StringIO(table)))
        self.assertEqual(len(rows), 59 * 6)
        self.assertEqual((summary['source_events'], summary['sdk_frames'], summary['sdk_exceptions']),
                         (593, 3557, 1))
        self.assertEqual(summary['cells_with_capture'], 44 * 6)
        self.assertEqual(sum(r['reader_outcomes'] == 'no_capture' for r in rows), 15 * 6)
        self.assertEqual(summary['compact_reader_requests'], 4)
        errors = {r['sdk']: r['reader_outcomes'] for r in rows if r['event'] == 'error'}
        self.assertEqual(errors['node-7.47.0'], 'api_exception')
        self.assertEqual(errors['node-6.34.0'], 'js_object')
        old = self.sdk['python-2.8.1']['cases']['compaction']['events']
        progress, = [e for e in old if e['value']['type'] == 'response.compaction.compacting']
        self.assertEqual(progress['declared_tags'], ['response.audio.delta'])

    def test_complete_stream_requires_own_response_and_item(self):
        source = self.cases['compaction'][2]
        def changed(name, field, value):
            stream = copy.deepcopy(source)
            next(e for e in stream if e['type'] == name)[field] = value
            return stream

        switched = copy.deepcopy(source)
        switched[-1]['response']['id'] = 'resp_different'
        absent = copy.deepcopy(source)
        del absent[-1]['response']
        for invalid in (source[:-1], source[1:], source[:4] + source[5:], switched, absent,
                        changed('response.compaction.compacting', 'output_index', 9),
                        changed('response.compaction.compacting', 'item_id', 'other'),
                        changed('response.in_progress', 'sequence_number', True)):
            with self.subTest(length=len(invalid)), self.assertRaises(ValueError):
                matrix.verify_stream(invalid)

    def test_named_frames_require_final_separator_and_matching_tag(self):
        value = {'type': 'response.in_progress', 'sequence_number': 1}
        data = b': heartbeat\r\n\r\nevent: response.in_progress\r\ndata: {"type":"response.in_progress",\r\ndata: "sequence_number":1}\r\n\r\n'
        self.assertEqual(matrix.frames(data), [value])
        with self.assertRaises(ValueError):
            matrix.frames(data.rstrip())
        with self.assertRaises(ValueError):
            matrix.frames(data.replace(b'event: response.in_progress', b'event: error'))

    def test_field_comparison_accepts_exact_json_number_and_sdk_defaults(self):
        self.assertIsNone(matrix.changed_field({'n': 3}, {'n': 3.0, 'new_field': None}))
        self.assertEqual(matrix.changed_field({'n': 2**53 + 1}, {'n': float(2**53 + 1)}), '$.n')
        self.assertEqual(matrix.changed_field([1], [True]), '$[0]')
        self.assertEqual(matrix.changed_field({'n': None}, {}), '$.n')

    def test_missing_sdk_events_or_unrelated_exceptions_are_rejected(self):
        version = 'node-7.47.0'
        actor = self.sdk[version]
        for case, patch in [('stream_error', {'error': None}),
                            ('incomplete', {'error': {'api_error': True}}),
                            ('function_reasoning', {'events': []})]:
            changed = {**actor, 'cases': {**actor['cases'], case: {**actor['cases'][case], **patch}}}
            with self.subTest(case=case), self.assertRaises(ValueError):
                matrix.render(self.tags, self.cases, [version], {version: changed})

    def test_reader_cannot_credit_wrong_nested_model(self):
        capture = copy.deepcopy(self.sdk['python-2.8.1']['compact_reader'])
        terminal = capture['events'][-1]
        terminal['output_types'][0]['declared_tags'] = ['message']
        with self.assertRaisesRegex(ValueError, 'Terminal compaction'):
            matrix.verify_compact_reader(self.cases['compaction'][2], capture)

    def test_sealed_readers_reproduce_the_source_observations(self):
        issued = json.loads((self.directory / 'sealed-readers.json').read_bytes())
        receipt = matrix.checked_bytes(self.directory / 'receipt.json', issued['source_receipt_sha256'])
        expected_reader = json.loads(receipt)['readers_sha256']['tools/serve_responses/compact_client.py']
        self.assertEqual(issued['original_sse_sha256'], matrix.digest(self.cases['compaction'][1]))
        primary, rollback = issued['roles']['primary'], issued['roles']['fallback']
        self.assertNotEqual(primary['binary'], rollback['binary'])
        self.assertNotEqual(primary['manifest'], rollback['manifest'])
        python_sdks = {v for v in self.spec['sdk_versions'] if v.startswith('python-')}
        for role in (primary, rollback):
            self.assertEqual(role['client_sha256'], expected_reader)
            self.assertEqual(set(role['receipts']), python_sdks)
            for sdk, observed in role['receipts'].items():
                data = self.sdk[sdk]['compact_reader']
                encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
                self.assertEqual(observed['observed_sha256'], matrix.digest(encoded.encode()))
                self.assertEqual(observed['frames'], len(self.cases['compaction'][2]))
        self.assertEqual(issued['requests'], 2 * len(python_sdks))
        self.assertEqual(issued['model_starts'], 0)

    def test_current_method_csv_matches_default_generator(self):
        guide = (self.root / 'docs/SDK_METHOD_COMPATIBILITY.md').read_text()
        self.assertIn(f'[下载当前 CSV](evidence/{LATEST_CAMPAIGN}/matrix.csv)', guide)
        folder = self.root / 'docs/evidence' / LATEST_CAMPAIGN
        receipt = json.loads((folder / 'matrix.json').read_bytes())
        matrix.checked_bytes(folder / 'matrix.csv', receipt['matrix_sha256'])
