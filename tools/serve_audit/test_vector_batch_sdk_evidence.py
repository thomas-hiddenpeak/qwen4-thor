"""Keep raw HTTP controls, effective cancellations and original project files bound to their SDKs."""
from copy import deepcopy
import json
import unittest

from tools.serve_audit import sdk_business_evidence as index
from tools.serve_audit.vector_batch_sdk_evidence import (LEAD, check_controls, vector_batch_campaign,
                                                        vector_batch_packets)


class VectorBatchSdkEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = index.EVIDENCE/'serve-vector-batch-presentation-20261130'
        def read(name):
            return json.loads((cls.directory/name).read_bytes())
        cls.proof = read('candidate.json')
        cls.wire = read('sdk-wire.json')
        cls.summaries = read('candidate-requests.json')
        cls.catalog = index.Catalog.published()

    def test_all_six_cancelled_running_batches(self):
        _, packets, statuses, origin = vector_batch_campaign(self.directory, index.CLIENTS, self.catalog)
        self.assertEqual((len(packets), statuses, origin['direct_http_controls']),
                         (87, {'200':74,'404':13}, 4))
        successful = {(sdk, row['trace']) for sdk,row in packets
                      if row['path'].endswith('/cancel') and row['status'] == 200}
        self.assertTrue(all((sdk,witness['first_cancel']) in successful and
                            (sdk,witness['repeat_cancel']) in successful
                            for sdk,witness in self.proof['execution'].items()))
        raw = {packet['wire']['trace'] for packet in self.wire['standard']}
        self.assertFalse(raw.intersection(row['trace'] for _,row in packets))

    def test_wrong_claim_or_repeated_trace_is_rejected(self):
        for field, value in [('state','queued'), ('store','vs_other'), ('trace','req-'+'0'*32)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                proof = deepcopy(self.proof)
                proof['execution'][LEAD]['claim'][field] = value
                vector_batch_packets(proof,self.wire,self.summaries,index.CLIENTS,self.catalog)
        summaries = deepcopy(self.summaries)
        summaries[0]['request_id'] = summaries[1]['request_id']
        with self.assertRaises(ValueError):
            vector_batch_packets(self.proof,self.wire,summaries,index.CLIENTS,self.catalog)

    def test_cached_public_controls_preserve_their_type_and_payload(self):
        final = next(packet['wire']['reply'] for packet in self.wire[LEAD]
                     if packet['wire']['trace'] == self.proof['execution'][LEAD]['repeat_cancel'])
        control = self.proof['control']
        path = '/vector_stores/'+control['store']+'/file_batches'
        fields = dict(file_ids=[control['file']])
        for field,value in [('sdk_version','3.55.1'),('vary','Accept'),('method','POST')]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                packets = deepcopy(self.wire['standard'])
                packets[2]['wire'][field] = value
                check_controls(packets,final,path,fields)
        packets = deepcopy(self.wire['standard'])
        packets[0]['wire']['reply']['object'] = 'vector_store.files_batch'
        with self.assertRaises(ValueError):
            check_controls(packets,final,path,fields)

    def test_changed_sdk_decode_is_rejected_even_when_native_wire_matches(self):
        wire = deepcopy(self.wire)
        first = next(p for p in wire[LEAD] if p['wire']['trace'] == self.proof['execution'][LEAD]['first_cancel'])
        first['parsed']['object'] = 'vector_store.file_batch'
        with self.assertRaises(ValueError):
            vector_batch_packets(self.proof,wire,self.summaries,index.CLIENTS,self.catalog)
