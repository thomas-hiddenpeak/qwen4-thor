"""Validate the retained ChatKit messages, capabilities and leases used by the package."""
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


RECEIPT = Path(__file__).resolve().parents[2] / (
    'docs/evidence/serve-chatkit-output-format-20261202/discovery.json')


def record(role):
    observed = json.loads(RECEIPT.read_bytes())['roles'][role]
    return dict(profile=role,
                identity=dict(binary_sha256=observed['engine'], protocol_sha256=observed['protocol']),
                environment=dict(lease_result_sha256=observed['lease_sha256']),
                business=dict(live=dict(acceptance_sha256=live.CHATKIT_SCHEMA_ACCEPTANCE,
                                        evidence_sha256={live.CHATKIT_SCHEMA_RECEIPT: ledger.digest(observed)},
                                        observation=observed)))


class ChatKitSchemaQualificationTest(unittest.TestCase):
    def test_two_typed_messages_and_observed_role_discovery(self):
        self.assertEqual(hashlib.sha256(RECEIPT.read_bytes()).hexdigest(), live.CHATKIT_SCHEMA_ACCEPTANCE)
        for role, other in [('primary', 'light'), ('light', 'primary')]:
            candidate = record(role)
            observed = live.chatkit_schema_witness(candidate)
            objects = observed['authenticated_objects']
            self.assertEqual(objects['old']['schema']['properties'], {'revision': {'type': 'integer'}})
            self.assertEqual(objects['current']['schema']['properties'], {'desired': {'type': 'string'}})
            self.assertNotEqual(objects['old']['response'], objects['current']['response'])
            self.assertEqual(observed['discovery']['lease'] == observed['lease_sha256'], role == 'primary')
            with self.assertRaises(ValueError):
                live.chatkit_schema_witness(dict(candidate, profile=other))
        restored = record('light')['business']['live']['observation']['readback']
        self.assertEqual([(item['peer_thread'], item['peer_response']) for item in restored['items']],
                         [(404, 404), (404, 404)])

    def test_rehashing_changed_schema_discovery_or_retained_content_is_rejected(self):
        for key in ('schema', 'wire', 'content', 'lease'):
            with self.subTest(key=key):
                candidate = record('light')
                proof = candidate['business']['live']
                observed = proof['observation']
                if key == 'schema':
                    observed['authenticated_objects']['old']['schema']['properties']['revision']['type'] = 'string'
                elif key == 'content':
                    observed['readback']['items'][0]['content'] = '0' * 64
                else:
                    observed['discovery'][key] = '0' * 64
                proof['evidence_sha256'][live.CHATKIT_SCHEMA_RECEIPT] = ledger.digest(observed)
                with self.assertRaises(ValueError):
                    live.chatkit_schema_witness(candidate)

    def test_generation_requires_the_tested_engine_protocol_and_lease(self):
        for group, field in [('identity', 'binary_sha256'), ('identity', 'protocol_sha256'),
                             ('environment', 'lease_result_sha256')]:
            with self.subTest(field=field):
                candidate = record('primary')
                candidate[group][field] = '0' * 64
                with self.assertRaises(ValueError):
                    live.chatkit_schema_witness(candidate)

    def test_new_receipt_alone_cannot_replace_program_qualification(self):
        proof = record('light')['business']['live']['evidence_sha256']
        with self.assertRaises(ValueError):
            live.format_for({}, proof)
