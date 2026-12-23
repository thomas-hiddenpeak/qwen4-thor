"""Exercise the issued transcripts, including delivery before a model turn finishes."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from .agent_registry_business import projection
from .agent_registry_sdk_evidence import automation_packets
from .automation_sdk_business import INVOCATION, MAX_REQUESTS, TURN_ITEMS, verify_actor
from .sdk_business_evidence import Catalog, CLIENTS


class AutomationBusinessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog.published()
        directory = Path(__file__).resolve().parents[2] / 'docs/evidence/serve-agent-automation-sdk-20261130'
        cls.actors = json.loads((directory / 'issued-six-sdk-wire.json').read_bytes())
        cls.proof = json.loads((directory / 'issued-six-sdk.json').read_bytes())

    def test_each_client_reads_both_model_turns(self):
        packets = automation_packets(self.proof, self.actors, CLIENTS, self.catalog)
        self.assertEqual(len(packets) + 1, self.proof['runtime']['requests'])
        for sdk in CLIENTS:
            with self.subTest(sdk=sdk):
                actor = self.actors[sdk]
                self.assertLessEqual(len(actor['requests']), MAX_REQUESTS)
                self.assertEqual(actor['answers'], [str(self.proof['revision']), str(self.proof['revision'] + 1)])

    def test_an_answer_from_the_wrong_turn_is_rejected(self):
        sdk = 'node-7.47.0'
        actor = deepcopy(self.actors[sdk])
        row = next(r for r in reversed(actor['requests']) if r['schema'] == TURN_ITEMS)
        item = next(i for i in row['reply']['data'] if i.get('role') == 'assistant')
        item['turn_id'] = actor['turns'][0]
        row['sdk_projection'] = projection(row['reply'])
        with self.assertRaisesRegex(ValueError, 'another turn'):
            verify_actor(actor, sdk, self.catalog)

    def test_a_completed_delivery_does_not_prove_an_answer(self):
        sdk = 'python-2.8.1'
        actor = deepcopy(self.actors[sdk])
        row = next(r for r in actor['requests'] if r['schema'] == TURN_ITEMS)
        answer = next(i for i in row['reply']['data'] if i.get('role') == 'assistant')
        next(p for p in answer['content'] if p['type'] == 'output_text')['text'] = ''
        row['sdk_projection'] = projection(row['reply'])
        with self.assertRaisesRegex(ValueError, 'did not answer'):
            verify_actor(actor, sdk, self.catalog)

    def test_timed_delivery_cannot_be_attributed_to_a_manual_call(self):
        sdk = 'python-3.55.1'
        actor = deepcopy(self.actors[sdk])
        row = next(r for r in reversed(actor['requests']) if r['schema'] == INVOCATION
                   and r['status'] == 200 and r['reply']['id'] == actor['timed_invocation'])
        row['reply']['source'] = {'type': 'manual'}
        row['sdk_projection'] = projection(row['reply'])
        with self.assertRaisesRegex(ValueError, 'timer delivered'):
            verify_actor(actor, sdk, self.catalog)

    def test_a_different_release_cannot_claim_the_requests(self):
        with self.assertRaisesRegex(ValueError, 'installed bundle'):
            automation_packets(dict(self.proof, revision=self.proof['revision'] + 1),
                               self.actors, CLIENTS, self.catalog)
