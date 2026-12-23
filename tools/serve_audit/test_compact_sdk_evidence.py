"""Prevent unrelated or damaged captures from qualifying a signed continuation."""
from collections import Counter
from copy import deepcopy
import json
import unittest

from .agent_registry_business import projection
from .compact_sdk_evidence import actor_rows, compact_campaign
from .project_review_business import sdk_projection
from .sdk_business_evidence import Catalog, CLIENTS, EVIDENCE


class IssuedCompaction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = EVIDENCE/'serve-sdk-routes-20261126'
        cls.actors = json.loads((cls.directory/'compact-six-sdk-wire-20261130.json').read_bytes())
        cls.publication = json.loads((EVIDENCE/'serve-hosted-skill-archives-20261130/delivery.json').read_bytes())['publication']
        cls.catalog = Catalog.published()

    def test_real_standard_and_beta_and_distinct_first_attempt(self):
        _, packets, counts, _ = compact_campaign(EVIDENCE, CLIENTS, self.catalog)
        self.assertEqual(len(packets), 25)
        self.assertEqual(counts, Counter({'200': 19, '400': 6}))
        self.assertEqual({r['trace'] for _, r in packets if r['status'] == 400},
                         {self.actors[sdk]['rows'][2]['trace'] for sdk in CLIENTS})

    def test_altered_selector_owner_denial_or_original_release_are_rejected(self):
        sdk = 'node-6.34.0'
        for change in ('selector', 'sdk-accessor', 'foreign-status', 'foreign-content', 'original'):
            with self.subTest(change=change):
                actor = deepcopy(self.actors[sdk])
                standard, beta, peer, owner = actor['rows']
                if change == 'selector':
                    beta['query'] = ''
                elif change == 'sdk-accessor':
                    beta['accessor'] = 'resource'
                elif change == 'foreign-status':
                    peer['status'] = 200
                elif change == 'foreign-content':
                    peer['reply']['error']['message'] += peer['body']['input'][0]['id']
                else:
                    report = standard['body']['input'][1]
                    report['content'] = report['content'].replace('"publication_revision": 634', '"publication_revision": 635')
                with self.assertRaises(ValueError):
                    actor_rows(actor, sdk, self.publication, self.catalog)

    def test_wrong_seal_and_wrong_model_answer_are_rejected_even_if_reader_and_wire_agree(self):
        sdk = 'python-2.8.1'
        for change in ('other-window', 'answer'):
            with self.subTest(change=change):
                actor = deepcopy(self.actors[sdk])
                _, beta, _, owner = actor['rows']
                if change == 'other-window':
                    owner['body']['input'] = beta['reply']['output']
                else:
                    reply = owner['reply']
                    message, = [item for item in reply['output'] if item['type'] == 'message']
                    message['content'][0]['text'] = '635'
                    actor['answer'] = '635'
                    owner['sdk_projection'] = projection(sdk_projection(reply))
                with self.assertRaises(ValueError):
                    actor_rows(actor, sdk, self.publication, self.catalog)
