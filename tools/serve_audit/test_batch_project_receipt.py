"""Replay the issued six-SDK Batches and reject incorrect control, model or tenant attribution."""
import copy
import json
import unittest

from .batch_project_receipt import campaign, verify
from .sdk_business_evidence import Catalog, CLIENTS, EVIDENCE


class IssuedBatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = EVIDENCE/'serve-issued-batch-sdks-20261201'
        cls.wire = json.loads((cls.directory/'wire.json').read_bytes())
        cls.files = json.loads((cls.directory/'file-wire.json').read_bytes())
        cls.business = json.loads((cls.directory/'business.json').read_bytes())
        cls.release = json.loads((EVIDENCE/'serve-live-media-discovery-20261201/delivery.json').read_bytes())['publication']
        cls.catalog = Catalog.published()

    def test_issued_scope(self):
        _, calls, codes, source = campaign(self.directory, CLIENTS, self.catalog)
        self.assertEqual(len(calls), source['requests'])
        self.assertEqual(codes['404'], 6)
        self.assertEqual(set(codes), {'200','404'})

    def replay(self, wire=None, files=None, business=None):
        return verify(self.wire if wire is None else wire, self.files if files is None else files,
                      self.business if business is None else business, self.release, CLIENTS, self.catalog)

    def test_rejects_misattribution(self):
        for key, value in [('version','999.0.0'),('role','peer'),('method','DELETE')]:
            with self.subTest(key=key):
                wire=copy.deepcopy(self.wire)
                wire[0]['wire'][key]=value
                with self.assertRaises(ValueError):
                    self.replay(wire=wire)
        bad=copy.deepcopy(self.wire)
        bad[-1]['wire']['trace']=bad[0]['wire']['trace']
        with self.assertRaises(ValueError):
            self.replay(wire=bad)
        with self.assertRaises(ValueError):
            self.replay(wire=self.wire[:-1])

    def test_requires_actual_both_model_answers_and_file_cleanup(self):
        for change in ('download','input','cleanup','output'):
            with self.subTest(change=change):
                biz=copy.deepcopy(self.business)
                files=copy.deepcopy(self.files)
                if change=='download':
                    next(r for r in files if r['method']=='GET')['sha256']='0'*64
                elif change=='input':
                    biz['input_bytes'][next(iter(biz['input_bytes']))]['bytes']+=1
                elif change=='cleanup':
                    files.pop()
                else:
                    biz['outputs']['peer']=biz['outputs']['owner']
                with self.assertRaises(ValueError):
                    self.replay(files=files, business=biz)
