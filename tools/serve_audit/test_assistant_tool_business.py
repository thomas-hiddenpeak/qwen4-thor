"""Check completed, cancelled and inaccessible runs against the issued transcripts."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from .assistant_tool_business import sdk_projection, verify_actor
from .assistant_tool_sdk_evidence import assistant_packets
from .sdk_business_evidence import Catalog, CLIENTS


class AssistantToolBusinessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = Path(__file__).resolve().parents[2] / 'docs/evidence/serve-assistant-tool-sdk-20261130'
        cls.actors = json.loads((base / 'issued-six-sdk-wire.json').read_bytes())
        cls.proof = json.loads((base / 'issued-six-sdk.json').read_bytes())
        cls.catalog = Catalog.published()

    def test_each_client_reads_back_its_release(self):
        packets = assistant_packets(self.proof, self.actors, CLIENTS, self.catalog)
        self.assertEqual(len(packets) + 1, self.proof['runtime']['requests'])
        for sdk in CLIENTS:
            with self.subTest(sdk=sdk):
                actor = self.actors[sdk]
                self.assertEqual(actor['answer'], str(self.proof['revision']))
                self.assertEqual(len(set(actor['tool_calls'])), 2)

    def test_changed_message_reference_is_rejected(self):
        sdk = 'node-7.47.0'
        actor = deepcopy(self.actors[sdk])
        row = next(r for r in actor['requests'] if r['schema'].endswith('/steps') and r['query'] == 'order=asc')
        row['reply']['data'][1]['step_details']['message_creation']['message_id'] = 'msg_unrelated'
        row['sdk_projection'] = sdk_projection(row['reply'])
        with self.assertRaises(ValueError):
            verify_actor(actor, sdk, self.catalog)

    def test_replayed_cancellation_without_a_second_run_is_rejected(self):
        sdk = 'python-2.33.0'
        actor = deepcopy(self.actors[sdk])
        row = next(r for r in actor['requests'] if r['schema'].endswith('/cancel'))
        row['reply']['id'] = actor['runs'][0]
        row['sdk_projection'] = sdk_projection(row['reply'])
        with self.assertRaises(ValueError):
            verify_actor(actor, sdk, self.catalog)

    def test_sampling_values_keep_json_types_and_fractional_values(self):
        self.assertEqual(sdk_projection({'top_p': 1}), sdk_projection({'top_p': 1.0}))
        for value in (True, '1', None, .5):
            self.assertNotEqual(sdk_projection({'top_p': 1}), sdk_projection({'top_p': value}))
