"""Replay the Realtime credentials accepted for each native program and capacity."""
import copy
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-realtime-credential-response-20261208')


def read(name):
    return json.loads((EVIDENCE / name).read_bytes())


class RealtimeCredentialQualification(unittest.TestCase):
    def test_record_binds_each_capacity_to_its_own_request_and_lease(self):
        observed = read('profile-observations.json')
        packages = read('packages.json')
        for program, track, record, parent in (
            ('primary', 'candidate', live.REALTIME_CREDENTIAL_PRIMARY_RECORD, live.WORD_AUDIO_PRIMARY_RECORD),
            ('fallback', 'retained', live.REALTIME_CREDENTIAL_RETAINED_RECORD, live.WORD_AUDIO_RETAINED_RECORD),
        ):
            receipt, witnesses, accepted, previous, _, _ = live.REALTIME_CREDENTIAL_PREDECESSORS[record]
            self.assertEqual(previous, parent)
            self.assertEqual(observed[track]['acceptance_sha256'], accepted)
            self.assertEqual(set(witnesses), {'primary', 'light'})
            for capacity, row in observed[track]['roles'].items():
                with self.subTest(program=program, capacity=capacity):
                    self.assertEqual(ledger.digest(row), witnesses[capacity])
                    self.assertEqual((row['engine'], row['protocol']),
                                     (packages[program]['binary'], packages[program]['protocol']))
                    value = dict(format=record, profile=capacity,
                                 identity=dict(binary_sha256=row['engine'], protocol_sha256=row['protocol']),
                                 environment=dict(lease_result_sha256=row['lease_sha256']),
                                 business={'live': dict(observation=row, acceptance_sha256=accepted,
                                                        evidence_sha256={receipt: witnesses[capacity]})})
                    self.assertEqual(live.realtime_credential_witness(value), row)
                    for field, wrong in [('wire_digests', {}), ('created_tokens', 0)]:
                        changed = copy.deepcopy(value)
                        changed['business']['live']['observation']['customer'][field] = wrong
                        with self.assertRaises(ValueError):
                            live.realtime_credential_witness(changed)
                    changed = dict(value, profile='light' if capacity == 'primary' else 'primary')
                    with self.assertRaises(ValueError):
                        live.realtime_credential_witness(changed)
                    client = row['customer']
                    self.assertEqual((client['http_status'], client['created_tokens'],
                                      client['answer'], client['websocket_close']), (200, 64, '42', 1000))
                    if (program, capacity) == ('fallback', 'light'):
                        self.assertEqual(len(client['clients']), 6)
                        self.assertIsNone(client['updated_tokens'])
                        self.assertTrue(packages[program]['capture_context'][capacity]['completed_before_parent_was_registered'])
                    else:
                        self.assertFalse(packages[program]['capture_context'][capacity]['completed_before_parent_was_registered'])
                        self.assertEqual((client['negative_request_status'], client['updated_tokens']), (400, 48))

    def test_managed_session_uses_issued_grant_and_updated_budget(self):
        packages = read('packages.json')
        managed = read('managed-qualification.json')
        self.assertEqual(set(packages), {'primary', 'fallback'})
        self.assertNotEqual(packages['primary']['binary'], packages['fallback']['binary'])
        self.assertEqual((managed['model_starts'], managed['sdk_requests'], managed['realtime_sessions']), (2, 2, 2))
        self.assertTrue(managed['monitor_reaped'])
        for role, sealed in packages.items():
            with self.subTest(role=role):
                row = managed['packages'][role]
                self.assertEqual((row['manifest_sha256'], row['engine']),
                                 (sealed['manifest_sha256'], sealed['binary']))
                self.assertEqual((row['model_generation'], row['normal_stop'], row['ports_free']), (1, True, True))
                self.assertEqual(row['shipped_openapi'], sealed['openapi_sha256'])
                grant = row['credential']
                session = grant['value']
                self.assertEqual(session['modalities'], session['output_modalities'])
                self.assertEqual((session['max_response_output_tokens'], session['max_output_tokens']), (64, 64))
                self.assertEqual(session['client_secret']['value'], '[redacted client secret]')
                self.assertNotIn('transcription', session['audio']['input'])
                socket = row['websocket']
                self.assertEqual(socket['secret_sha256'], grant['secret_sha256'])
                self.assertEqual((socket['created_budget'], socket['updated_budget'], socket['answer'],
                                  socket['close_code'], row['scope']['status']), (64, 48, '42', 1000, 401))
                events = [e['type'] for e in socket['events']]
                self.assertEqual(events[0], 'session.created')
                self.assertLess(events.index('session.updated'), events.index('response.done'))
                self.assertEqual(len(set(e['id'] for e in socket['events'])), len(events))

    def test_source_bundle_pins_independent_fallback(self):
        record = read('fallback.json')
        source = record['source_bundle']
        self.assertEqual(hashlib.sha256((EVIDENCE/'rollback-source.bundle').read_bytes()).hexdigest(),
                         source['bundle_sha256'])
        self.assertEqual(source['restored'], record['source'])
        self.assertEqual(source['native_source_files'], record['changed_sources'])
        self.assertNotEqual(record['engine'], record['parent_engine'])
        self.assertEqual((len(record['sdk']), record['credential_http'], record['model_exit']), (6, 9, 0))
