"""Historical Responses outcomes cannot migrate across IDs, transports or selectors."""
from collections import Counter
from copy import deepcopy
import unittest

from tools.serve_audit import recorded_terminal_rows as recorded


class RecordedTerminalRows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = recorded.load(recorded.EVIDENCE)

    def test_exact_read_and_diagnostics(self):
        rows = list(recorded.rows(recorded.EVIDENCE, self.data))
        self.assertEqual(len(rows), len(set(rows)))
        terminals = [r for r in rows if r[7] == 'recorded_thor_memory']
        self.assertEqual(Counter((r[1], r[10]) for r in terminals), {
            (p, '200/' + state): 30 for p in (recorded.TARGET, recorded.BETA)
            for state in ('failed', 'incomplete')})
        self.assertEqual(Counter(r[5] for r in rows), {'json': 50, 'sse': 80})
        self.assertTrue(all(r[0] == 'GET' and r[8:10] == (1, '0') for r in rows))
        denials = [r for r in rows if r[7] == 'recorded_thor_json']
        self.assertEqual(len(denials), 10)
        self.assertTrue(all(r[1] == recorded.BETA and r[10] == '404/object_not_found' for r in denials))

    def test_http_error_is_not_an_in_band_failure(self):
        bad = deepcopy(self.data)
        bad['node-7.47.0']['node']['beta/foreign'][0]['result']['status'] = 200
        with self.assertRaises(ValueError):
            list(recorded.rows(recorded.EVIDENCE, bad))

    def test_reject_changed_wire_attempt_and_identity(self):
        for field, change in [('query', [['stream', 'true']]), ('method', 'POST'), ('retry', '1'),
                              ('path', '/v1/responses/resp_other'), ('sha256', 'a'*64)]:
            bad = deepcopy(self.data)
            bad['python-2.8.1']['asynchronous']['beta/failed'][2]['call'][field] = change
            with self.subTest(field=field), self.assertRaises(ValueError):
                list(recorded.rows(recorded.EVIDENCE, bad))

    def test_reject_lost_diagnostics_and_output(self):
        for state, field, other in [('failed', 'error', None), ('failed', 'state', 'completed'),
                                    ('incomplete', 'limit', 'content_filter'),
                                    ('incomplete', 'tokens', [55, 2, 57])]:
            bad = deepcopy(self.data)
            bad['node-7.47.0']['node']['standard/'+state][1]['result'][field] = other
            with self.subTest(field=field), self.assertRaises(ValueError):
                list(recorded.rows(recorded.EVIDENCE, bad))

    def test_all_steps_are_required_on_each_surface(self):
        for field, other in [('access', 'resource_query'), ('cursor', [8, False]), ('step', 'resume')]:
            bad = deepcopy(self.data)
            bad['python-3.55.1']['sync']['beta/incomplete'][2][field] = other
            with self.subTest(field=field), self.assertRaises(ValueError):
                list(recorded.rows(recorded.EVIDENCE, bad))
        bad = deepcopy(self.data)
        bad['node-6.34.0']['node']['beta/failed'].pop()
        with self.assertRaises(ValueError):
            list(recorded.rows(recorded.EVIDENCE, bad))
        bad = deepcopy(self.data)
        del bad['node-7.47.0']
        with self.assertRaises(ValueError):
            list(recorded.rows(recorded.EVIDENCE, bad))
