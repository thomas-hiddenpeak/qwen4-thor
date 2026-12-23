"""Ensure the Agent business index cannot silently accept a wrong tenant, configuration or cursor."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from .agent_registry_business import verify_actor
from .sdk_business_evidence import Catalog


class AgentRegistryReceiptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog.published()
        proof = Path(__file__).resolve().parents[2] / 'docs/evidence/serve-agents-sdk-20261130'
        cls.actors = json.loads((proof / 'issued-six-sdk-wire.json').read_bytes())

    def setUp(self):
        self.sdk = 'python-3.55.1'
        self.actor = deepcopy(self.actors[self.sdk])
        self.rows = self.actor['requests']

    def verify(self):
        return verify_actor(self.actor, self.sdk, self.catalog)

    def test_both_sdk_accessors(self):
        for sdk in ('node-6.34.0', 'python-3.55.1'):
            with self.subTest(sdk=sdk):
                self.assertEqual(len(verify_actor(self.actors[sdk], sdk, self.catalog)), 16)

    def test_authenticated_role_observed_on_wire(self):
        self.rows[3]['role'] = 'owner'
        with self.assertRaisesRegex(ValueError, 'tenant'):
            self.verify()

    def test_exact_beta_selector(self):
        self.rows[0]['beta'] = 'assistants=v2'
        with self.assertRaisesRegex(ValueError, 'selector'):
            self.verify()

    def test_repeated_cursor(self):
        self.rows[8]['query'] = self.rows[7]['query']
        with self.assertRaisesRegex(ValueError, 'cursor'):
            self.verify()

    def test_duplicate_page_with_valid_sdk_projection(self):
        self.rows[8].update(reply=self.rows[7]['reply'], sdk_projection=self.rows[7]['sdk_projection'])
        with self.assertRaisesRegex(ValueError, 'pages'):
            self.verify()

    def test_update_must_survive_readback(self):
        self.rows[10].update(reply=self.rows[1]['reply'], sdk_projection=self.rows[1]['sdk_projection'])
        with self.assertRaisesRegex(ValueError, 'read-after-update'):
            self.verify()

    def test_named_and_generic_accessors_remain_distinct(self):
        self.actor['mode'] = 'generic'
        with self.assertRaisesRegex(ValueError, 'misattributed'):
            self.verify()
