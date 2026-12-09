"""Bind ChatKit's observed cancellation to the binary that also completed the release lookup."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-chatkit-browser-deadline-20261209')
PREVIOUS = EVIDENCE.parent / 'serve-chatkit-content-terminal-20261209'


def read(name):
    return json.loads((EVIDENCE / name).read_bytes())


def module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


class ChatKitBrowserInterruptionQualification(unittest.TestCase):
    def test_native_http_terminals_and_job_settlement(self):
        replay = module(EVIDENCE / 'replay_device.py')
        report = read('device.json')
        self.assertEqual(replay.replay(EVIDENCE), report['browser_events'])
        self.assertEqual(report['public_requests'], 16)

    def test_release_lookup_on_each_standard_and_managed_entry(self):
        replay = module(EVIDENCE / 'replay_release.py')
        original = module(PREVIOUS / 'replay_tools.py')
        packages = read('packages.json')['roles']
        expected = {
            'qualified-tools.json': {'primary-primary', 'primary-light', 'fallback-primary', 'fallback-light'},
            'managed-plain-failure.json': {'fallback'},
            'managed.json': {'primary', 'fallback'},
        }
        for name, cases in expected.items():
            receipt = read(name)
            self.assertEqual(set(receipt['cases']), cases)
            members = replay.archive_members(EVIDENCE, receipt['archive'])
            for case, observed in receipt['cases'].items():
                with self.subTest(receipt=name, case=case):
                    role = case.split('-')[0]
                    self.assertEqual(observed['binary'], packages[role]['binary'])
                    replay.verify_case(case, observed, receipt, members)
                    if name == 'managed.json':
                        self.assertEqual(observed['answer_mode'], 'schema')
                        self.assertTrue(observed['schema_valid'])
                    elif observed['single_integer_exact']:
                        original.verify_case(case, observed, receipt, members)
                    else:
                        with self.assertRaisesRegex(ValueError, 'wrong final answer'):
                            original.verify_case(case, observed, receipt, members)
                    self.assertEqual(observed['foreign_status'], 404)
                    if name != 'qualified-tools.json':
                        self.assertEqual(observed['package'], packages[role]['manifest_sha256'])
                        self.assertTrue(observed['normal_stop'] and observed['owned_processes_gone'])
                        self.assertTrue(observed['ports_free'])

    def test_schema_cannot_encode_the_expected_tool_result(self):
        replay = module(EVIDENCE / 'replay_release.py')
        receipt = read('managed.json')
        case = 'primary'
        row = receipt['cases'][case]
        members = replay.archive_members(EVIDENCE, receipt['archive'])
        agent_path = case + '/agent.wire'
        sdk_path = case + '/sdk.json'
        agent = json.loads(members[agent_path])
        sdk = json.loads(members[sdk_path])
        schema = agent['text']['format']['schema']
        schema['properties']['revision']['enum'] = [receipt['registration_revision']]
        sdk['schema'] = schema
        members[agent_path] = json.dumps(agent).encode()
        exchange, = [item for item in sdk['exchanges'] if item['label'] == 'agent']
        exchange['response_bytes'] = len(members[agent_path])
        exchange['saved_sha256'] = exchange['response_sha256'] = replay.digest(members[agent_path])
        members[sdk_path] = json.dumps(sdk).encode()
        row['sdk'] = replay.digest(members[sdk_path])
        with self.assertRaisesRegex(ValueError, 'different registered schema'):
            replay.verify_case(case, row, receipt, members)
        for text in ('{"revision":true}', '{"revision":"738"}', '{"revision":739}',
                     '{"revision":738,"revision":738}', '{"revision":738,"other":0}'):
            with self.subTest(text=text):
                self.assertFalse(replay.matches_revision(text, 738))

    def test_failed_original_service_entry_is_reproducible(self):
        replay = module(EVIDENCE / 'replay_release.py')
        report = read('managed-plain-failure.json')
        self.assertEqual(replay.replay(EVIDENCE, original_failure=True), (0, 1))
        self.assertFalse(report['primary_started'])
        self.assertEqual(report['lease_status'], 'COMMAND_FAILED')
        self.assertTrue(report['visible_marker_absent_from_stored_request'])
        self.assertIn('</q4t_reasoning>', report['cases']['fallback']['answer'])
        self.assertEqual(replay.replay(EVIDENCE, managed=True), (2, 2))

    def test_original_single_integer_failures_remain_visible(self):
        quality = read('lookup-format.json')
        direct = read('qualified-tools.json')
        self.assertEqual((quality['status'], quality['exact_single_integer']), ('PARTIAL', 1))
        self.assertEqual(quality['expected_revision'], direct['registration_revision'])
        for case, original in quality['cases'].items():
            with self.subTest(case=case):
                row = direct['cases'][case]
                self.assertEqual(row['answer'], original['answer'])
                self.assertEqual(row['single_integer_exact'], original['exact'])
                self.assertEqual(row['revision_occurrences'], original['tokens_repeating_revision'])

    def test_capacity_reader_binds_the_interrupted_jobs_to_the_owning_program(self):
        observations = read('profile-observations.json')
        faults = read('device.json')['cases']
        fault_hash = hashlib.sha256((EVIDENCE / 'device.json').read_bytes()).hexdigest()
        for role, track, fmt in (
                ('primary', 'candidate', live.CHATKIT_BROWSER_DEADLINE_PRIMARY_RECORD),
                ('fallback', 'retained', live.CHATKIT_BROWSER_DEADLINE_RETAINED_RECORD)):
            filename, digests, accepted, *_ = live.CHATKIT_BROWSER_DEADLINE_PREDECESSORS[fmt]
            self.assertEqual(observations[track]['acceptance_sha256'], accepted)
            self.assertEqual(observations[track]['witnesses'], digests)
            case = faults[role]
            for capacity, row in observations[track]['roles'].items():
                with self.subTest(role=role, capacity=capacity):
                    customer = row['customer']
                    self.assertEqual(row['engine'], case['binary'])
                    self.assertEqual(customer['acquisition'], 'client_tool_read_release')
                    self.assertEqual(customer['tool_executions'], 1)
                    quality = read('lookup-format.json')['cases'][role + '-' + capacity]
                    self.assertEqual(customer['single_integer_exact'], quality['exact'])
                    self.assertEqual(customer['revision_occurrences'], quality['tokens_repeating_revision'])

                    fault = customer['browser_interruption']
                    self.assertEqual(fault['receipt_sha256'], fault_hash)
                    self.assertEqual(fault['source_sha256'], case['private_receipt_sha256'])
                    self.assertEqual(fault['streams'], {key: case[key]['raw_sha256']
                                                        for key in ('deadline', 'stopping')})
                    for key in ('deadline_job', 'stop_job'):
                        self.assertEqual(fault[key], case[key]['id'])
                        self.assertEqual(case[key]['status'], 'cancelled')
                    self.assertIs(fault['retryable'], False)
                    binding = dict(format=fmt, profile=capacity,
                                   identity=dict(binary_sha256=row['engine'], protocol_sha256=row['protocol']),
                                   environment=dict(lease_result_sha256=row['lease_sha256']),
                                   business=dict(live=dict(observation=row, acceptance_sha256=accepted,
                                                          evidence_sha256={filename: digests[capacity]})))
                    self.assertEqual(ledger.digest(row), digests[capacity])
                    self.assertEqual(live.chatkit_browser_deadline_witness(binding), row)
                    altered = copy.deepcopy(binding)
                    other = 'fallback' if role == 'primary' else 'primary'
                    altered['business']['live']['observation']['customer']['browser_interruption']['stop_job'] = (
                        faults[other]['stop_job']['id'])
                    with self.assertRaises(ValueError):
                        live.chatkit_browser_deadline_witness(altered)


if __name__ == '__main__':
    unittest.main()
