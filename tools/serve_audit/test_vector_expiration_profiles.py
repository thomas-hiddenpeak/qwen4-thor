import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools.serve_audit import vector_expiration_profiles as expiry
from tools.serve_service import package


class ExpirationHandoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = package.read(expiry.DIRECTORY/'profile-cpu-requests.json')

    def test_replay_real_native_process_handoff(self):
        saved = expiry.check(self.rows)
        self.assertEqual(saved['id'], self.rows[0]['response']['id'])
        self.assertEqual(saved['expires_at'], self.rows[1]['response']['expires_at'])

    def test_reject_wrong_request_or_owner(self):
        for index, field, value in [(5,'path',expiry.STORES), (4,'body',{}),
                                    (8,'client','alpha'), (9,'status',204)]:
            with self.subTest(index=index):
                rows = copy.deepcopy(self.rows)
                rows[index][field] = value
                with self.assertRaises(RuntimeError):
                    expiry.check(rows)

    def test_policy_omission_and_null_deadline(self):
        for index in (0, 4, 5):
            for field, value in [('expires_after', None), ('expires_at', 0)]:
                with self.subTest(index=index, field=field):
                    rows = copy.deepcopy(self.rows)
                    rows[index]['response'][field] = value
                    with self.assertRaises(RuntimeError):
                        expiry.check(rows)

    def test_active_deadline_and_original_identity(self):
        for index, field, val in [
            (1, 'created_at', 1), (1, 'expires_at', True),
            (2, 'id', 'vs_different'), (2, 'expires_after', dict(anchor='last_active_at', days=4)),
        ]:
            with self.subTest(index=index, field=field):
                rows = copy.deepcopy(self.rows)
                rows[index]['response'][field] = val
                with self.assertRaises(RuntimeError):
                    expiry.check(rows)
        rows = copy.deepcopy(self.rows)
        # A recalculated, internally consistent deadline can still lose the original TTL.
        rows[2]['response']['last_active_at'] += 5
        rows[2]['response']['expires_at'] += 5
        with self.assertRaises(RuntimeError):
            expiry.check(rows)

    def test_reject_list_only_projection_regression(self):
        for index in (3, 6):
            rows = copy.deepcopy(self.rows)
            rows[index]['response']['data'][0]['expires_after'] = None
            with self.assertRaises(RuntimeError):
                expiry.check(rows)

    def test_reject_wrong_error_or_delete_result(self):
        for index, field, value in [(7,'param','metadata'), (8,'code','invalid_request'),
                                    (10,'code','invalid_request')]:
            rows = copy.deepcopy(self.rows)
            rows[index]['response']['error'][field] = value
            with self.assertRaises(RuntimeError):
                expiry.check(rows)
        rows = copy.deepcopy(self.rows)
        rows[9]['response']['deleted'] = 1
        with self.assertRaises(RuntimeError):
            expiry.check(rows)

    def test_reject_missing_and_repeated_packets(self):
        for rows in (self.rows[:-1], self.rows + self.rows[-1:], self.rows[:1] + self.rows):
            with self.assertRaises(RuntimeError):
                expiry.check(rows)

    def test_capacity_entry_records_all_calls(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(expiry.time, 'sleep'):
            stage = Mock(out=Path(folder))
            stage.api.side_effect = [(row['status'],row['response']) for row in self.rows]
            expiry.business(stage)
            self.assertEqual(package.read(stage.out/expiry.RECEIPT), self.rows)
            self.assertEqual(stage.budget.call_count, expiry.CALLS)
            self.assertEqual(stage.same_model.call_count, 2)


if __name__ == '__main__':
    unittest.main()
