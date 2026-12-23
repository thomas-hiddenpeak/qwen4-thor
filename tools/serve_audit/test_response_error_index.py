"""Negative controls for the per-operation Responses error ledger."""
from collections import Counter
import csv
import io
import unittest

from tools.serve_audit import response_error_index as index


class ErrorIndex(unittest.TestCase):
    def test_retained_error_view_includes_beta_deletion_and_separate_terminal_counts(self):
        table = index.sdk_matrix.recovery.recorded.TABLE
        text = index.current(table=table)
        self.assertEqual(text.encode(), (index.EVIDENCE/table/'errors.csv').read_bytes())
        rows = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(rows), 84)
        self.assertEqual(sum(int(r['recovery_observations']) for r in rows), 3850)
        terminal = [r for r in rows if r['recorded_terminal_reads']]
        self.assertEqual(len(terminal), 12)
        for row in terminal:
            self.assertEqual(row['method'], 'GET')
            self.assertIn(row['target'], ('/v1/responses/{response_id}', '/v1/responses/{response_id}?beta=true'))
            count = 2 if row['sdk'].startswith('python-') else 1
            if row['target'].endswith('?beta=true'):
                self.assertIn(f'recorded_thor_json/404/object_not_found={count}', row['recovery_errors'])
                self.assertFalse(row['recorded_body_404'])
            self.assertEqual(set(row['recorded_terminal_reads'].split()), {
                f'terminal_{step}/200/{state}={count}' for state in ('failed', 'incomplete')
                for step in ('lookup', 'resume', 'replay')})
        marked = [r for r in rows if r['method'] == 'DELETE' and r['target'].endswith('?beta=true')]
        self.assertEqual(len(marked), 6)
        self.assertEqual(sum(int(r['recovery_errors'].split('thor_tls/409/stored_write_outcome_unknown=')[1])
                             for r in marked), 12)

    def setUp(self):
        self.inputs = index.sources()
        self.sdk, self.history, self.before, self.after, self.denial = self.inputs

    def reject(self):
        with self.assertRaises(ValueError):
            index.build(*self.inputs)

    def test_positions_and_evidence_do_not_collapse(self):
        text = index.build(*self.inputs)
        self.assertEqual(text.encode(), (index.RUN / 'errors.csv').read_bytes())
        rows = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(rows), 84)
        self.assertEqual(sum(r['target'].endswith('?beta=true') for r in rows), 42)
        self.assertEqual(sum(int(r['recovery_observations']) for r in rows), 1328)
        self.assertEqual(Counter(r['target'] for r in rows if r['recorded_body_404']),
                         {'/v1/responses/{response_id}': 6})
        for column, expected in [('invalid_id_guard', 24), ('historical_errors', 36),
                                 ('native_cpu_400', 84), ('offline_503', 84), ('recovery_errors', 66)]:
            self.assertEqual(sum(bool(r[column]) for r in rows), expected)

    def test_repeated_selector(self):
        target = next(r for r in self.sdk if r['path'] == '/responses/compact?beta=true')
        target['path'] = '/responses/compact'
        target['target'] = '/v1' + target['path']
        self.reject()

    def test_lost_history(self):
        self.history.remove(next(r for r in self.history if r['path'] == '/v1/responses?beta=true'))
        self.reject()

    def test_error_origin(self):
        entry = next(r for r in self.history if r['path'] == '/v1/responses?beta=true')
        entry['source'] = 'device'
        self.reject()

    def test_lost_async_mode(self):
        del self.after['python-2.8.1']['asynchronous']
        self.reject()

    def test_sdk_version(self):
        self.before['python-other'] = self.before.pop('python-3.42.1')
        self.reject()

    def test_changed_route_in_both_versions(self):
        for receipt in (self.before, self.after):
            receipt['node-7.47.0']['node']['count/beta/invalid']['attempts'][0][1] = '/v1/responses/input_tokens'
        self.reject()

    def test_retry_even_if_error_unchanged(self):
        for receipt in (self.before, self.after):
            sent = receipt['python-3.55.1']['sync']['delete/beta/capacity']['attempts']
            sent.append(sent[0])
        self.reject()

    def test_changed_code(self):
        for receipt in (self.before, self.after):
            receipt['python-3.42.1']['asynchronous']['get/ordinary/denial']['code'] = 'other'
        self.reject()

    def test_local_rejection_cannot_be_network_failure(self):
        key = 'cancel/ordinary/guard'
        self.after['node-6.34.0']['node'][key] = self.before['node-6.34.0']['node'][key]
        self.reject()
