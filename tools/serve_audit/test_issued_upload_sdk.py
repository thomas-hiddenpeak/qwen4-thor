"""Check scoped failures and successful resource attribution against the saved SDK exchanges."""
import copy
import json
import unittest

from . import issued_upload_sdk as upload
from .sdk_business_evidence import Catalog, CLIENTS, EVIDENCE


class UploadEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = EVIDENCE/'serve-issued-upload-sdks-20261201'
        cls.rows = json.loads((cls.directory/'wire.json').read_bytes())
        cls.business = json.loads((cls.directory/'business.json').read_bytes())
        cls.catalog = Catalog.published()

    def test_issued_campaign(self):
        _, packets, statuses, _ = upload.campaign(self.directory, CLIENTS, self.catalog)
        self.assertEqual(statuses, {'200':36, '404':4})
        self.assertEqual({sdk for sdk,_ in packets}, set(CLIENTS))

    def test_changed_resource_or_outcome_cannot_be_indexed(self):
        for action, status, section, key, value in (
            ('part',200,'data','upload_id','another_upload'), ('cancel',404,'data','error','other'),
            ('download',200,'wire','reply_sha256','0'*64), ('list',200,'data','ids',[]),
            ('delete',200,'data','deleted',False), ('complete',200,'wire','version','0.0'),
            ('retrieve',404,'wire','trace',self.rows[0]['wire']['trace'])):
            with self.subTest(action=action,key=key), self.assertRaises(ValueError):
                rows = copy.deepcopy(self.rows)
                record = next(r for r in rows if r['action']==action and r['wire']['status']==status)
                record[section][key] = value
                upload.upload_rows(rows,self.business,CLIENTS,self.catalog)
