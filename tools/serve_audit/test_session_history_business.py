"""Reject altered history even when the captured SDK projection is recomputed."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from .agent_registry_business import projection
from .sdk_business_evidence import Catalog
from .session_history_business import CHILD, ITEMS, ROOT_TURN, TRACES, TURN_ITEMS, verify_actor


class SessionHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        evidence = Path(__file__).resolve().parents[2] / 'docs/evidence'
        cls.witness = json.loads((evidence / 'serve-agent-turn-cache-20261127/sdk-business.json'
                                  ).read_bytes())['observations']
        cls.actor = json.loads((evidence / 'serve-session-history-sdk-20261130/cpu-node.json').read_bytes())
        cls.catalog = Catalog.published()

    def verify(self, actor):
        return verify_actor(actor, 'node-7.47.0', self.witness, self.catalog)

    def test_real_history(self):
        rows = self.verify(self.actor)
        self.assertEqual(len(rows), 24)
        self.assertEqual(len({r['schema'] for r in rows if r['status'] == 200}), 8)
        self.assertEqual(len({r['schema'] for r in rows if r['role'] == 'peer'}), 8)

    def test_reject_changed_evidence(self):
        for change in ('foreign_id', 'foreign_success', 'turn_identity', 'cross_parent_span',
                       'span_end', 'stale_answer', 'wrong_order', 'wrong_cursor', 'sdk_projection',
                       'missing_read', 'extra_read', 'reused_trace'):
            with self.subTest(change=change), self.assertRaises((ValueError, StopIteration)):
                actor = deepcopy(self.actor)
                rows = actor['requests']

                def select(route, role='owner'):
                    return next(r for r in rows if r['schema'] == route and r['role'] == role)

                if change in ('foreign_id', 'foreign_success'):
                    r = select(CHILD, 'peer')
                    if change == 'foreign_id':
                        r['reply']['error']['message'] += ' ' + self.witness['child']
                    else:
                        r['status'], r['reply'] = 200, select(CHILD)['reply']
                elif change == 'turn_identity':
                    r = select(ROOT_TURN)
                    r['reply']['subagent_id'] = self.witness['child']
                elif change in ('cross_parent_span', 'span_end'):
                    r = select(TRACES)
                    spans = r['reply']['data'][0]['otlp']['resourceSpans'][0]['scopeSpans'][0]['spans']
                    step = next(s for s in spans if s['name'] == 'q4t.agent.step')
                    if change == 'cross_parent_span':
                        step['parentSpanId'] = step['spanId']
                    else:
                        step['endTimeUnixNano'] = '0'
                elif change == 'stale_answer':
                    r = select(TURN_ITEMS)
                    r['reply']['data'][-1]['content'][0]['text'] = self.witness['followup_answer']
                elif change == 'wrong_order':
                    r = select(ITEMS)
                    r['reply']['data'].reverse()
                    r['reply']['first_id'] = r['reply']['data'][0]['id']
                    r['reply']['last_id'] = r['reply']['data'][-1]['id']
                elif change == 'wrong_cursor':
                    r = next(r for r in rows if r['schema'] == TRACES and 'after=' in r['query'])
                    r['query'] = r['query'].replace(self.witness['turns'][0]['root'], self.witness['child'])
                elif change == 'sdk_projection':
                    r = select(CHILD)
                    r['sdk_projection'] = projection({})
                elif change == 'missing_read':
                    r = rows.pop()
                elif change == 'extra_read':
                    r = rows[-1]
                    rows.append(deepcopy(r))
                else:
                    r = rows[1]
                    r['trace'] = rows[0]['trace']
                if change != 'sdk_projection':
                    r['sdk_projection'] = projection(None if r['status'] == 404 else r['reply'])
                self.verify(actor)
