import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from .issued_sip_disposition import campaign
from .sdk_business_evidence import CLIENTS, EVIDENCE, Catalog


class IssuedSipDispositionTest(unittest.TestCase):
    def setUp(self):
        self.source = EVIDENCE/'serve-sip-disposition-sdk-20261201'
        self.catalog = Catalog.published()

    def test_twelve_calls_have_twelve_successes_and_twenty_four_private_or_retired_lookups(self):
        _, rows, codes, source = campaign(self.source, CLIENTS, self.catalog)
        self.assertEqual(len(rows), 36)
        self.assertEqual(codes, {'200':12, '404':24})
        self.assertEqual(source['revision'], 638)

    def test_missing_carrier_ack_or_duplicate_http_trace_fails_after_rehash(self):
        for fault in ('ack', 'trace', 'owner'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp)
                local=root/self.source.name
                shutil.copytree(self.source, local)
                publication=root/'serve-realtime-credential-contract-20261130'
                publication.mkdir()
                shutil.copyfile(EVIDENCE/publication.name/'delivery.json',publication/'delivery.json')
                wire=local/'wire.json'
                data=json.loads(wire.read_bytes())
                case=data['cases'][0]
                rows=case['sdk']['rows']
                if fault=='ack':case['carrier'].pop()
                if fault=='trace':rows[2]['trace']=rows[0]['trace']
                if fault=='owner':rows[1]['role']='peer'
                wire.write_text(json.dumps(data))
                receipt=local/'issued.json'
                proof=json.loads(receipt.read_bytes())
                proof['verification']['wire_sha256']=hashlib.sha256(wire.read_bytes()).hexdigest()
                receipt.write_text(json.dumps(proof))
                with self.assertRaises(ValueError):
                    campaign(local,CLIENTS,self.catalog)
