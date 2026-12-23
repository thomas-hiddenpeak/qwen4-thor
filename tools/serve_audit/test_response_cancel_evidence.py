"""Exercise cursor integrity, tenant ownership and idempotent cancellation using actual SDK captures."""
from collections import Counter
from copy import deepcopy
import json
import unittest

from .agent_registry_business import projection
from .project_review_business import sdk_projection
from .response_cancel_evidence import CANCEL, OBSERVER, cancel_campaign, foreground_packets, job_packets, json_mode_packets
from .sdk_business_evidence import Catalog, CLIENTS, EVIDENCE


class LiveCancellation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = EVIDENCE / 'serve-sdk-routes-20261126/background-cancel-wire-20261130.json'
        cls.actors = json.loads(path.read_bytes())
        release = EVIDENCE / 'serve-hosted-skill-archives-20261130/delivery.json'
        cls.publication = json.loads(release.read_bytes())['publication']
        cls.catalog = Catalog.published()

    def check(self, job):
        return job_packets(job, job['sdk'], job['selector'], self.publication, self.catalog)

    def test_six_senders_two_cancel_resources_and_one_resume_client(self):
        _, packets, codes, source = cancel_campaign(EVIDENCE, CLIENTS, self.catalog)
        self.assertEqual((codes, source['requests']), ({'200': 64, '400': 4, '404': 13}, 81))
        cancels = Counter((sdk, self.catalog.match(r, client=sdk)[1]) for sdk, r in packets
                          if r['path'].endswith('/cancel') and r['status'] == 200)
        self.assertEqual(cancels, {(sdk, path): 2 for sdk in CLIENTS for path in (CANCEL, CANCEL+'?beta=true')})
        resumed = [sdk for sdk, r in packets if 'starting_after=' in r['query']]
        self.assertEqual(resumed, [OBSERVER] * 12)

    def test_consumed_delta_must_match_actual_sse(self):
        job = deepcopy(self.actors['jobs'][0])
        job['creation']['parsed'][-1]['delta'] += ' tampered'
        with self.assertRaisesRegex(ValueError, 'SDK event prefix'):
            self.check(job)

    def test_resume_must_start_at_observed_sequence(self):
        job = deepcopy(self.actors['jobs'][0])
        last = job['rows'][0]['last_sequence']
        for obj, key in ((job['resumption']['exchanges'][0], 'url'), (job['rows'][-4], 'query')):
            obj[key] = obj[key].replace('starting_after='+str(last), 'starting_after='+str(last-1))
        with self.assertRaisesRegex(ValueError, 'consumed cursor'):
            self.check(job)

    def test_repeated_cancellation_cannot_lose_usage_or_the_previously_seen_text(self):
        for mutation in ('usage', 'text'):
            with self.subTest(mutation=mutation):
                job = deepcopy(self.actors['jobs'][0])
                for row in job['rows'][-3:]:
                    value = row['reply']
                    if mutation == 'usage':
                        value['usage']['output_tokens'] = 0
                        value['usage']['total_tokens'] = value['usage']['input_tokens']
                    else:
                        item = next(item for item in value['output'] if item['type'] == 'message')
                        next(part for part in item['content'] if part['type'] == 'output_text')['text'] = 'unobserved'
                    row['sdk_projection'] = projection(sdk_projection(value))
                with self.assertRaisesRegex(ValueError, 'output or usage'):
                    self.check(job)

    def test_wrong_selector_body_or_disclosed_owner_job_is_rejected(self):
        original = self.actors['jobs'][0]
        with self.subTest('selector'):
            job = deepcopy(original)
            job['rows'][-3]['query'] = 'beta=true'
            with self.assertRaisesRegex(ValueError, 'JSON request target'):
                self.check(job)
        with self.subTest('body'):
            job = deepcopy(original)
            job['rows'][-3]['request_body_bytes'] = 2
            with self.assertRaisesRegex(ValueError, 'body length'):
                self.check(job)
        with self.subTest('owner id'):
            job = deepcopy(original)
            job['rows'][1]['reply']['error']['message'] += job['id']
            with self.assertRaisesRegex(ValueError, 'disclosed'):
                self.check(job)

    def test_foreground_result_cannot_change_after_denied_cancel(self):
        actor = deepcopy(self.actors['foreground'])
        row = actor['rows'][-1]
        row['reply']['status'] = 'cancelled'
        row['sdk_projection'] = projection(sdk_projection(row['reply']))
        with self.assertRaisesRegex(ValueError, 'foreground result'):
            foreground_packets(actor, self.publication, self.catalog)

    def test_original_json_creation_cannot_be_counted_as_a_streaming_job(self):
        control = deepcopy(self.actors['json_mode'])
        control['rows'][0]['body']['stream'] = True
        with self.assertRaisesRegex(ValueError, 'JSON mode'):
            json_mode_packets(control, self.catalog)
