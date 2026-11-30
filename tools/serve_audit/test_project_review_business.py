"""Exercise attribution, tenant isolation and scoring with the retained real project exchanges."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from .agent_registry_business import projection
from .project_review_business import (ALERT, CASE, DECISIONS, MODERATIONS, RESPONSE,
                                      original_records, sdk_projection, verify_actor)
from .project_review_evidence import project_review_campaign
from .sdk_business_evidence import CLIENTS, Catalog


class ProjectReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = Path(__file__).resolve().parents[2] / 'docs/evidence'
        cls.directory = base / 'serve-project-review-sdk-20261130'
        def load(file):
            return json.loads(file.read_bytes())
        cls.records = original_records(load(base / 'serve-project-safety-20261125/records.json'),
                                       load(cls.directory / 'producer-wire.json'))
        cls.release = load(base / 'serve-hosted-skill-archives-20261130/delivery.json')['publication']
        cls.actors = load(cls.directory / 'issued-six-sdk-wire.json')
        cls.catalog = Catalog.published()

    def test_real_attribution(self):
        name, packets, counts, source = project_review_campaign(self.directory, CLIENTS, self.catalog)
        self.assertEqual(name, 'project-review')
        self.assertEqual(len(packets), source['requests'])
        self.assertEqual(counts, {'200': 31, '400': 18, '404': 24})
        self.assertEqual(len({row['trace'] for _, row in packets}), 73)

    def test_reject_changed_receipts(self):
        sdk = 'node-6.34.0'
        for change in ('alert_request', 'case_notice', 'source_text', 'peer_record',
                       'decision_version', 'question_options', 'missing_tokens', 'moderation_score',
                       'wrong_source', 'projection', 'accessor', 'trace', 'missing_request', 'extra_request'):
            with self.subTest(change=change), self.assertRaises((ValueError, StopIteration)):
                actor = deepcopy(self.actors[sdk])
                rows = actor['requests']
                def select(schema, status=200):
                    return next(r for r in rows if r['schema'] == schema and r['status'] == status)
                if change == 'alert_request':
                    r = select(ALERT)
                    r['reply']['request_id'] = r['trace']
                elif change == 'case_notice':
                    r = select(CASE)
                    r['reply']['notice']['type'] = 'deactivation'
                elif change == 'source_text':
                    r = select(RESPONSE)
                    r['reply']['output'][-1]['content'][0]['text'] = '0'
                elif change == 'peer_record':
                    r = select(ALERT, 404)
                    r['reply']['error']['message'] = self.records[ALERT]['reason']
                elif change == 'decision_version':
                    r = select(DECISIONS)
                    r['reply']['answers'][0]['choice'] = 'rev000'
                elif change == 'question_options':
                    r = select(DECISIONS)
                    r['body']['questions'][0]['choices'].reverse()
                elif change == 'missing_tokens':
                    r = select(DECISIONS)
                    r['reply']['usage']['output_tokens'] = 0
                elif change == 'moderation_score':
                    r = select(MODERATIONS)
                    r['reply']['results'][0]['category_scores']['harassment'] = 0.9
                elif change == 'wrong_source':
                    r = select(MODERATIONS)
                    r['body']['input'] = 'Unrelated report'
                elif change == 'projection':
                    r = select(CASE)
                    r['sdk_projection'] = projection({})
                elif change == 'accessor':
                    r = select(DECISIONS)
                    r['accessor'] = 'resource'
                elif change == 'trace':
                    r = rows[1]
                    r['trace'] = rows[0]['trace']
                elif change == 'missing_request':
                    r = rows.pop()
                else:
                    r = rows[-1]
                    rows.append(deepcopy(r))
                if change != 'projection':
                    r['sdk_projection'] = projection(sdk_projection(r['reply'] if r['status'] < 400 else None))
                verify_actor(actor, sdk, self.records, self.release, self.catalog)
