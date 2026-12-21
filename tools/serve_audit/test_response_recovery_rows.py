"""Check the SDK/Responses joins against both frozen tables and negative controls."""
from collections import Counter
from copy import deepcopy
import csv
import io
import unittest

from tools.serve_audit import response_error_index as errors
from tools.serve_audit import response_recovery_rows as streams
from tools.serve_audit import sdk_recovery_matrix as sdk
from tools.serve_audit import stored_write_matrix as recovery

ROOT = sdk.EVIDENCE / streams.TABLE


def read(text):
    return list(csv.DictReader(io.StringIO(text)))


class RecoveryRows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = streams.inputs(sdk.EVIDENCE)
        cls.matrix = recovery.with_response_streams()
        cls.catalogue = sdk.build(table=recovery.CURRENT_TABLE)
        cls.errors = errors.current()

    def test_previous_verifier_and_latest_cli_have_distinct_snapshots(self):
        previous = sdk.build()
        self.assertEqual(previous.encode(), (sdk.EVIDENCE / recovery.TOOL_REPLAY / 'sdk.csv').read_bytes())
        self.assertEqual(previous, sdk.build(table=recovery.TOOL_REPLAY))
        self.assertNotEqual(previous, self.catalogue)
        with self.assertRaises(ValueError):
            sdk.build(table='unregistered')

    def test_only_accepted_recovery_requests_are_appended(self):
        older = (sdk.EVIDENCE / recovery.TOOL_REPLAY / 'matrix.csv').read_bytes()
        self.assertTrue(self.matrix.encode().startswith(older))
        self.assertEqual((ROOT / 'matrix.csv').read_bytes(), self.matrix.encode())
        rows = read(self.matrix)[4884:]
        self.assertEqual(len(rows), 2380)
        self.assertEqual(len({tuple(r.values()) for r in rows}), len(rows))
        self.assertTrue(all((r['http_attempts'], r['retry_counts'], r['source']) ==
                            ('1', '0', 'offline_variant') for r in rows))
        self.assertEqual(Counter((r['evidence'], r['method']) for r in rows), {
            (streams.STREAM, 'GET'): 960, (streams.STREAM, 'POST'): 940,
            (streams.PROJECT, 'GET'): 300, (streams.PROJECT, 'POST'): 180})
        self.assertEqual(Counter(r['outcome'] for r in rows), {
            '200/stream_protocol': 1220, '200/stream_error': 480, '200/disconnected': 60,
            '200/completed': 60, '200/failed': 60, '200/incomplete': 20, '200/verified': 480})

    def test_only_two_methods_on_each_selector_change(self):
        self.assertEqual((ROOT / 'sdk.csv').read_bytes(), self.catalogue.encode())
        report = sdk.summary(self.catalogue)
        self.assertEqual([report[k] for k in ('observations', 'with_observations', 'beta_observations',
                                              'single_attempt_only')], [7264, 846, 1882, 120])
        older = read((sdk.EVIDENCE / recovery.TOOL_REPLAY / 'sdk.csv').read_text())
        changed = set()
        for first, new in zip(older, read(self.catalogue), strict=True):
            if first == new:
                continue
            key = (new['method'], new['target'], new['sdk'])
            changed.add(key)
            for column in set(first) - {'observations', 'observed_access', 'operations', 'sources',
                                        'outcomes', 'evidence'}:
                self.assertEqual(first[column], new[column])
            added = 63 if new['method'] == 'GET' else 56
            self.assertEqual(int(new['observations']) - int(first['observations']),
                             added * (1 if new['sdk'].startswith('node') else 2))
        self.assertEqual(changed, {(method, path + s, tag)
                         for method, path in [('POST', streams.ROUTE), ('GET', streams.DETAIL)]
                         for tag in errors.SDK for s in streams.SELECTORS.values()})

    def test_error_columns_preserve_http_and_first_decision(self):
        self.assertEqual((ROOT / 'errors.csv').read_bytes(), self.errors.encode())
        original = read((errors.RUN / 'errors.csv').read_text())
        current = read(self.errors)
        self.assertEqual(len(current), 84)
        self.assertEqual(sum(int(r['recovery_observations']) for r in current), 3708)
        for old, row in zip(original, current, strict=True):
            self.assertEqual({k: row[k] for k in old if k != 'recovery_observations'},
                             {k: old[k] for k in old if k != 'recovery_observations'})
            delta = int(row['recovery_observations']) - int(old['recovery_observations'])
            counts = (row['stream_results'] + ' ' + row['verified_reopen_after']).split()
            self.assertEqual(sum(int(c.split('=')[1]) for c in counts), delta)
        view = sdk.select(self.errors, sdk='node-6.34.0', method='POST', path='/responses?beta=true')
        row, = read(view)
        self.assertEqual(row['verified_reopen_after'],
                         'APIConnectionError=1 ConflictError=1 lookup_invalid=3 lookup_remote=4')
        self.assertIn('200/failed=1', row['stream_results'])
        self.assertIn('200/stream_error=12', row['stream_results'])

    def test_filter_keeps_selector_and_version(self):
        target = streams.DETAIL + '?beta=true'
        matches = read(recovery.select(self.matrix, sdk='python-2.8.1', path=target,
                                       operation='stream_suffix_sync', error_code='stream_error'))
        self.assertEqual(len(matches), 2)
        self.assertTrue(all(r['sdk_access'] == 'resource_query' and r['path'] == target for r in matches))
        self.assertEqual(read(sdk.select(self.errors, path=target + '&beta=true')), [])

    def test_reject_wrong_route_mode_cursor_tool_result_or_provenance(self):
        for fault in ('tag', 'omission', 'mode', 'label', 'id', 'suffix', 'query', 'close', 'calls',
                      'terminal', 'type', 'outcome', 'post', 'review', 'source'):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                data = deepcopy(self.data)
                sdk_tag = 'python-3.55.1'
                group = data['after'][sdk_tag]
                rows = group['asynchronous']
                record = rows['resume_complete/beta']
                if fault == 'tag':
                    data['after']['node-others'] = data['after'].pop('node-7.47.0')
                elif fault == 'omission':
                    del data['late-after']
                elif fault == 'mode':
                    del group['sync']
                elif fault == 'label':
                    del rows['complete/ordinary']
                elif fault == 'id':
                    record[0] = record[0].replace(streams.TOOL, streams.FAULT)
                elif fault == 'suffix':
                    record[0] = record[0].replace('starting_after=1', 'starting_after=2')
                elif fault == 'query':
                    record[0] += '&beta=true'
                elif fault == 'close':
                    record[4] = 2
                elif fault == 'calls':
                    rows['failed/beta'][1][1].append('call_unknown')
                elif fault == 'terminal':
                    rows['drop/beta'][3] = True
                elif fault == 'type':
                    rows['drop/beta'][2] = True
                elif fault == 'outcome':
                    rows['ordinary_error/beta'][1][0] = 'APIError'
                elif fault == 'post':
                    data['late-after'][sdk_tag]['sync']['after_progress/ordinary'][0] += '?beta=true'
                elif fault == 'review':
                    data['review-after'][sdk_tag]['sync']['wrong_metadata/by_id/beta'][2] = 1
                else:
                    data['after'] = data['review-after']
                list(streams.rows(sdk.EVIDENCE, data))

    def test_no_repeat_creation_or_premature_confirmation(self):
        for field, wrong in [('first', 'lookup_refused'), ('known', False), ('final', True),
                             ('revision', 793), ('reads', 2), ('methods', ['call', 'answer', 'answer']),
                             ('methods', ['call', 'answer', 'get', 'get'])]:
            with self.subTest(field=field, wrong=wrong), self.assertRaises(ValueError):
                data = deepcopy(self.data)
                data['project']['python-2.8.1']['async/beta']['5/message'][field] = wrong
                list(streams.rows(sdk.EVIDENCE, data))
