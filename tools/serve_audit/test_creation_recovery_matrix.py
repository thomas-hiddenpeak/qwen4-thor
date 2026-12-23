"""Offline tests of evidence binding, classification and negative coverage."""
from collections import Counter
from copy import deepcopy
import csv
import io
import json
import unittest

from tools.serve_audit import creation_recovery_matrix as matrix


class RecoveryMatrixTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = matrix.EVIDENCE
        cls.versions = matrix.sdk_index(root)
        cls.observations = {
            key: matrix.bound_record(root, stage, 'observation.json.gz')['after']['business']
            for key, stage in matrix.STAGES.items()
        }
        cls.replays = json.loads((root / matrix.DIRECTORY / 'replays.json').read_bytes())
        cls.results = matrix.bound_record(root, matrix.READERS, 'results.json')

    def test_matrix(self):
        table = matrix.build()
        self.assertEqual((matrix.EVIDENCE / matrix.DIRECTORY / 'matrix.csv').read_bytes(),
                         table.encode())
        rows = list(csv.DictReader(io.StringIO(table)))
        self.assertEqual(Counter(r['source'] for r in rows),
                         {'thor_tls': 6, 'offline_sdk': 80, 'offline_variant': 90})
        self.assertEqual(Counter(r['operation'] for r in rows),
                         {'automatic_retry': 36, 'lookup_sync': 56, 'lookup_async': 84})
        self.assertEqual(len({(r['path'], r['sdk'], r['operation'], r['format'], r['case'])
                              for r in rows}), 176)
        self.assertEqual({r['sdk'] for r in rows if r['source'] == 'thor_tls'},
                         {'python-3.55.1', 'node-7.47.0'})
        for sdk in self.versions:
            auto = [r for r in rows if r['sdk'] == sdk and r['operation'] == 'automatic_retry']
            self.assertEqual(Counter(r['outcome'] for r in auto),
                             {'200/completed': 2, '409/stored_chat_outcome_unknown': 2,
                              '409/response_creation_outcome_unknown': 2})
        for r in rows:
            auto = r['operation'] == 'automatic_retry'
            self.assertEqual((r['http_attempts'], r['retry_counts']),
                             ('2', '0 1') if auto else ('1', '0'))
        for sensitive in ('receipt-python', 'receipt-node', 'cancel_token', 'authorization'):
            self.assertNotIn(sensitive, table.lower())

    def test_replay_missing_or_also_live(self):
        for action in ('missing', 'duplicate'):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, 'duplicates'):
                replays = deepcopy(self.replays)
                rows = replays['keyed']['background']
                if action == 'duplicate':
                    rows['python-3.55.1'] = next(iter(rows.values()))
                else:
                    rows.popitem()
                list(matrix.automatic(self.versions, self.observations, replays))

    def test_replay_binding(self):
        for field in ('key', 'body', 'retry', 'target', 'reply', 'sdk_result'):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'Replay differs'):
                replays = deepcopy(self.replays)
                row = replays['keyed']['sse']['node-6.34.0']
                if field in row:
                    row[field] = 'wrong'
                else:
                    row['requests'][-1][field] = 'wrong'
                list(matrix.automatic(self.versions, self.observations, replays))

    def test_attempt_is_bound_to_original(self):
        for field in ('tenant', 'stored', 'retry', 'path', 'method', 'body'):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'request binding'):
                runs = deepcopy(self.observations)
                request = next(r for r in runs['keyed']['requests'] if r['name'] == 'sse-1')
                request[field] = 'changed'
                list(matrix.automatic(self.versions, runs, self.replays))

    def test_retry_must_not_generate(self):
        for key in matrix.STAGES:
            for field in ('prompt', 'generated'):
                with self.subTest(key=key, field=field), self.assertRaisesRegex(ValueError, 'token'):
                    runs = deepcopy(self.observations)
                    sample = next(r for r in runs[key]['observations'] if r['label'] == 'sse-1')
                    sample[field] += 1
                    list(matrix.automatic(self.versions, runs, self.replays))

    def test_unknown_requires_no_retry(self):
        for key in ('chat', 'response'):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'Unsafe retry'):
                runs = deepcopy(self.observations)
                row = next(r for r in runs[key]['requests'] if r['name'] == 'sse-1')
                row['headers']['x-should-retry'] = 'true'
                list(matrix.automatic(self.versions, runs, self.replays))

    def test_id_and_sse_must_match(self):
        for change in ('different-id', 'short-first', 'short-replay', 'short-chat'):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'stored|stream'):
                runs = deepcopy(self.observations)
                wire = runs['keyed']['wire']
                if change == 'different-id':
                    wire['background-1'] = json.dumps(dict(
                        json.loads(wire['background-1']), id=runs['keyed']['ids']['sse']))
                elif change == 'short-chat':
                    chat = runs['chat']['wire']
                    chat['sse-0'] = chat['sse-0'].split('data: [DONE]')[0]
                else:
                    name = 'sse-0' if change == 'short-first' else 'sse-1'
                    wire[name] = wire[name].split('event: response.completed')[0]
                list(matrix.automatic(self.versions, runs, self.replays))

    def test_explicit_requires_complete_single_attempt(self):
        for change in ('omitted', 'extra', 'selector', 'mode', 'retry', 'truncated', 'endpoint'):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'lookup'):
                records = deepcopy(self.results)
                rows = records['python-2.8.1']
                if change == 'omitted':
                    rows.pop()
                elif change == 'extra':
                    rows.append(rows[0])
                elif change == 'mode':
                    rows[0]['asynchronous'] = True
                elif change == 'retry':
                    rows[0]['requests'].append(['POST', '1', matrix.ROUTE])
                elif change == 'endpoint':
                    rows[0]['requests'][0][-1] = matrix.CHAT
                else:
                    row = next(r for r in rows if r['name'] == change)
                    row['outcome'] = 'completed' if change == 'truncated' else 'invalid'
                list(matrix.explicit(self.versions, records))


if __name__ == '__main__':
    unittest.main()
