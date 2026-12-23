"""Offline regression checks for the three creation paths, including async errors."""
from collections import Counter
from copy import deepcopy
import csv
import io
import unittest

from tools.serve_audit import file_receipt_matrix as matrix

PYTHON = 'python-3.55.1'
NODE = 'node-7.47.0'


class FileReceipts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = matrix.inputs(matrix.EVIDENCE)

    def reject(self, edit):
        versions, data, extra = deepcopy(self.source)
        edit(data, extra)
        with self.assertRaises(ValueError):
            list(matrix.rows(versions, data, extra))

    def test_complete_published_matrix(self):
        raw = matrix.build()
        self.assertEqual(raw.encode(), (matrix.EVIDENCE/matrix.DIRECTORY/'matrix.csv').read_bytes())
        self.assertTrue(raw.startswith(matrix.chat.build()))
        rows = list(csv.DictReader(io.StringIO(raw)))
        self.assertEqual(len(rows), 358)
        self.assertEqual(len({(r['path'],r['sdk'],r['operation'],r['format'],r['case']) for r in rows}), len(rows))
        files = [r for r in rows if r['source'] == 'native_tls_fixture']
        self.assertEqual(sum(int(r['http_attempts']) for r in files), 130)
        self.assertEqual(Counter(r['operation'] for r in files),
                         dict(automatic_retry_sync=12, automatic_retry_async=18, lookup_sync=16,
                              lookup_async=24, submit_sync=12, submit_async=18))
        self.assertEqual(Counter(r['outcome'] for r in files),
                         {'200/same_id': 60, '409/idempotency_key_conflict': 30,
                          '409/stored_write_outcome_unknown': 10})
        self.assertEqual(Counter(r['evidence'] for r in files), {matrix.STAGE: 60, matrix.DIRECTORY: 40})
        for row in files:
            if row['operation'].startswith('automatic_retry'):
                self.assertEqual((row['retry_counts'], row['http_attempts']), ('0 1', '2'))
            else:
                self.assertEqual((row['retry_counts'], row['http_attempts']), ('0', '1'))

    def test_require_async_and_node(self):
        self.reject(lambda _, a: a['calls'].pop(PYTHON))
        self.reject(lambda d, _: d['recovered'].pop(NODE))
        self.reject(lambda d, _: d['refused']['checks'][NODE].update(version='6.34.0'))
        self.reject(lambda _, a: a.update(model_starts=1))
        self.reject(lambda _, a: a.update(closed=False))

    def test_identical_resource_on_each_attempt(self):
        for index in range(9):
            with self.subTest(index=index):
                self.reject(lambda _, a: a['calls'][PYTHON]['events'][index].update(id='file_'+'1'*32))
        self.reject(lambda d, _: d['recovered'][NODE]['events'][1].update(retry='0'))
        self.reject(lambda d, _: d['recovered'][NODE]['events'][7].update(key='other'))
        self.reject(lambda _, a: a['calls'][PYTHON]['events'][8].update(path='/receipt/v1/uploads/other/parts'))

    def test_lookup_selector_and_serialization(self):
        self.reject(lambda d, _: d['recovered'][NODE]['events'][6].update(query=''))
        self.reject(lambda _, a: a['calls'][PYTHON]['events'][7].update(query='q4t_replay_only=false'))
        self.reject(lambda _, a: a['calls'][PYTHON]['events'][2].update(media='text/plain'))
        self.reject(lambda _, a: a['calls'][PYTHON]['events'][8].update(media='application/json'))

    def test_refusals_do_not_retry_or_masquerade_as_missing(self):
        self.reject(lambda d, _: d['refused']['checks'][NODE]['events'][0].update(should_retry=None))
        self.reject(lambda d, _: d['refused']['checks'][NODE]['events'][2].update(path='/v1/uploads/other/parts'))
        self.reject(lambda _, a: a['calls'][PYTHON]['events'][-1].update(error=matrix.CONFLICT))
        self.reject(lambda _, a: a['calls'][PYTHON]['events'][-1].update(query=''))
        self.reject(lambda _, a: a['calls'][PYTHON]['events'].append(a['calls'][PYTHON]['events'][-1]))

    def test_published_state_and_ownership(self):
        self.reject(lambda _, a: a.update(receipts=13))
        self.reject(lambda _, a: a['ids'].append('file_'+'a'*32))
        self.reject(lambda _, a: a['listing']['data'].append(a['listing']['data'][0]))
        self.reject(lambda _, a: a['listing'].update(has_more=True))
        self.reject(lambda _, a: next(iter(a['sessions'].values())).update(parts=['part_wrong']))
        self.reject(lambda d, _: d['recovered'][NODE]['parts'].append('extra'))
        self.reject(lambda d, _: d['refused'].update(records=3))
