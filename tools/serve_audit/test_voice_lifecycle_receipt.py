"""Check SDK attribution, tenant isolation, speech bytes and the two independent leases."""
import copy
import unittest
from unittest.mock import patch

from .render_sdk_matrix import sha
from .sdk_business_evidence import CLIENTS, EVIDENCE, Catalog
from .voice_lifecycle_receipt import campaign, check_group, read, replay


class IssuedVoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = EVIDENCE / 'serve-voice-sdk-lifecycle-20261201'
        cls.group = read(cls.root / 'node/issued.json')
        cls.clients = read(cls.root / 'node/business.json')['clients']
        cls.rows = read(cls.root / 'wire.json')[:26]

    def test_every_version_has_genuine_success_and_expected_errors(self):
        name, rows, statuses, source = campaign(self.root, CLIENTS, Catalog.published())
        self.assertEqual(name, 'issued-custom-voices')
        self.assertEqual({sdk for sdk, _ in rows}, set(CLIENTS))
        self.assertEqual(source['requests'], 80)
        self.assertEqual(statuses, {'200': 54, '404': 24, '400': 2})

    def test_attribution_and_revocation(self):
        edits = [('consent', 'invocation', 'named'), ('foreign-consent', 'role', 'alpha'),
                 ('revoked-speech', 'status', 200), ('speech', 'request_accept', '*/*'),
                 ('speech', 'response_mime', 'audio/wav')]
        for label, key, value in edits:
            with self.subTest(label=label, key=key):
                rows = copy.deepcopy(self.rows)
                next(r for r in rows if r['label'] == label)[key] = value
                with self.assertRaises(ValueError):
                    replay(rows, range(4, 6), self.group['clips'], self.clients)

    def test_asr_must_receive_this_generated_wave(self):
        rows = copy.deepcopy(self.rows)
        next(r for r in rows if r['label'] == 'asr')['request']['file']['sha256'] = self.group['clips']['sample']['sha256']
        with self.assertRaises(ValueError):
            replay(rows, range(4, 6), self.group['clips'], self.clients)

    def test_family_cannot_claim_another_version_or_an_extra_exchange(self):
        for rows in (self.rows[13:] + self.rows[:13], self.rows[:-1], self.rows + self.rows[-1:]):
            with self.assertRaises(ValueError):
                replay(rows, range(4, 6), self.group['clips'], self.clients)

    def test_unfinished_lease_and_wrong_profile_are_rejected(self):
        g = self.group
        identity = tuple(g[k] for k in ('revision', 'manifest', 'engine', 'ingress',
                                        'qualified_profile_sha256', 'publication_sha256', 'cpu_sha256'))
        path = self.root / 'node/issued.json'
        for change in ({'lease_status': 'ENV_ABORT'}, {'profile': 'primary'},
                       {'remaining_processes': 1}, {'ports_released': False}):
            with self.subTest(change=change):
                def changed(where):
                    return {**g, **change} if where == path else read(where)
                with patch('tools.serve_audit.voice_lifecycle_receipt.read', side_effect=changed):
                    with self.assertRaises(ValueError):
                        check_group(self.root, 'node', self.rows, identity, sha(path), {}, {})
