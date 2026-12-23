"""Replay both official SDK generations and check the pre-restart identity binding."""
import copy
import unittest

from tools.serve_responses import environment_file_page_profiles as pages
from tools.serve_responses import environment_page_recovery as recovery
from tools.serve_service import package


class WorkspaceRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = package.read(pages.DIRECTORY/'recovery-cpu.json')['cases']
        cls.first = cls.cases['same-sdk']['prepare']
        cls.second = cls.cases['same-sdk']['restore']
        cls.before = recovery.check(cls.first, 'prepare', sdk='3.55.1')

    def restore(self, obj):
        return recovery.check(obj, 'restore', sdk='3.55.1', previous=self.before)

    def test_same_and_different_client_versions(self):
        for name, case in self.cases.items():
            with self.subTest(case=name):
                self.assertEqual(len(set(case['readers'])), 2)
                self.assertEqual(case['first_exit'], -9)
                initial = recovery.check(case['prepare'], 'prepare', sdk=case['prepare']['sdk'])
                final = recovery.check(case['restore'], 'restore', sdk='3.55.1', previous=initial)
                self.assertEqual(initial['saved'], final['saved'])
                self.assertTrue(set(initial['traces']).isdisjoint(final['traces']))

    def test_preserves_opaque_cursor_and_owner(self):
        for field in ('cursor', 'environment', 'session'):
            with self.subTest(field=field):
                bad = copy.deepcopy(self.second)
                bad['saved'][field] = self.cases['different-sdk']['prepare']['saved'][field]
                with self.assertRaises(RuntimeError):
                    self.restore(bad)
        bad = copy.deepcopy(self.second)
        bad['rows'][3]['client'] = 'alpha'
        with self.assertRaisesRegex(RuntimeError, 'owner'):
            self.restore(bad)

    def test_rejects_extra_query_even_when_values_match(self):
        bad = copy.deepcopy(self.second)
        bad['rows'][0]['path'] += '&limit=1'
        with self.assertRaisesRegex(RuntimeError, 'route'):
            self.restore(bad)

    def test_cross_workspace_cursor_rejected(self):
        bad = copy.deepcopy(self.second)
        bad['rows'][0]['path'] = self.cases['different-sdk']['restore']['rows'][0]['path']
        with self.assertRaisesRegex(RuntimeError, 'route'):
            self.restore(bad)

    def test_replayed_trace_or_incomplete_reply_rejected(self):
        for trace in (None, self.before['traces'][0], self.second['rows'][0]['trace']):
            bad = copy.deepcopy(self.second)
            bad['rows'][1]['trace'] = trace
            with self.assertRaisesRegex(RuntimeError, 'trace'):
                self.restore(bad)
        bad = copy.deepcopy(self.second)
        del bad['rows'][0]['response']['next']
        with self.assertRaisesRegex(RuntimeError, 'page'):
            self.restore(bad)

    def test_wrong_sdk_or_phase(self):
        with self.assertRaisesRegex(RuntimeError, 'phase or SDK'):
            recovery.check(self.first, 'prepare', sdk='3.42.1')
        with self.assertRaisesRegex(RuntimeError, 'phase or SDK'):
            recovery.check(self.second, 'restore', sdk='3.55.1')


if __name__ == '__main__':
    unittest.main()
