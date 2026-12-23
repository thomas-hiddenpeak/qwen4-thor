"""Bind quoted inputs and cross-capacity history to the role that executed them."""
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


RECEIPT = Path(__file__).resolve().parents[2] / (
    'docs/evidence/serve-chatkit-message-input-20261202/primary-light.json')


def record(role):
    observation = json.loads(RECEIPT.read_bytes())['roles'][role]
    return dict(profile=role,
                identity=dict(binary_sha256=observation['engine'], protocol_sha256=observation['protocol']),
                environment=dict(lease_result_sha256=observation['lease_sha256']),
                business=dict(live=dict(acceptance_sha256=live.CHATKIT_QUOTE_ACCEPTANCE,
                                        evidence_sha256={live.CHATKIT_QUOTE_RECEIPT: ledger.digest(observation)},
                                        observation=observation)))


class ChatKitQuoteQualificationTest(unittest.TestCase):
    def test_original_and_restored_quote_turns_are_distinct(self):
        self.assertEqual(hashlib.sha256(RECEIPT.read_bytes()).hexdigest(), live.CHATKIT_QUOTE_ACCEPTANCE)
        old = live.chatkit_quote_witness(record('light'))['business']
        new = live.chatkit_quote_witness(record('primary'))['business']
        turns = old['native_turns']
        self.assertEqual(old['source_revision'], 650)
        self.assertEqual(turns['create']['content_lengths'], [1])
        self.assertEqual(turns['append']['content_lengths'], [1, 0])
        self.assertEqual(turns['retry']['users'], turns['create']['users'])
        self.assertEqual(new['thread'], old['thread'])
        self.assertEqual(new['visible'][:2], old['visible'])
        self.assertEqual(set(new['visible'][2:]), {new['new_user'], new['new_assistant']})
        self.assertEqual(new['previous_response'], turns['retry']['response'])
        self.assertEqual(new['source_revision'], 652)
        self.assertEqual(json.loads(new['model_text']), {'revision': new['source_revision']})
        self.assertEqual({i['id'] for i in new['original_results']}, {i['response'] for i in turns.values()})
        self.assertTrue(all(i['denied'] == 404 for i in new['original_results']))
        for observation in (new, old):
            self.assertEqual((observation['malformed'], observation['revoked']), (400, 401))

    def test_rehashing_a_modified_answer_or_history_is_rejected(self):
        for field in ('model_text', 'previous_response', 'prior_thread_denied', 'quoted_input'):
            with self.subTest(field=field):
                candidate = record('primary')
                proof = candidate['business']['live']
                observed = proof['observation']
                observed['business'][field] = 200 if field == 'prior_thread_denied' else 'changed'
                proof['evidence_sha256'][live.CHATKIT_QUOTE_RECEIPT] = ledger.digest(observed)
                with self.assertRaises(ValueError):
                    live.chatkit_quote_witness(candidate)

    def test_role_lease_engine_and_protocol_are_bound(self):
        candidate = record('primary')
        with self.assertRaises(ValueError):
            live.chatkit_quote_witness(dict(candidate, profile='light'))
        for group, field in (('identity', 'binary_sha256'), ('identity', 'protocol_sha256'),
                             ('environment', 'lease_result_sha256')):
            with self.subTest(field=field):
                candidate = record('primary')
                candidate[group][field] = '0' * 64
                with self.assertRaises(ValueError):
                    live.chatkit_quote_witness(candidate)

    def test_schema_evidence_from_another_role_or_an_incomplete_chain_fails(self):
        for prior in (None, 'primary', 'light'):
            with self.subTest(prior=prior):
                hashes = {live.CHATKIT_QUOTE_RECEIPT: live.CHATKIT_QUOTE_WITNESSES['light']}
                if prior:
                    hashes[live.CHATKIT_SCHEMA_RECEIPT] = live.CHATKIT_SCHEMA_WITNESSES[prior]
                with self.assertRaises(ValueError):
                    live.format_for({}, hashes)
