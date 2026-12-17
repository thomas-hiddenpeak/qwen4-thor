"""Exercise the offline matrix, including wrong identities and duplicate attempts."""
from collections import Counter
from copy import deepcopy
import csv
import io
import json
import unittest

from tools.serve_audit import chat_receipt_matrix as matrix


class ChatReceipts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = matrix.base.EVIDENCE
        cls.data = matrix.inputs(cls.root)

    def reject(self, edit):
        versions, run, retry, lookups = deepcopy(self.data)
        edit(run, retry, lookups)
        with self.assertRaises(ValueError):
            list(matrix.rows(versions, run, retry, lookups))

    def test_published_coverage(self):
        table = matrix.build()
        self.assertEqual(table.encode(), (self.root / matrix.DIRECTORY / 'matrix.csv').read_bytes())
        self.assertTrue(table.startswith(matrix.base.build()))
        rows = list(csv.DictReader(io.StringIO(table)))
        self.assertEqual(len(rows), 258)
        self.assertEqual(len({(r['path'], r['sdk'], r['operation'], r['format'], r['case'])
                              for r in rows}), len(rows))
        self.assertEqual(Counter(r['source'] for r in rows),
                         {'thor_tls': 8, 'offline_sdk': 160, 'offline_variant': 90})
        self.assertEqual(Counter(r['operation'] for r in rows),
                         {'automatic_retry': 48, 'lookup_sync': 84, 'lookup_async': 126})
        lookups = [r for r in rows if r['path'] == matrix.CHAT and r['operation'].startswith('lookup_')]
        self.assertEqual(Counter(r['outcome'] for r in lookups),
                         {'200/completed': 30, '200/tool_calls': 10,
                          '409/stored_write_outcome_unknown': 30})
        self.assertTrue(all(r['http_attempts'] == '1' and r['retry_counts'] == '0' and
                            r['source'] == 'offline_sdk' for r in lookups))

    def test_changed_device_retry_or_token_count(self):
        self.reject(lambda run, *_: run['sdk']['sse'].update(attempts=['0']))
        self.reject(lambda run, *_: run['observations'][2].update(generated=4))
        self.reject(lambda run, *_: run['observations'].pop(2))
        self.reject(lambda run, *_: run['observations'][9].update(prompt=512))

    def test_reconstructed_stream_must_still_be_complete(self):
        raw = self.data[1]['wire']
        self.assertNotEqual(raw['sse-0'], raw['sse-1'])
        for key in ('sse-1', 'sse-explicit', 'tool-lookup'):
            with self.subTest(key=key):
                self.reject(lambda run, *_: run['wire'].update({key: raw[key].replace('[DONE]', '')}))
        self.reject(lambda run, *_: run['reads'][0].update(call_id='different'))
        self.reject(lambda run, *_: run['reads'].append(run['reads'][0]))

    def test_only_the_same_request_may_be_looked_up(self):
        def request(run, name):
            return next(r for r in run['requests'] if r['name'] == name)

        def omit_lookup(run, *_):
            item = request(run, 'json-explicit')
            body = json.loads(item['body'])
            del body['q4t_replay_only']
            item['body'] = json.dumps(body)

        self.reject(omit_lookup)
        self.reject(lambda run, *_: request(run, 'sse-1').update(stored='different'))
        self.reject(lambda run, *_: request(run, 'foreign-query').update(tenant='alpha'))
        self.reject(lambda run, *_: request(run, 'missing')['headers'].update({'x-should-retry': 'true'}))

    def test_one_attempt_and_original_wire(self):
        def first(lookups):
            return lookups['python-2.8.1']['lookup_sync']['answer-lookup']

        self.reject(lambda _, __, data: first(data)['calls'].append(first(data)['calls'][0]))
        self.reject(lambda _, __, data: first(data).update(wire='0' * 64))
        self.reject(lambda _, __, data: first(data)['result'].update(text='794'))
        for field in ('key', 'body', 'retry'):
            with self.subTest(field=field):
                self.reject(lambda _, __, data: first(data)['calls'][0].update({field: 'changed'}))

    def test_exact_sdk_set_and_modes(self):
        self.reject(lambda _, retry, __: retry.__setitem__(1, retry[0]))
        self.reject(lambda _, __, data: data.pop('node-7.47.0'))
        self.reject(lambda _, __, data: data['node-6.34.0'].update(lookup_sync={}))
        self.reject(lambda _, __, data: data['python-3.55.1'].pop('lookup_async'))
        self.reject(lambda _, __, data: data['python-3.42.1']['lookup_sync'].pop('deleted'))
