"""Reject role swaps, broken historical chains and changed Speech wire receipts."""
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = Path(__file__).resolve().parents[2] / (
    'docs/evidence/serve-speech-voice-discovery-20261202/capacity.json')


def role_record(role):
    observation = json.loads(EVIDENCE.read_bytes())['roles'][role]
    return dict(profile=role,
                identity=dict(binary_sha256=observation['engine'],
                              protocol_sha256=observation['protocol']),
                environment=dict(lease_result_sha256=observation['lease_sha256']),
                business=dict(live=dict(
                    acceptance_sha256=live.SPEECH_SELECTION_ACCEPTANCE,
                    evidence_sha256={live.SPEECH_SELECTION_RECEIPT: ledger.digest(observation)},
                    observation=observation)))


class ConfiguredSpeechQualificationTest(unittest.TestCase):
    def test_two_official_clients_bind_their_own_role(self):
        import hashlib
        self.assertEqual(hashlib.sha256(EVIDENCE.read_bytes()).hexdigest(),
                         live.SPEECH_SELECTION_ACCEPTANCE)
        for role, sdk, other in [('primary', 'python-3.55.1', 'light'),
                                 ('light', 'node-7.47.0', 'primary')]:
            record = role_record(role)
            observed = live.speech_selection_witness(record)
            self.assertEqual(observed['sdk'], sdk)
            self.assertEqual([r['status'] for r in observed['speech']], [400, 400, 404, 200])
            with self.assertRaises(ValueError):
                live.speech_selection_witness(dict(record, profile=other))

    def test_rehashing_altered_error_or_pcm_cannot_qualify_it(self):
        for key, value, case in [('param', 'model', 0), ('code', 'bad_request', 1),
                                 ('voice', 'alloy', 3), ('pcm_sha256', '0' * 64, 3)]:
            with self.subTest(key=key):
                record = role_record('primary')
                observed = record['business']['live']
                observed['observation']['speech'][case][key] = value
                observed['evidence_sha256'][live.SPEECH_SELECTION_RECEIPT] = ledger.digest(
                    observed['observation'])
                with self.assertRaises(ValueError):
                    live.speech_selection_witness(record)

    def test_each_witness_needs_its_tested_binary_protocol_lease_and_receipt(self):
        for group, key in [('identity', 'binary_sha256'), ('identity', 'protocol_sha256'),
                           ('environment', 'lease_result_sha256')]:
            with self.subTest(key=key):
                record = role_record('light')
                record[group][key] = '0' * 64
                with self.assertRaises(ValueError):
                    live.speech_selection_witness(record)
        for field in ('acceptance_sha256', 'evidence_sha256'):
            with self.subTest(field=field):
                record = role_record('light')
                del record['business']['live'][field]
                with self.assertRaises(ValueError):
                    live.speech_selection_witness(record)

    def test_new_receipt_alone_cannot_replace_issued_prompt_voice_evidence(self):
        evidence = role_record('primary')['business']['live']['evidence_sha256']
        with self.assertRaises(ValueError):
            live.format_for({}, evidence)
