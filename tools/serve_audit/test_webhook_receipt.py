"""Exercise the Webhook receipt validator with original packets and wrong associations."""
import copy
import json
import unittest

from .render_sdk_matrix import CATALOG, VERSIONS, sha
from .webhook_receipt import verify


class WebhookReceiptTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        evidence = CATALOG.parents[1]
        directory = evidence/'serve-webhooks-20261124'
        cls.receipt = json.loads((directory/'six-sdk-cpu.json').read_bytes())
        trace = directory/'six-sdk-cpu-wire.json'
        assert sha(trace) == cls.receipt['wire_sha256']
        cls.actors = json.loads(trace.read_bytes())
        history = evidence/cls.receipt['catalogue_source']
        assert sha(history) == cls.receipt['historical_catalogue_sha256']
        cls.events = json.loads(history.read_bytes())['tls_event_catalog']['sdk_results'][0]['data']

    def test_original_six_signed_lifecycles(self):
        ids = set()
        names = {f'{language}-{version}' for language,version in VERSIONS}
        self.assertEqual(set(self.actors), names)
        for name,actor in self.actors.items():
            rows = verify(actor,name,self.events)
            self.assertEqual(sum(row['status'] == 404 for row in rows), 4)
            ids.update(row['trace'] for row in rows)
        self.assertEqual(len(ids), self.receipt['requests'])
        self.assertEqual(self.receipt['model_starts'], 0)

    def test_bad_association_or_exposed_key_rejected(self):
        sdk = 'python-2.8.1'
        for fault in ('cursor','secret','scope','status','trace','payload','revoked','accepted','sdk'):
            obj = copy.deepcopy(self.actors[sdk])
            rows, signed = obj['requests'], obj['deliveries']
            if fault == 'cursor':
                rows[7]['query'] = 'limit=1&after=other'
            elif fault == 'secret':
                rows[1]['reply']['signing_secret'] = 'whsec_fixture'
            elif fault == 'scope':
                rows[14]['tenant'] = 'owner'
            elif fault == 'status':
                rows[11]['reply']['success'] = False
            elif fault == 'trace':
                signed[2]['request_trace'] = rows[9]['trace']
            elif fault == 'payload':
                signed[0]['payload'] += ' '
            elif fault == 'revoked':
                signed[2]['revoked_sha256'] = []
            elif fault == 'accepted':
                signed[1]['accepted_sha256'].reverse()
            else:
                obj['mode'] = 'resource'
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                verify(obj,sdk,self.events)
