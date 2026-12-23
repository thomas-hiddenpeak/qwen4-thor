"""Check the observed ChatKit input decisions against each program and capacity."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-chatkit-thread-status-20261207')


def load(name):
    return json.loads((EVIDENCE / name).read_bytes())


class ChatKitThreadStatusProfiles(unittest.TestCase):
    def test_both_profiles_bind_their_own_parent_and_business_decisions(self):
        observed = load('profile-observations.json')
        for slot, record, parent in (
            ('candidate', live.CHATKIT_STATUS_PRIMARY_RECORD, live.EVAL_LABEL_PRIMARY_RECORD),
            ('retained', live.CHATKIT_STATUS_RETAINED_RECORD, live.EVAL_LABEL_RETAINED_RECORD),
        ):
            receipt, pins, accepted, actual_parent, _, _ = live.CHATKIT_STATUS_PREDECESSORS[record]
            self.assertEqual((actual_parent, accepted), (parent, observed[slot]['acceptance_sha256']))
            for role, obs in observed[slot]['roles'].items():
                with self.subTest(program=slot, capacity=role):
                    value = dict(format=record, profile=role, identity=dict(
                        binary_sha256=obs['engine'], protocol_sha256=obs['protocol']),
                        environment=dict(lease_result_sha256=obs['lease_sha256']),
                        business=dict(live=dict(observation=obs, acceptance_sha256=accepted,
                                                evidence_sha256={receipt: pins[role]})))
                    actual = live.chatkit_status_witness(value)['customer']
                    self.assertEqual(len(actual['denials']), 8)
                    self.assertEqual(actual['original_revision'], actual['resumed_revision'])
                    altered = copy.deepcopy(value)
                    altered['business']['live']['observation']['customer']['denials'].pop()
                    with self.assertRaises(ValueError):
                        live.chatkit_status_witness(altered)
                    with self.assertRaises(ValueError):
                        live.chatkit_status_witness(dict(value, profile='light' if role == 'primary'
                                                        else 'primary'))

    def test_payloads_match_the_recorded_http_errors_and_thread(self):
        for prefix in ('', 'fallback-'):
            proof = load(prefix + 'business.json')
            compressed = (EVIDENCE / (prefix + 'browser-wire.json.gz')).read_bytes()
            self.assertEqual(hashlib.sha256(compressed).hexdigest(), proof['wire_gzip_sha256'])
            for role, rows in json.loads(gzip.decompress(compressed)).items():
                with self.subTest(program=prefix, capacity=role):
                    outcomes = [json.loads(row['body'])['error']['code']
                                for row in rows if row['status'] == 409]
                    self.assertCountEqual(outcomes, ['chatkit_thread_locked'] * 4 +
                                          ['chatkit_thread_closed'] * 4)
                    thread = proof['profiles'][role]['thread']
                    reads = [json.loads(row['body']) for row in rows
                             if row['type'] == 'threads.get_by_id']
                    self.assertTrue(all(r['id'] == thread for r in reads))
                    self.assertEqual([r['status']['type'] for r in reads],
                                     ['locked', 'closed', 'closed'])
                    self.assertEqual(reads[0]['items'], reads[-1]['items'])
