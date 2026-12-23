"""Check the captured browser, management, and service views of each tool result."""
import gzip
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live

EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-chatkit-tool-output-20261208')


def read(name):
    return json.loads((EVIDENCE / name).read_bytes())


class ToolOutputQualification(unittest.TestCase):
    def test_browser_and_management_return_the_same_completed_calls(self):
        for name, archive in [('compatibility.json', 'browser-wire.json.gz'),
                              ('fallback.json', 'fallback-wire.json.gz')]:
            proof = read(name)
            packed = (EVIDENCE / archive).read_bytes()
            self.assertEqual(hashlib.sha256(packed).hexdigest(), proof['wire_sha256'])
            captures = json.loads(gzip.decompress(packed))
            for cap, profile in proof['profiles'].items():
                client = profile['sdk']
                self.assertEqual(client['answer_mismatches'], [])
                for kind, row in client['observations'].items():
                    with self.subTest(archive=archive, capacity=cap, field=kind):
                        messages = captures[cap]
                        history, = [json.loads(body) for path, body in messages.items()
                                    if path.endswith('-' + kind + '-history.wire')]
                        items = [item for item in history['data']
                                 if item['type'] == 'client_tool_call']
                        self.assertEqual([v['call_id'] for v in items],
                                         [v['call'] for v in row['rounds']])
                        pages = [json.loads(body)['data'] for path, body in messages.items()
                                 if path.endswith('-management-items.wire')]
                        saved, = [[item for item in page if item['type'] == 'chatkit.client_tool_call']
                                  for page in pages if any(item.get('call_id') == row['call']
                                      and item.get('status') == 'completed' for item in page)]
                        self.assertEqual(len(items), len(saved))
                        for browser, managed in zip(items, saved):
                            self.assertEqual(browser['call_id'], managed['call_id'])
                            self.assertEqual(browser['arguments'], json.loads(managed['arguments']))
                            self.assertEqual(browser['status'], 'completed')
                            self.assertEqual(managed['status'], 'completed')
                            value = json.loads(managed['output'])
                            if kind == 'missing':
                                self.assertNotIn('output', browser)
                                self.assertIsNone(value)
                            elif kind == 'started':
                                self.assertIs(browser['output'], False)
                                self.assertIs(value, False)
                            else:
                                self.assertEqual(browser['output'], {'revision': proof['actual'], 'ticket': None})
                                self.assertEqual(value, browser['output'])
                        self.assertEqual(row['answer'], row['expected'])

    def test_each_packaged_capacity_is_bound_to_its_measured_response(self):
        packages = read('packages.json')
        observations = read('profile-observations.json')
        for role, track, record in [('primary', 'candidate', live.CHATKIT_TOOL_OUTPUT_PRIMARY_RECORD),
                                    ('fallback', 'retained', live.CHATKIT_TOOL_OUTPUT_RETAINED_RECORD)]:
            receipt, witnesses, accepted, *_ = live.CHATKIT_TOOL_OUTPUT_PREDECESSORS[record]
            for capacity, row in observations[track]['roles'].items():
                with self.subTest(role=role, capacity=capacity):
                    digest = ledger.digest(row)
                    self.assertEqual(witnesses[capacity], digest)
                    self.assertEqual(packages[role]['binary'], row['engine'])
                    current = dict(format=record, profile=capacity,
                                   identity=dict(binary_sha256=row['engine'], protocol_sha256=row['protocol']),
                                   environment=dict(lease_result_sha256=row['lease_sha256']),
                                   business=dict(live=dict(observation=row, acceptance_sha256=accepted,
                                                           evidence_sha256={receipt: digest})))
                    self.assertEqual(live.chatkit_tool_output_witness(current), row)
                    row['customer']['false_output'] = None
                    with self.assertRaises(ValueError):
                        live.chatkit_tool_output_witness(current)

    def test_the_normal_service_entry_answers_from_the_recorded_revision(self):
        packages = read('packages.json')
        result = read('managed-qualification.json')
        self.assertNotEqual(packages['primary']['binary'], packages['fallback']['binary'])
        self.assertEqual((result['model_starts'], result['project_answers']), (2, 6))
        self.assertEqual(result['sdk_requests'], 16)
        self.assertEqual(result['client_requests'], 16 + result['raw_requests'])
        self.assertEqual({run['role'] for run in result['packages']}, {'primary', 'fallback'})
        for run in result['packages']:
            self.assertEqual(run['observed']['model_generation'], 1)
            self.assertEqual(run['package'], packages[run['role']]['manifest_sha256'])
            self.assertEqual(run['metrics']['answers'],
                             {'record': str(result['physical_revision']), 'started': 'false', 'missing': 'MISSING'})

    def test_the_original_boolean_model_error_remains_visible(self):
        missing, started = read('initial-prompt-control.json')['observations']
        self.assertEqual(missing['model_answer'], 'MISSING')
        self.assertIs(started['tool_value'], False)
        self.assertEqual((started['expected'], started['model_answer']), ('false', 'true'))
        self.assertTrue(started['tool_value_rendered_once'])
        self.assertTrue(started['hypothetical_flip_changes_only_tool_value'])
