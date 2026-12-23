"""Check pagination evidence against the original owned store and cursor."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from tools.serve_responses import environment_file_page_profiles as pages


class EnvironmentFilePageProfiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proof = json.loads((pages.DIRECTORY/'profile-cpu.json').read_bytes())
        cls.rows = cls.proof['rows']

    def test_native_store_reopened(self):
        self.assertEqual(len(set(self.proof['reader_pids'])), 2)
        self.assertEqual(self.proof['model_starts'], 0)
        saved = pages.check(self.rows)
        self.assertEqual(saved['session'], self.rows[-1]['response']['id'])
        self.assertEqual(saved['cursor'], self.rows[1]['response']['next'])

    def test_stage_accounts_for_all_seven_requests(self):
        with tempfile.TemporaryDirectory() as temp:
            stage = Mock()
            stage.out = Path(temp)
            stage.api.side_effect = [(r['status'], r['response']) for r in self.rows]
            pages.business(stage)
            self.assertEqual(json.loads((stage.out/pages.RECEIPT).read_bytes()), self.rows)
            self.assertEqual(stage.budget.call_count, pages.CALLS)
            for call in stage.budget.call_args_list:
                self.assertEqual(call.args, (pages.KEY,))
            for invocation, row in zip(stage.api.call_args_list, self.rows, strict=True):
                self.assertEqual(invocation.args, (row['method'], row['path']))
                self.assertEqual(invocation.kwargs, dict(client=row['client'], body=row['body'],
                                                         openai_beta='agents=v1'))
            self.assertEqual(stage.same_model.call_count, 2)

    def test_invalid_page_shapes(self):
        for index, field, value in [
            (1, 'object', 'list'), (1, 'next', ''), (1, 'next', True),
            (1, 'next', 'different-cursor'), (1, 'has_more', 1),
            (2, 'next', ''), (2, 'has_more', True), (3, 'data', None),
        ]:
            with self.subTest(index=index, field=field, value=value):
                rows = copy.deepcopy(self.rows)
                rows[index]['response'][field] = value
                with self.assertRaises(RuntimeError):
                    pages.check(rows)

    def test_missing_or_different_item(self):
        for field, value in [('size_bytes', True), ('path', 'a'), ('environment_id', 'b')]:
            with self.subTest(field=field):
                rows = copy.deepcopy(self.rows)
                rows[2]['response']['data'][0][field] = value
                with self.assertRaises(RuntimeError):
                    pages.check(rows)
        rows = copy.deepcopy(self.rows)
        del rows[2]['response']['next']
        with self.assertRaises(RuntimeError):
            pages.check(rows)

    def test_wrong_request_or_owner(self):
        changes = [(0, 'body', {}), (2, 'path', self.rows[1]['path']),
                   (4, 'path', self.rows[2]['path']), (5, 'client', 'alpha'),
                   (6, 'path', pages.SESSIONS+'/new'), (6, 'status', 204)]
        for index, field, value in changes:
            with self.subTest(index=index, field=field):
                rows = copy.deepcopy(self.rows)
                rows[index][field] = value
                with self.assertRaises(RuntimeError):
                    pages.check(rows)

    def test_wrong_failure_or_cleanup(self):
        for index, field, value in [(4, 'param', 'limit'), (5, 'code', 'invalid_request')]:
            with self.subTest(index=index):
                rows = copy.deepcopy(self.rows)
                rows[index]['response']['error'][field] = value
                with self.assertRaises(RuntimeError):
                    pages.check(rows)
        rows = copy.deepcopy(self.rows)
        rows[6]['response']['deleted'] = 1
        with self.assertRaises(RuntimeError):
            pages.check(rows)

    def test_gaps_and_duplicate_rows(self):
        for rows in [self.rows[:-1], self.rows+[self.rows[-1]], self.rows[:2]+self.rows[1:2]+self.rows[3:]]:
            with self.assertRaises(RuntimeError):
                pages.check(rows)


if __name__ == '__main__':
    unittest.main()
