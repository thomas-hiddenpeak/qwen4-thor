"""The two ChatKit admission observations qualify only their tested runtime and capacity."""
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live

ROOT = Path(__file__).resolve().parents[2]
PROOF = ROOT / 'docs/evidence/serve-chatkit-browser-contract-20261202/business.json'
CASES = ROOT / 'tests/fixtures/chatkit_browser_requests.json'


def capacity(role):
    observed = json.loads(PROOF.read_bytes())['roles'][role]
    observed['role'] = role
    observed['lease_sha256'] = observed.pop('lease')
    return dict(profile=role, identity=dict(binary_sha256=observed['engine'],
                    protocol_sha256=observed['protocol']),
                environment=dict(lease_result_sha256=observed['lease_sha256']),
                business=dict(live=dict(observation=observed, acceptance_sha256=live.CHATKIT_ADMISSION_ACCEPTANCE,
                    evidence_sha256={live.CHATKIT_ADMISSION_RECEIPT: ledger.digest(observed)})))


class ChatKitBrowserAdmissionQualification(unittest.TestCase):
    def test_both_observations_cover_the_registered_browser_operations(self):
        self.assertEqual(hashlib.sha256(PROOF.read_bytes()).hexdigest(), live.CHATKIT_ADMISSION_ACCEPTANCE)
        cases = json.loads(CASES.read_bytes())
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                obs = live.chatkit_admission_witness(capacity(role))
                self.assertEqual(set(obs['rejected']), set(cases))
                for name, result in obs['rejected'].items():
                    self.assertEqual((result['status'], result['param']), (400, cases[name]['param']))
                self.assertTrue(obs['state_equal_after_rejections'])
                self.assertNotEqual(obs['original_title'], obs['new_title'])
                self.assertEqual((obs['explicit_null_result']['status'], obs['missing_thread']['status'],
                                  obs['cross_project'], obs['revoked_session']['status']), (409, 404, 404, 401))
                self.assertEqual((obs['fresh_chat'], obs['invalid_metadata_writes_rejected']), ('42', 2))

    def test_recomputed_digest_cannot_substitute_changed_state_or_wire(self):
        for field, replacement in (('state_equal_after_rejections', False), ('new_title', 'unexpected'),
                                   ('rejected', {}), ('explicit_null_result', {'status': 400})):
            with self.subTest(field=field):
                candidate = capacity('primary')
                data = candidate['business']['live']
                data['observation'][field] = replacement
                data['evidence_sha256'][live.CHATKIT_ADMISSION_RECEIPT] = ledger.digest(data['observation'])
                with self.assertRaises(ValueError):
                    live.chatkit_admission_witness(candidate)

    def test_role_binary_protocol_and_lease_must_match(self):
        with self.assertRaises(ValueError):
            live.chatkit_admission_witness(dict(capacity('primary'), profile='light'))
        for group, field in (('identity', 'binary_sha256'), ('identity', 'protocol_sha256'),
                             ('environment', 'lease_result_sha256')):
            with self.subTest(field=field):
                candidate = capacity('light')
                candidate[group][field] = '0' * 64
                with self.assertRaises(ValueError):
                    live.chatkit_admission_witness(candidate)

    def test_missing_or_cross_role_quote_predecessor_is_rejected(self):
        for previous in (None, 'light', 'primary'):
            with self.subTest(previous=previous):
                evidence = {live.CHATKIT_ADMISSION_RECEIPT: live.CHATKIT_ADMISSION_WITNESSES['primary']}
                if previous:
                    evidence[live.CHATKIT_QUOTE_RECEIPT] = live.CHATKIT_QUOTE_WITNESSES[previous]
                with self.assertRaises(ValueError):
                    live.format_for({}, evidence)
