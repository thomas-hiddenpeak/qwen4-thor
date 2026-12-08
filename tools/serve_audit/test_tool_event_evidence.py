"""Exercise the complete archived streams and the SDK event coverage join."""
import copy
import csv
import gzip
import io
import json
import unittest
from pathlib import Path

from . import tool_event_evidence as evidence


class RetainedToolEvents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parents[2]
        cls.folder = cls.root / 'docs/evidence' / evidence.DIRECTORY
        cls.data = json.loads(gzip.decompress((cls.folder / 'observations.json.gz').read_bytes()))
        spec = json.loads((cls.folder / 'sources.json').read_bytes())
        cls.tags, cls.cases = evidence.baseline.load_corpus(cls.root, spec)

    def test_rebuild_combined_matrix_and_separate_unobserved_events(self):
        table, counts = evidence.joined(self.root, self.data)
        self.assertEqual(table.encode(), (self.folder / 'matrix.csv').read_bytes())
        self.assertEqual((counts['source_events'], counts['captured_event_types'], counts['case_requests']),
                         (666, 48, 84))
        self.assertEqual((counts['additional_stock_requests'], counts['compatible_tool_requests']), (12, 8))
        rows = {(r['event'], r['sdk']): r for r in csv.DictReader(io.StringIO(table))}
        for sdk in self.data:
            command = rows['response.shell_call_command.done', sdk]
            self.assertEqual(command['sdk_capture_cases'], 'local_command')
            self.assertEqual(rows['response.shell_call_output_content.done', sdk]['reader_outcomes'],
                             'no_capture')
            if sdk in ('python-2.8.1', 'python-2.33.0'):
                self.assertEqual((command['reader_outcomes'], command['compatible_reader_cases']),
                                 ('fallback_model', 'local_command'))
        self.assertEqual(len(rows), 59 * 6)

    def test_independent_packages_consumed_each_complete_stream(self):
        base = self.root / 'docs/evidence' / evidence.baseline.DIRECTORY
        receipt = json.loads((self.folder / 'sealed-readers.json').read_bytes())
        cpu = json.loads(evidence.checked_bytes(self.folder / 'receipt.json', receipt['source_receipt_sha256']))
        prior = json.loads(evidence.checked_bytes(base / 'receipt.json', receipt['original_compaction_receipt_sha256']))
        original = json.loads(gzip.decompress(evidence.checked_bytes(base / 'sdk-observations.json.gz',
                                                                     prior['observations_sha256'])))
        self.assertEqual((receipt['requests'], receipt['model_starts']), (24, 0))
        self.assertEqual(receipt['requests_by_case'], dict(compaction=8, local_command=8, mcp_failure=8))
        primary, rollback = receipt['roles']['primary'], receipt['roles']['fallback']
        self.assertNotEqual(primary['manifest'], rollback['manifest'])
        self.assertNotEqual(primary['binary'], rollback['binary'])
        for role in (primary, rollback):
            self.assertEqual(role['client_sha256'], cpu['reader_sha256'])
            self.assertEqual(set(role['receipts']), {sdk for sdk in self.data if sdk.startswith('python-')})
            for sdk, recorded in role['receipts'].items():
                expected = {'compaction': original[sdk]['compact_reader'], **self.data[sdk]['compatible_reader']}
                self.assertEqual(set(recorded), set(expected))
                for name, observation in expected.items():
                    encoded = json.dumps(observation, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
                    self.assertEqual(recorded[name]['observed_sha256'], evidence.digest(encoded.encode()))
                    self.assertEqual(recorded[name]['frames'], len(observation['events']))

    def test_truncated_command_cannot_reuse_terminal_evidence(self):
        cases = copy.deepcopy(self.cases)
        changed = next(e for e in cases['local_command'][2] if e['type'] == 'response.shell_call_command.delta')
        changed['delta'] = ''
        with self.assertRaisesRegex(ValueError, 'command fragments'):
            evidence.retained_tools(cases)

    def test_failure_must_belong_to_the_recorded_mcp_item(self):
        cases = copy.deepcopy(self.cases)
        changed = next(e for e in cases['mcp_failure'][2] if e['type'] == 'response.mcp_call.failed')
        changed['item_id'] = 'mcp_other'
        with self.assertRaisesRegex(ValueError, 'retained MCP error'):
            evidence.retained_tools(cases)

    def test_complete_catalog_does_not_hide_a_misclassified_event(self):
        data = copy.deepcopy(self.data)
        events = data['python-2.8.1']['compatible_reader']['local_command']['events']
        changed = next(e for e in events if e['value']['type'] == 'response.shell_call_command.done')
        changed['declared_tags'] = ['response.audio.delta']
        with self.assertRaisesRegex(ValueError, 'response.shell_call_command.done'):
            evidence.joined(self.root, data)
