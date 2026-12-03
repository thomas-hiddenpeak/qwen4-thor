"""Check capacity-specific evidence for Responses hosted tool replay."""
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


RECEIPT = (Path(__file__).resolve().parents[2] /
           'docs/evidence/serve-hosted-tool-history-20261203/registered-base.json')


def observed(role):
    data = RECEIPT.read_bytes()
    source = json.loads(data)
    witness = source['physical_roles'][role]
    return dict(profile=role,
                identity=dict(binary_sha256=witness['engine'],
                              protocol_sha256=witness['protocol']),
                environment=source['strict_leases'][role],
                business=dict(live=dict(
                    observation=witness, acceptance_sha256=hashlib.sha256(data).hexdigest(),
                    evidence_sha256={live.HOSTED_HISTORY_RECEIPT: ledger.digest(witness)})))


class HostedHistoryQualification(unittest.TestCase):
    def test_profiles_retain_original_items_and_follow_the_real_release(self):
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                value = live.hosted_history_witness(observed(role))
                self.assertEqual(value['release_answer'], str(value['observed_release']))
                self.assertEqual(value['continuation_answer'], '42')
                self.assertEqual(value['new_tool_output_items'], 0)
                self.assertEqual(value['preserved_input_items'], 7)
                self.assertEqual(value['inherited_input_items'], 9)
                self.assertEqual(value['foreign_status'], 404)
                self.assertEqual(value['invalid_statuses'], [400, 400])

    def test_recomputed_observation_hash_keeps_the_verified_semantics(self):
        for field, replacement in [('new_tool_output_items', 1),
                                   ('release_answer', 'unknown'), ('foreign_status', 200)]:
            with self.subTest(field=field):
                row = observed('primary')
                data = row['business']['live']
                data['observation'][field] = replacement
                data['evidence_sha256'][live.HOSTED_HISTORY_RECEIPT] = ledger.digest(data['observation'])
                with self.assertRaises(ValueError):
                    live.hosted_history_witness(row)

    def test_each_role_is_bound_to_its_own_lease_and_executable(self):
        row = observed('primary')
        row['environment'] = observed('light')['environment']
        with self.assertRaises(ValueError):
            live.hosted_history_witness(row)
        for item in ('protocol_sha256', 'binary_sha256'):
            row = observed('light')
            row['identity'][item] = '0' * 64
            with self.assertRaises(ValueError):
                live.hosted_history_witness(row)

    def test_primary_observation_cannot_qualify_fallback(self):
        row = observed('primary')
        row['profile'] = 'light'
        with self.assertRaises(ValueError):
            live.hosted_history_witness(row)
