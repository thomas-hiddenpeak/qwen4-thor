"""Prevent version, resource ownership, cursor or grade drift in the Evals evidence."""
import copy
import json
import unittest

from .eval_sdk_receipt import verify_actor
from .render_sdk_matrix import sha
from .sdk_business_evidence import CLIENTS, EVIDENCE, Catalog


class EvalReceiptsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = EVIDENCE / 'serve-evals-20261125'
        cls.proof = json.loads((directory / 'six-sdk-cpu.json').read_bytes())
        wire = directory / 'six-sdk-cpu-wire.json'
        assert sha(wire) == cls.proof['wire_sha256']
        cls.actors = json.loads(wire.read_bytes())
        cls.catalog = Catalog.published()
        cls.counts = json.loads((EVIDENCE.parent.parent / cls.proof['scope']).read_bytes())['counts']

    def verify(self, sdk, actor):
        return verify_actor(actor, sdk, self.catalog, self.counts)

    def test_six_stock_clients_and_both_cancel_routes(self):
        self.assertEqual(set(self.actors), set(CLIENTS))
        traces = set()
        for client, actor in self.actors.items():
            rows = self.verify(client, actor)
            self.assertEqual(len(rows), self.proof['sdk_requests'][client])
            self.assertEqual(sum(r['status'] == 404 for r in rows), 4)
            for row in rows:
                self.assertNotIn(row['trace'], traces)
                traces.add(row['trace'])
        self.assertEqual(len(traces), self.proof['schema']['requests'])
        self.assertEqual(self.proof['model_starts'], 0)

    def test_alias_is_bound_to_the_actual_client(self):
        old, new = self.actors['node-6.34.0'], self.actors['node-7.47.0']
        for client, other in [('node-6.34.0', new), ('node-7.47.0', old)]:
            with self.assertRaises(ValueError):
                self.verify(client, dict(other, sdk=client))

    def test_broken_pagination_owner_and_score_are_detected(self):
        client = 'python-3.55.1'
        for field in ('cursor', 'owner', 'score', 'trace', 'wrong_run', 'trailing'):
            actor = copy.deepcopy(self.actors[client])
            rows = actor['requests']
            if field == 'cursor':
                row = next(r for r in rows if 'after=' in r['query'])
                row['query'] = 'limit=1&after=outputitem_other'
            elif field == 'owner':
                next(r for r in rows if r['status'] == 404)['tenant'] = 'owner'
            elif field == 'score':
                row = next(r for r in rows if 'after=' in r['query'])
                row['reply']['data'][0]['results'][0]['score'] = 1
            elif field == 'trace':
                rows[2]['trace'] = rows[0]['trace']
            elif field == 'wrong_run':
                next(r for r in rows if 'after=' in r['query'])['path'] = '/v1/evals/other/runs/other/output_items'
            else:
                rows.append(copy.deepcopy(rows[-1]))
            with self.subTest(field=field), self.assertRaises((ValueError, AssertionError)):
                self.verify(client, actor)
