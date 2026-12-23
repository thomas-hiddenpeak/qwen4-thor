"""Check that scoped, real ChatKit history observations remain bound to the tested capacity."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


EVIDENCE = (Path(__file__).resolve().parents[2] /
            'docs/evidence/serve-chatkit-history-scope-20261207')


def load(name):
    return json.loads((EVIDENCE / name).read_bytes())


class ChatKitHistoryQualification(unittest.TestCase):
    def test_observation_is_specific_to_program_capacity_and_outcome(self):
        measured = load('profile-observations.json')
        for track, record, parent in (
            ('candidate', live.CHATKIT_SCOPE_PRIMARY_RECORD, live.CHATKIT_STATUS_PRIMARY_RECORD),
            ('retained', live.CHATKIT_SCOPE_RETAINED_RECORD, live.CHATKIT_STATUS_RETAINED_RECORD),
        ):
            receipt, hashes, acceptance, predecessor, _, _ = live.CHATKIT_SCOPE_PREDECESSORS[record]
            self.assertEqual(parent, predecessor)
            self.assertEqual(acceptance, measured[track]['acceptance_sha256'])
            for role, observation in measured[track]['roles'].items():
                with self.subTest(program=track, capacity=role):
                    self.assertEqual(hashes[role], ledger.digest(observation))
                    value = dict(format=record, profile=role,
                        identity=dict(binary_sha256=observation['engine'],
                                      protocol_sha256=observation['protocol']),
                        environment=dict(lease_result_sha256=observation['lease_sha256']),
                        business={'live': dict(observation=observation, acceptance_sha256=acceptance,
                                               evidence_sha256={receipt: hashes[role]})})
                    self.assertEqual(live.chatkit_scope_witness(value), observation)
                    changed = copy.deepcopy(value)
                    changed['business']['live']['observation']['customer']['decisions']['archive.wide_get_old'] = 200
                    with self.assertRaises(ValueError):
                        live.chatkit_scope_witness(changed)
                    with self.assertRaises(ValueError):
                        live.chatkit_scope_witness(dict(value, profile='light' if role == 'primary' else 'primary'))

    def test_actual_management_and_browser_bodies_preserve_history_scope(self):
        for prefix in ('', 'fallback-'):
            receipt = load(prefix + 'business.json')
            raw = (EVIDENCE / (prefix + 'wire.json.gz')).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), receipt['wire_gzip_sha256'])
            for role, records in json.loads(gzip.decompress(raw)).items():
                with self.subTest(program=prefix, capacity=role):
                    measured = receipt['profiles'][role]
                    replies = {row['action']: row for row in records}
                    self.assertEqual(len(replies), 18)
                    self.assertEqual(len(measured['decisions']), 21)
                    self.assertTrue(all(row['path'] != '/v1/chatkit/sessions' for row in records))
                    expected = {
                        'object_not_found': ('reader.get_foreign', 'archive.narrow_get_old',
                                             'peer.get_foreign', 'archive.wide_get_foreign'),
                        'chatkit_thread_invalid': ('management.list_archive', 'management.list_all',
                                                   'archive.wide_list', 'archive.wide_get_old'),
                    }
                    for code, actions in expected.items():
                        for action in actions:
                            row = replies[action]
                            self.assertEqual(row['status'], 404 if code == 'object_not_found' else 503)
                            self.assertEqual(json.loads(row['body'])['error']['code'], code)
                    def ids(action):
                        return [item['id'] for item in json.loads(replies[action]['body'])['data']]
                    self.assertEqual(ids('management.list_reader'), [measured['thread']])
                    self.assertEqual(ids('reader.original_items'), measured['original_item_ids'])
                    self.assertEqual(ids('reader.current_items'), measured['final_item_ids'])
                    self.assertEqual(len(measured['final_item_ids']), 6)
                    self.assertEqual(measured['final_item_ids'][:4], measured['original_item_ids'])
                    self.assertEqual(json.loads(replies['archive.wide_get_recent']['body'])['id'],
                                     measured['archive_threads']['recent'])
                    self.assertEqual(measured['continued_answer'], {'revision': measured['original_revision']})
                    self.assertEqual(measured['independent_answer'], '42')
