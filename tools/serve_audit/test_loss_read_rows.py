"""The SDK read ledger counts sent GETs, independent of the earlier write."""
from collections import Counter
from copy import deepcopy
import csv
import io
import unittest

from tools.serve_audit import loss_read_rows as lost
from tools.serve_audit import response_error_index as errors
from tools.serve_audit import sdk_recovery_matrix as sdk
from tools.serve_audit import stored_write_matrix as matrix

NODE = 'node-6.34.0'
PYTHON = 'python-3.55.1'


def parse(text):
    return list(csv.DictReader(io.StringIO(text)))


class ReadAfterLoss(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data, cls.plans = lost.load(matrix.EVIDENCE)

    def test_one_read_per_pair_and_no_writes_or_paging(self):
        rows = list(lost.rows(matrix.EVIDENCE, self.data, self.plans))
        self.assertEqual(len(rows), 1420)
        self.assertEqual(len(set(rows)), len(rows))
        self.assertEqual({(r[0], *r[7:10], r[11]) for r in rows}, {('GET', 'offline_variant', 1, '0', lost.TABLE)})
        self.assertEqual(Counter(r[4].rsplit('_', 1)[0] for r in rows), {
            'cancel_status': 860, 'delete_visibility': 150, 'search_activity': 410})
        self.assertEqual(Counter(r[3] for r in rows), {'sdk_get': 1270, 'resource_query': 75, 'resource': 75})
        self.assertEqual(Counter(r[10].split('/')[-1] for r in rows), {
            'cancelled': 60, 'other_terminal': 70, 'pending': 40, 'visible': 20, 'queued': 10,
            'in_progress': 10, 'activity': 90, 'reject': 740, 'unknown': 320, 'disconnect': 60})

    def test_missing_case_version_or_surface(self):
        for change in (lambda d: d.pop(NODE), lambda d: d[PYTHON].pop('sync'),
                       lambda d: d[NODE].update(version='7.47.0'),
                       lambda d: d[NODE]['async_'].pop('vector/original')):
            data = deepcopy(self.data)
            change(data[lost.CANCEL])
            with self.assertRaises(ValueError):
                list(lost.rows(matrix.EVIDENCE, data, self.plans))

    def test_pair_must_include_the_exact_write_then_one_read(self):
        for stage, name in [(lost.CANCEL, 'evals/original'), (lost.CANCEL, 'thread/original'),
                            (lost.CANCEL, 'vector/original'), (lost.OTHER, 'delete/multi'),
                            (lost.OTHER, 'vector/original')]:
            case = self.plans[stage][name]
            sent, result = self.data[stage][NODE]['async_'][name]
            for invalid in (sent[:1], sent[1:], sent[::-1], sent + sent[1:], sent[:1] + sent):
                with self.assertRaises(ValueError):
                    lost.check_pair(stage, name, case, [invalid, result])
            for step in (0, 1):
                for column, value in enumerate(('PATCH', '/other', '1', 'other', 'key', {'query': 'new'})):
                    if column < len(sent[step]):
                        invalid = deepcopy(sent)
                        invalid[step][column] = value
                        with self.assertRaises(ValueError):
                            lost.check_pair(stage, name, case, [invalid, result])

    def test_invalid_beta_and_mislabelled_group(self):
        name = 'delete/original'
        case = self.plans[lost.OTHER][name]
        record = deepcopy(self.data[lost.OTHER][NODE]['async_'][name])
        for request in record[0]:
            request[1] = request[1].split('?')[0]
        with self.assertRaisesRegex(ValueError, 'template'):
            lost.check_pair(lost.OTHER, name, dict(case, write=case['write'].split('?')[0]), record)
        with self.assertRaisesRegex(ValueError, 'template'):
            lost.check_pair(lost.CANCEL, 'thread/original', self.plans[lost.CANCEL]['evals/original'],
                            self.data[lost.CANCEL][NODE]['async_']['evals/original'])

    def test_mismatched_resource_or_lost_get_cannot_confirm_a_result(self):
        name = 'batch/original'
        case = self.plans[lost.CANCEL][name]
        sent, result = self.data[lost.CANCEL][NODE]['async_'][name]
        other = dict(result, id='wrong_job')
        with self.assertRaisesRegex(ValueError, 'resource'):
            lost.check_pair(lost.CANCEL, name, dict(case, result=other), [sent, other])
        with self.assertRaisesRegex(ValueError, 'Lost GET'):
            lost.check_pair(lost.CANCEL, name, dict(case, fault='lost'), [sent, result])

    def test_write_ledger_cannot_be_recounted_or_dropped(self):
        ledger = (matrix.EVIDENCE/lost.CANCEL/'checks.csv').read_text().splitlines(keepends=True)
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            lost.check_totals(ledger + ledger[1:2], lost.CANCEL, Counter())
        with self.assertRaisesRegex(ValueError, 'count'):
            lost.check_totals(ledger, lost.CANCEL, Counter())


class ReadPublication(unittest.TestCase):
    def test_historical_rows_and_write_advice_survive(self):
        self.assertEqual(matrix.CURRENT_TABLE, lost.TABLE)
        previous = matrix.EVIDENCE/matrix.recorded.TABLE
        details, index = sdk.snapshot(table=lost.TABLE)
        self.assertTrue(details.encode().startswith((previous/'matrix.csv').read_bytes()))
        self.assertEqual(index.encode(), (matrix.EVIDENCE/lost.TABLE/'sdk.csv').read_bytes())
        summary = sdk.summary(index)
        self.assertEqual([summary[k] for k in ('observations', 'with_observations', 'beta_observations',
                                               'single_attempt_only')], [9150, 882, 2114, 114])
        changed = [(a, b) for a, b in zip(parse((previous/'sdk.csv').read_text()), parse(index), strict=True)
                   if a != b]
        self.assertEqual(len(changed), 36)
        for old, new in changed:
            self.assertEqual(new['method'], 'GET')
            self.assertIn(new['target'], lost.ROUTES.values())
            self.assertEqual(old['historical_http_status_counts'], new['historical_http_status_counts'])
            self.assertEqual(old['recorded_terminal_replay'], new['recorded_terminal_replay'])

    def test_only_beta_get_gains_error_observations(self):
        text = errors.current(table=lost.TABLE)
        self.assertEqual(text.encode(), (matrix.EVIDENCE/lost.TABLE/'errors.csv').read_bytes())
        previous = parse((matrix.EVIDENCE/matrix.recorded.TABLE/'errors.csv').read_text())
        changes = [(a, b) for a, b in zip(previous, parse(text), strict=True) if a != b]
        self.assertEqual(len(changes), 6)
        for old, new in changes:
            modes = 2 if new['sdk'].startswith('python-') else 1
            self.assertEqual((new['method'], new['target']), ('GET', matrix.recorded.BETA))
            self.assertEqual(int(new['recovery_observations']) - int(old['recovery_observations']), 15 * modes)
            self.assertEqual(old['recorded_terminal_reads'], new['recorded_terminal_reads'])
            self.assertFalse(new['recorded_body_404'])
            for status in (401, 404, 429, 503):
                self.assertIn(f'offline_variant/{status}/unknown={modes}', new['recovery_errors'].split())
