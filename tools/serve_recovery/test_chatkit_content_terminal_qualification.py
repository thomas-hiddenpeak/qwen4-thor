"""Check the recorded browser tool exchanges and the owning capacity profiles."""

import copy
import importlib.util
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-chatkit-content-terminal-20261209')


def read(name):
    return json.loads((EVIDENCE / name).read_bytes())


def replay_module():
    spec = importlib.util.spec_from_file_location('chatkit_tool_capture', EVIDENCE / 'replay_tools.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ChatKitContentQualification(unittest.TestCase):
    def test_actual_tool_results_histories_and_foreign_read(self):
        replay = replay_module()
        proof = read('qualified-tools.json')
        members = replay.archive_members(EVIDENCE, proof['archive'])
        self.assertEqual(set(proof['cases']), {'primary-primary', 'primary-light', 'fallback-primary'})
        self.assertEqual((proof['models'], proof['responses'], proof['client_https'],
                          proof['capabilities_https']), (3, 6, 21, 3))
        for case, row in proof['cases'].items():
            with self.subTest(case=case):
                first, second, public = replay.verify_case(case, row, proof, members)
                self.assertEqual(first[-1]['item']['type'], 'client_tool_call')
                self.assertEqual(public['item'], second[-1]['item']['id'])
                self.assertEqual((row['foreign_status'], row['exit_status'], row['ports_free']),
                                 (404, 0, True))
                self.assertEqual(row['agent_sdk'], '7.47.0')

    def test_default_entry_runs_the_sealed_program_and_releases_its_resources(self):
        replay = replay_module()
        receipt = read('managed.json')
        packages = read('packages.json')['roles']
        members = replay.archive_members(EVIDENCE, receipt['archive'])
        self.assertEqual(set(receipt['cases']), {'primary', 'fallback'})
        self.assertEqual((receipt['models'], receipt['responses'], receipt['client_http']), (2, 4, 14))
        self.assertTrue(receipt['monitor_reaped'])
        for role, case in receipt['cases'].items():
            with self.subTest(role=role):
                replay.verify_case(role, case, receipt, members)
                self.assertEqual((case['package'], case['binary'], case['protocol']),
                                 (packages[role]['manifest_sha256'], packages[role]['binary'],
                                  packages[role]['protocol']))
                self.assertEqual(case['model_generation'], 1)
                self.assertTrue(case['normal_stop'] and case['owned_processes_gone'] and case['ports_free'])

    def test_changed_binding_fails_even_with_new_transport_checksums(self):
        replay = replay_module()
        proof = read('qualified-tools.json')
        case = 'primary-primary'
        row = dict(proof['cases'][case])
        members = replay.archive_members(EVIDENCE, proof['archive'])
        label = 'browser-stream'
        name = f'{case}/{label}.wire'
        original = members[name]
        sdk_name = f'{case}/sdk.json'
        sdk = json.loads(members[sdk_name])
        old = sdk['call'].encode()
        self.assertEqual(original.count(old), 1)
        members[name] = original.replace(old, b'call_other_turn')
        exchange, = [e for e in sdk['exchanges'] if e['label'] == label]
        exchange['response_bytes'] = len(members[name])
        exchange['response_sha256'] = exchange['saved_sha256'] = replay.digest(members[name])
        members[sdk_name] = json.dumps(sdk).encode()
        row['sdk'] = replay.digest(members[sdk_name])
        with self.assertRaisesRegex(ValueError, 'uncorrelated tool result'):
            replay.verify_case(case, row, proof, members)

    def test_each_program_reads_its_two_measured_capacities(self):
        observations = read('profile-observations.json')
        packages = read('packages.json')['roles']
        tools = read('qualified-tools.json')
        earlier = read('business.json')
        for role, track, fmt in (('primary', 'candidate', live.CHATKIT_CONTENT_TERMINAL_PRIMARY_RECORD),
                                 ('fallback', 'retained', live.CHATKIT_CONTENT_TERMINAL_RETAINED_RECORD)):
            filename, digests, accepted, *_ = live.CHATKIT_CONTENT_TERMINAL_PREDECESSORS[fmt]
            self.assertEqual(accepted, packages[role]['accepted_inputs'])
            self.assertEqual(digests, observations[track]['witnesses'])
            self.assertEqual(len(packages[role]['client_files']), 13)
            for capacity, observed in observations[track]['roles'].items():
                with self.subTest(role=role, capacity=capacity):
                    customer = observed['customer']
                    self.assertEqual((customer['foreign_status'], customer['canonical_part_completions']), (404, 1))
                    self.assertEqual(observed['engine'], packages[role]['binary'])
                    case = role + '-' + capacity
                    if case in tools['cases']:
                        source = tools['cases'][case]
                        self.assertEqual(customer['acquisition'], 'client_tool_read_release')
                        self.assertEqual(customer['revision'], tools['registration_revision'])
                        self.assertEqual(customer['tool_executions'], 1)
                        self.assertEqual(observed['sdk_sha256'], source['sdk'])
                    else:
                        self.assertEqual(case, 'fallback-light')
                        self.assertEqual(customer['acquisition'], 'configured_web_lookup')
                        self.assertEqual(customer['revision'], earlier['source_revision'])
                        self.assertEqual(customer['annotation_count'], 1)
                    record = dict(format=fmt, profile=capacity,
                                  identity=dict(binary_sha256=observed['engine'],
                                                protocol_sha256=observed['protocol']),
                                  environment=dict(lease_result_sha256=observed['lease_sha256']),
                                  business=dict(live=dict(observation=observed,
                                                         evidence_sha256={filename: digests[capacity]},
                                                         acceptance_sha256=accepted)))
                    self.assertEqual(ledger.digest(observed), digests[capacity])
                    self.assertEqual(live.chatkit_content_terminal_witness(record), observed)
                    other = copy.deepcopy(record)
                    other['business']['live']['observation']['customer']['foreign_status'] = 200
                    with self.assertRaises(ValueError):
                        live.chatkit_content_terminal_witness(other)


if __name__ == '__main__':
    unittest.main()
