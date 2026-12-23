"""Keep replayed tool histories and the measured executable bound to each profile."""
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


RECEIPT = (Path(__file__).resolve().parents[2] /
           'docs/evidence/serve-chatkit-terminal-history-20261203/registered-base.json')


def observed(role):
    data = RECEIPT.read_bytes()
    source = json.loads(data)
    witness = source['roles'][role]
    return dict(profile=role, identity=dict(binary_sha256=witness['engine'],
                                            protocol_sha256=witness['protocol']),
                environment=source['strict_lease'],
                business=dict(live=dict(
                    observation=witness, acceptance_sha256=hashlib.sha256(data).hexdigest(),
                    evidence_sha256={live.CHATKIT_HISTORY_RECEIPT: ledger.digest(witness)})))


class ChatKitHistoryQualification(unittest.TestCase):
    def test_both_profiles_keep_the_old_history_and_ground_the_new_tool(self):
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                row = observed(role)
                client = live.chatkit_history_witness(row)['real_client']
                self.assertEqual(client['historical_items_before'], 4)
                self.assertEqual(client['historical_items_after'], 6)
                self.assertEqual(client['cross_client_http'], 404)
                self.assertEqual(client['stale_fill_http'], 409)
                self.assertEqual(client['verified_state']['old_thread_answer'], '42')
                self.assertEqual(client['verified_state']['new_thread_answer'], '668')
                self.assertEqual(client['verified_state']['public_content_type'], 'output_text')
                self.assertTrue(client['verified_state']['one_unverified_row_retained'])

    def test_rehashing_a_changed_tool_answer_cannot_replace_the_observation(self):
        row = observed('primary')
        result = row['business']['live']
        result['observation']['real_client']['verified_state']['new_thread_answer'] = '0'
        result['evidence_sha256'][live.CHATKIT_HISTORY_RECEIPT] = ledger.digest(result['observation'])
        with self.assertRaises(ValueError):
            live.chatkit_history_witness(row)

    def test_role_lease_protocol_and_executable_are_independently_bound(self):
        for field, key in (('environment', 'lease_result_sha256'),
                           ('identity', 'protocol_sha256'), ('identity', 'binary_sha256')):
            with self.subTest(key=key):
                row = observed('light')
                row[field][key] = '0' * 64
                with self.assertRaises(ValueError):
                    live.chatkit_history_witness(row)
        row = observed('light')
        row['profile'] = 'primary'
        with self.assertRaises(ValueError):
            live.chatkit_history_witness(row)
