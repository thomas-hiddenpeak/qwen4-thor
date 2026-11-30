"""Replay the two actual SDK captures and reject broken tool, tenant and restart correlations."""
import base64
from copy import deepcopy
import json
import unittest

from tools.serve_audit import hosted_skill_handoff as handoff
from . import hosted_skill_profiles as profiles


class HostedSkillHandoffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        proof = json.loads((profiles.EVIDENCE/'capacity.json').read_bytes())
        cls.first = proof['roles']['primary']['sdk']
        cls.second = proof['roles']['light']['sdk']
        cls.docs = handoff.documents()

    def test_both_recorded_clients(self):
        handoff.check(self.first, 'primary', self.docs)
        handoff.check(self.second, 'light', self.docs, self.first)

    def test_reopened_session_must_retain_previous_result(self):
        previous = deepcopy(self.first)
        previous['items'][2]['call_id'] += '-other'
        with self.assertRaisesRegex(ValueError, 'Previously completed turn'):
            handoff.check(self.second, 'light', self.docs, previous)

    def test_registry_upload_digest_and_peer_ownership(self):
        for role, record in [('primary', self.first), ('light', self.second)]:
            with self.subTest(role=role):
                altered = deepcopy(record)
                if role == 'primary':
                    altered['exchanges'][0]['body']['sha256'] = '0' * 64
                else:
                    next(row for row in altered['exchanges'] if row['role'] == 'peer')['role'] = 'owner'
                with self.assertRaises(ValueError):
                    handoff.check(altered, role, self.docs, self.first if role == 'light' else None)

    def test_result_must_be_streamed_as_input(self):
        stream = dict(next(x for x in self.first['exchanges'] if x['mime'] == 'text/event-stream'))
        raw = base64.b64decode(stream['sse_base64'])
        stream['sse_base64'] = base64.b64encode(raw.replace(b'agent.session.turn.item.added',
                                                             b'agent.session.turn.item.done')).decode()
        with self.assertRaisesRegex(ValueError, 'tool-result input'):
            handoff.check_turn('primary', self.docs['primary'], self.first['items'], stream, self.first['turn'])

    def test_read_must_match_the_second_file_bytes(self):
        stream = next(x for x in self.second['exchanges'] if x['mime'] == 'text/event-stream')
        wrong = self.docs['light'].replace(b'"PASS"', b'"FAIL"')
        self.assertNotEqual(wrong, self.docs['light'])
        with self.assertRaisesRegex(ValueError, 'archived release bytes'):
            handoff.check_turn('light', wrong, self.second['items'], stream, self.second['turn'])
