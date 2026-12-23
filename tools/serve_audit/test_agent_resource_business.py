"""Guard the SDK method index against incorrect partial, public or cross-tenant transcripts."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import unittest

from .agent_registry_business import projection
from .agent_resource_business import verify_actor
from .agent_registry_sdk_evidence import check_write_only
from .sdk_business_evidence import Catalog


class AgentResourceReceiptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog.published()
        directory = Path(__file__).resolve().parents[2] / 'docs/evidence/serve-agent-resources-sdk-20261130'
        cls.actors = json.loads((directory / 'issued-six-sdk-wire.json').read_bytes())

    def test_native_and_generic_clients(self):
        for name in ('python-2.8.1', 'node-7.47.0'):
            with self.subTest(client=name):
                self.assertEqual(len(verify_actor(self.actors[name], name, self.catalog)), 31)

    def test_wire_and_parsed_value_cannot_both_admit_a_wrong_result(self):
        name = 'python-3.55.1'
        for change in ('parent', 'secret', 'scope', 'metadata', 'archive'):
            with self.subTest(change=change), self.assertRaises(ValueError):
                a = deepcopy(self.actors[name])
                rows = a['requests']
                if change == 'parent':
                    row = rows[7]
                    row['reply']['vault_id'] = 'vault_wrong'
                if change == 'secret':
                    row = rows[7]
                    row['reply']['auth']['token'] = '<unexpected value>'
                if change == 'scope':
                    row = rows[2]
                    row['role'] = 'owner'
                if change == 'metadata':
                    row = rows[5]
                    row['query'] = rows[4]['query']
                if change == 'archive':
                    row = rows[-1]
                    row['reply']['data'] = []
                row['sdk_projection'] = projection(None if row['status'] == 404 else row['reply'])
                verify_actor(a, name, self.catalog)

    def test_credential_creation_and_rotation_are_distinct(self):
        name = 'node-7.47.0'
        actor = deepcopy(self.actors[name])
        actor['write_only_sha256'] *= 2
        with self.assertRaisesRegex(ValueError, 'fingerprints'):
            verify_actor(actor, name, self.catalog)

    def test_disclosure_of_a_different_clients_secret(self):
        actors = deepcopy(self.actors)
        value = '35' * 32
        actors['python-2.8.1']['write_only_sha256'][0] = hashlib.sha256(value.encode()).hexdigest()
        actors['node-7.47.0']['requests'][0]['reply']['metadata']['foreign'] = value
        with self.assertRaisesRegex(ValueError, 'received a write-only credential'):
            check_write_only(actors, set(actors) - {'independent-chat'})
