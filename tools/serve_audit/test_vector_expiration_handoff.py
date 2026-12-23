import copy
import unittest

from tools.serve_audit import vector_expiration_handoff as handoff
from tools.serve_audit import vector_expiration_profiles as profiles
from tools.serve_service import package


class VectorStoreRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wire = package.read(profiles.DIRECTORY/'handoff-cpu-requests.json')
        cls.before = handoff.check(cls.wire['prepare'], 'prepare')

    def check_restore(self, response):
        return handoff.check(response, 'restore', self.before)

    def test_original_stores_and_absolute_deadline(self):
        after = self.check_restore(self.wire['restore'])
        self.assertEqual(after['saved'], self.before['saved'])
        self.assertEqual(len(set(after['traces'] + self.before['traces'])), 18)

    def test_valid_policy_with_changed_deadline(self):
        observed = copy.deepcopy(self.wire['restore'])
        item = observed['rows'][1]['response']
        item['expires_at'] += 1
        item['last_active_at'] += 1
        with self.assertRaisesRegex(RuntimeError, 'original deadline'):
            self.check_restore(observed)

    def test_nullable_policy_on_list(self):
        observed = copy.deepcopy(self.wire['restore'])
        second = next(x for x in observed['rows'][4]['response']['data'] if x['id'] == observed['ids'][1])
        second['expires_after'] = None
        with self.assertRaises(RuntimeError):
            self.check_restore(observed)

    def test_owner_route_and_cleanup(self):
        for i, key, value in [(8, 'owner', 'alpha'), (9, 'path', '/v1/vector_stores/vs_missing'),
                              (13, 'body', {}), (14, 'query', [])]:
            with self.subTest(i=i):
                observed = copy.deepcopy(self.wire['restore'])
                observed['rows'][i][key] = value
                with self.assertRaises(RuntimeError):
                    self.check_restore(observed)
        observed = copy.deepcopy(self.wire['restore'])
        observed['rows'][9]['response']['deleted'] = 1
        with self.assertRaises(RuntimeError):
            self.check_restore(observed)

    def test_reused_trace_and_missing_request(self):
        observed = copy.deepcopy(self.wire['restore'])
        observed['rows'][0]['trace'] = self.before['traces'][0]
        with self.assertRaises(RuntimeError):
            self.check_restore(observed)
        with self.assertRaises(RuntimeError):
            self.check_restore(dict(observed, rows=observed['rows'][:-1]))


if __name__ == '__main__':
    unittest.main()
