"""Bind Chat media source errors and stored pages to the program that served them."""
import copy
import json
from pathlib import Path
import unittest

from tools.serve_recovery import profile_live_reuse as live


ROOT = Path(__file__).resolve().parents[2] / 'docs/evidence/serve-chat-media-source-errors-20261207'


class ChatMediaQualification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads((ROOT / 'capacity.json').read_bytes())

    def row(self, role):
        obs = self.report['roles'][role]
        return dict(profile=role, identity=dict(binary_sha256=obs['engine'], protocol_sha256=obs['protocol']),
                    environment=dict(lease_result_sha256=obs['lease_sha256']),
                    business=dict(live=dict(observation=copy.deepcopy(obs),
                        acceptance_sha256=self.report['evidence_sha256'],
                        evidence_sha256={live.CHAT_MEDIA_SOURCE_RECEIPT: live.CHAT_MEDIA_SOURCE_WITNESSES[role]})))

    def test_measured_error_and_same_stored_sources_on_both_capacities(self):
        original = json.loads((ROOT / 'business.json').read_bytes())
        for role in ('primary', 'light'):
            observed = live.chat_media_source_witness(self.row(role))
            self.assertEqual(observed['customer']['invalid'], original['roles'][role]['invalid'])
            self.assertEqual(observed['customer']['creation']['answer'], original['expected_answer'])
            self.assertEqual(self.report['profile_digests'][role], live.CHAT_MEDIA_SOURCE_REVIEWED[role])
            self.assertTrue(observed['customer']['historical_record']['parsed_parts_equal_wire'])

    def test_reject_changed_error_and_wrong_engine_or_profile(self):
        for name in ('error', 'engine', 'lease', 'role'):
            with self.subTest(name=name):
                row = self.row('primary')
                if name == 'error':
                    row['business']['live']['observation']['customer']['invalid'][0]['param'] = None
                elif name == 'engine':
                    row['identity']['binary_sha256'] = self.report['prior_engine']
                elif name == 'lease':
                    row['environment']['lease_result_sha256'] = '0' * 64
                else:
                    row['profile'] = 'light'
                with self.assertRaises(ValueError):
                    live.chat_media_source_witness(row)
