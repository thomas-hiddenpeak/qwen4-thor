"""Bind real browser failures and subsequent service to the measured capacity."""
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


PROOF = (Path(__file__).resolve().parents[2] /
         'docs/evidence/serve-chatkit-admission-20261203/registered-base.json')


def observed(role):
    raw = PROOF.read_bytes()
    witness = json.loads(raw)['roles'][role]
    return dict(profile=role,
                identity=dict(binary_sha256=witness['engine'],
                              protocol_sha256=witness['protocol']),
                environment=dict(lease_result_sha256=witness['lease_sha256']),
                business=dict(live=dict(observation=witness,
                    acceptance_sha256=hashlib.sha256(raw).hexdigest(),
                    evidence_sha256={live.CHATKIT_LIMIT_RECEIPT: ledger.digest(witness)})))


class ChatKitLimits(unittest.TestCase):
    def test_measured_roles_keep_the_browser_error_and_independent_chat(self):
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                witness = live.chatkit_limit_witness(observed(role))
                failure = witness['checks']['input']
                self.assertEqual(failure['native'], 'client_prompt_limit_exceeded')
                self.assertIs(failure['browser']['allow_retry'], False)
                self.assertEqual(failure['assistant_items'], 0)
                self.assertEqual(witness['independent_chat'], '42')
        primary = live.chatkit_limit_witness(observed('primary'))
        self.assertEqual(primary['checks']['rate_second']['internal_http'], 429)
        self.assertIs(primary['checks']['rate_second']['browser']['allow_retry'], True)
        self.assertEqual(primary['checks']['rate_after_window']['answer'], '42')
        self.assertGreaterEqual(primary['rate_window_milliseconds'], 60000)

    def test_changing_a_result_and_its_local_checksum_fails(self):
        row = observed('primary')
        saved = row['business']['live']
        saved['observation']['checks']['input']['browser']['allow_retry'] = True
        saved['evidence_sha256'][live.CHATKIT_LIMIT_RECEIPT] = ledger.digest(saved['observation'])
        with self.assertRaises(ValueError):
            live.chatkit_limit_witness(row)

    def test_predecessor_role_and_native_identity_are_bound(self):
        for field, key in [('environment', 'lease_result_sha256'),
                           ('identity', 'binary_sha256'), ('identity', 'protocol_sha256')]:
            with self.subTest(key=key):
                row = observed('light')
                row[field][key] = '0' * 64
                with self.assertRaises(ValueError):
                    live.chatkit_limit_witness(row)
        row = observed('light')
        row['profile'] = 'primary'
        with self.assertRaises(ValueError):
            live.chatkit_limit_witness(row)
        receipts = {live.CHATKIT_LIMIT_RECEIPT: live.CHATKIT_LIMIT_WITNESSES['primary']}
        for chain in (receipts, {**receipts, live.CHATKIT_DELEGATION_RECEIPT:
                                live.CHATKIT_DELEGATION_WITNESSES['light']}):
            with self.assertRaises(ValueError):
                live.format_for({}, chain)

    def test_only_the_qualified_ingress_can_serve_the_profiles(self):
        for role in ('primary', 'light'):
            saved = observed(role)['business']['live']
            live.verify_ingress(saved, saved['observation']['ingress'], live.CHATKIT_LIMIT_REVIEWED[role])
            with self.assertRaises(ValueError):
                live.verify_ingress(saved, '0' * 64, live.CHATKIT_LIMIT_REVIEWED[role])


if __name__ == '__main__':
    unittest.main()
