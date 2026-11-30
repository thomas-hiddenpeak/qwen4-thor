"""Reject attribution to a different SDK file, release or response."""
from copy import deepcopy
import json
import unittest

from tools.serve_audit import sdk_business_evidence as index
from tools.serve_audit.vector_file_sdk_evidence import vector_file_campaign, vector_file_packets


class VectorFileSdkEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = index.EVIDENCE/'serve-vector-file-filters-20261130'
        cls.proof = json.loads((cls.directory/'native-tls.json').read_bytes())
        cls.wire = json.loads((cls.directory/'native-tls-wire.json').read_bytes())
        cls.catalog = index.Catalog.published()

    def test_native_control_is_outside_sdk_traffic(self):
        _, packets, counts, origin = vector_file_campaign(self.directory, index.CLIENTS, self.catalog)
        self.assertEqual((len(packets), origin['requests'], origin['direct_http_controls']), (126, 126, 1))
        self.assertEqual(counts, {'200': 108, '404': 12, '409': 6})
        self.assertEqual(origin['observed'], 'qualified candidate before issuance')

    def test_wrong_store_and_wrong_source_are_rejected(self):
        for field, value in [('store', 'vs_other'), ('file', 'file_other')]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                altered = deepcopy(self.proof)
                altered['per_sdk'][index.CLIENTS[0]][field] = value
                vector_file_packets(altered, self.wire, index.CLIENTS, self.catalog)

    def test_duplicated_trace_and_changed_answer_are_rejected(self):
        for change in ('trace', 'answer'):
            with self.subTest(change=change), self.assertRaises(ValueError):
                altered = deepcopy(self.wire)
                control = altered['independent_chat']['requests'][0]
                if change == 'trace':
                    control['trace'] = altered['sdks'][index.CLIENTS[0]][0]['wire']['trace']
                else:
                    control['reply']['choices'][0]['message']['content'] = '24'
                vector_file_packets(self.proof, altered, index.CLIENTS, self.catalog)
