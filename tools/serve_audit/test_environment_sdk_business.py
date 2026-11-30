"""Reject workspace or event attribution that disagrees with the original release and SDK."""
import base64
from copy import deepcopy
import json
import unittest

from .agent_registry_business import projection
from .environment_sdk_business import verify_actor
from .sdk_business_evidence import Catalog, EVIDENCE
from .vector_file_handoff import source_document


class EnvironmentBusinessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog.published()
        cls.document = source_document()
        cls.records = json.loads((EVIDENCE/'serve-environment-sdk-20261130/issued-six-sdk-wire.json').read_bytes())

    def verify(self, sdk, actor):
        return verify_actor(actor, sdk, self.document, self.catalog, attached=True)

    def test_all_installed_sdk_projections(self):
        for sdk, actor in self.records.items():
            if sdk != 'independent-chat':
                with self.subTest(sdk=sdk):
                    self.assertEqual(len(self.verify(sdk, actor)), 27)

    def test_successful_event_post_requires_an_empty_body(self):
        sdk = 'node-7.47.0'
        actor = deepcopy(self.records[sdk])
        row = next(r for r in actor['requests'] if r['status'] == 202)
        row.update(reply={}, body_bytes=2, sdk_projection=projection({}))
        with self.assertRaises(ValueError):
            self.verify(sdk, actor)

    def test_workspace_creation_cannot_substitute_the_original_file(self):
        sdk = 'python-3.55.1'
        actor = deepcopy(self.records[sdk])
        row = next(r for r in actor['requests'] if r['method'] == 'POST' and r['schema'] == '/agents/environments')
        row['reply']['files'][0]['size_bytes'] += 1
        row['sdk_projection'] = projection(row['reply'])
        with self.assertRaises(ValueError):
            self.verify(sdk, actor)

    def test_foreign_request_cannot_be_relabelled_as_owner(self):
        sdk = 'node-6.34.0'
        actor = deepcopy(self.records[sdk])
        row = next(r for r in actor['requests'] if r['role'] == 'peer')
        row['role'] = 'owner'
        with self.assertRaises(ValueError):
            self.verify(sdk, actor)

    def test_event_frame_type_must_match_its_payload(self):
        sdk = 'python-2.8.1'
        actor = deepcopy(self.records[sdk])
        row = next(r for r in actor['requests'] if r['mime'] == 'text/event-stream')
        wire = base64.b64decode(row['sse_base64'], validate=True)
        wire = wire.replace(b'event: agent.session.idle', b'event: error', 1)
        row['sse_base64'] = base64.b64encode(wire).decode('ascii')
        with self.assertRaises(ValueError):
            self.verify(sdk, actor)

    def test_turn_history_must_belong_to_the_same_stream(self):
        sdk = 'python-2.33.0'
        actor = deepcopy(self.records[sdk])
        row = next(r for r in actor['requests'] if r['schema'].endswith('/turns'))
        row['reply']['data'][0]['id'] = 'turn_wrong'
        row['sdk_projection'] = projection(row['reply'])
        with self.assertRaises(ValueError):
            self.verify(sdk, actor)
