"""Replay both recorded native capacity generations and reject changes to their wire receipts."""
from copy import deepcopy
import json
import unittest

from tools.serve_audit import vector_batch_handoff as batches


class VectorBatchHandoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        receipt = batches.ROOT / 'docs/evidence/serve-vector-batch-presentation-20261130/capacity.json'
        roles = json.loads(receipt.read_bytes())['roles']
        cls.primary, cls.light = (roles[k]['sdk'] for k in ('primary', 'light'))
        cls.contents = batches.documents()

    def test_real_generations_share_the_cancelled_batch_and_source_bytes(self):
        batches.verify(self.primary, 'primary', self.contents)
        batches.verify(self.light, 'light', self.contents, self.primary)
        self.assertEqual(self.primary['batch'], self.light['batch'])
        self.assertEqual(self.primary['files'], self.light['files'])

    def test_corrupt_transport_and_resource_state_are_rejected(self):
        def default(row):
            return next(p['wire'] for p in row['exchanges'] if 'parsed' not in p)
        def read_file(row):
            return next(p['wire'] for p in row['exchanges'] if p['wire']['path'].endswith('/content'))
        cases = (
            ('default type', lambda r: default(r)['reply'].update(object='vector_store.files_batch')),
            ('cache selection', lambda r: default(r).update(vary='Accept')),
            ('batch identity', lambda r: r.update(batch='vsfb_other')),
            ('peer cancellation', lambda r: r['exchanges'][0]['wire'].update(status=200)),
            ('cancel payload', lambda r: r['exchanges'][0]['wire'].update(request_bytes=2)),
            ('source hash', lambda r: read_file(r)['reply'].update(sha256='0'*64)),
            ('terminal counters', lambda r: r['terminal']['file_counts'].update(cancelled=0)),
            ('extra request', lambda r: r['exchanges'].append(r['exchanges'][0])),
        )
        for name, mutate in cases:
            with self.subTest(name=name):
                changed = deepcopy(self.light)
                mutate(changed)
                with self.assertRaises(ValueError):
                    batches.verify(changed, 'light', self.contents, self.primary)
