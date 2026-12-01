"""Check stock SDK page projections and replay the issued cross-version Responses records."""
import copy
import json
import unittest

from .agent_registry_business import projection
from .issued_response_record import campaign, response_rows
from .response_record_business import observe
from .sdk_business_evidence import Catalog, CLIENTS, EVIDENCE


class SDKPageTest(unittest.TestCase):
    def test_uses_the_page_returned_by_node(self):
        item = {'id': 'msg_a', 'content': [{'type': 'input_text', 'text': 'published'}]}
        body = {'data': [item], 'has_more': False, 'first_id': 'msg_a', 'last_id': 'msg_a'}
        parsed = {'data': [item], 'has_more': False, 'options': {'method': 'get'}, 'body': body}
        packet = {'parsed': parsed, 'wire': {'reply': body}, 'accessor': 'resource'}
        cmd = {'op': 'list', 'resource_path': ['responses', 'inputItems']}
        self.assertEqual(observe(lambda _:packet, cmd)['sdk_projection'], projection(body))
        for key, wrong in [('data', []), ('has_more', True)]:
            with self.subTest(key=key):
                changed = dict(packet, parsed=dict(parsed, **{key:wrong}))
                with self.assertRaises(ValueError):
                    observe(lambda _:changed, cmd)


class IssuedResponseRecordTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = EVIDENCE/'serve-issued-response-records-20261201'
        cls.rows = json.loads((cls.folder/'wire.json').read_bytes())
        cls.business = json.loads((cls.folder/'business.json').read_bytes())
        cls.publication = json.loads((EVIDENCE/'serve-live-media-discovery-20261201'/
                                      'delivery.json').read_bytes())['publication']
        cls.catalog = Catalog.published()

    def test_real_records(self):
        _, packets, statuses, _ = campaign(self.folder, CLIENTS, self.catalog)
        self.assertEqual(len(packets), 42)
        self.assertEqual(statuses, {'200': 30, '404': 12})

    def test_rejects_wrong_owner_selector_or_client_claim(self):
        def check(rows):
            return response_rows(rows, self.business, self.publication, CLIENTS, self.catalog)
        for index, key, value in [(0,'query',''), (2,'version','fake'), (3,'role','peer'),
                                   (4,'status',200), (5,'trace',self.rows[0]['wire']['trace'])]:
            with self.subTest(index=index, key=key):
                rows = copy.deepcopy(self.rows)
                rows[index]['wire'][key] = value
                with self.assertRaises(ValueError):
                    check(rows)
        bad = copy.deepcopy(self.rows)
        bad[0]['accessor'] = 'resource'
        with self.assertRaises(ValueError):
            check(bad)
        bad = copy.deepcopy(self.rows)
        bad[3]['wire']['reply']['data'].reverse()
        with self.assertRaises(ValueError):
            check(bad)
        bad = copy.deepcopy(self.rows)
        bad[5]['sdk_projection'] = projection({'deleted': True})
        with self.assertRaises(ValueError):
            check(bad)
        with self.assertRaises(ValueError):
            check(self.rows[:-1])
