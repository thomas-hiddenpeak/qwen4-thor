"""MediaWiki acquisition and answer receipts belong to the exact serving role."""
import copy
import hashlib
import json
from pathlib import Path
import unittest

from tools.serve_recovery import ledger, profile_live_reuse as live


ROOT = Path(__file__).resolve().parents[2]
PROOF = ROOT / 'docs/evidence/serve-mediawiki-search-20261202/business.json'


def capacity(role):
    report = json.loads(PROOF.read_bytes())
    run = report['roles'][role]
    lease = run['lease']['lease_sha256']
    obs = dict(role=role, engine=report['engine'], protocol=report['protocol'],
               business=run, lease_sha256=lease)
    return dict(profile=role, identity=dict(binary_sha256=obs['engine'],
                    protocol_sha256=obs['protocol']),
                environment=dict(lease_result_sha256=lease),
                business=dict(live=dict(observation=obs,
                    acceptance_sha256=hashlib.sha256(PROOF.read_bytes()).hexdigest(),
                    evidence_sha256={live.MEDIAWIKI_RECEIPT: ledger.digest(obs)})))


class MediaWikiCapacity(unittest.TestCase):
    def test_replica_lag_witness_binds_the_real_http_result_to_its_model(self):
        path = ROOT / 'docs/evidence/serve-mediawiki-fulltext-20261205/replica-lag-capacity.json'
        report = json.loads(path.read_bytes())
        for role, observed in report['roles'].items():
            row = dict(profile=role, identity=dict(binary_sha256=report['engine'],
                       protocol_sha256=report['protocol']),
                       environment=dict(lease_result_sha256=observed['lease_sha256']),
                       business=dict(live=dict(observation=observed, acceptance_sha256=report['accepted_inputs'],
                           evidence_sha256={live.MEDIAWIKI_LAG_RECEIPT: ledger.digest(observed)})))
            customer = live.mediawiki_lag_witness(row)['customer']
            if role == 'light':
                self.assertEqual(customer['upstream_error']['code'], 'web_search_provider_unavailable')
                self.assertEqual(customer['statuses'], [503, 200, 200, 200, 404])
            else:
                self.assertEqual(customer['denial']['code'], 'web_search_not_configured')
                self.assertEqual(customer['answers'], ['42', '42'])
            row['identity']['binary_sha256'] = report['prior']
            with self.assertRaises(ValueError):
                live.mediawiki_lag_witness(row)

    def test_full_text_requires_the_registered_capacity_and_its_default_business(self):
        path = ROOT / 'docs/evidence/serve-mediawiki-fulltext-20261205/capacity.json'
        report = json.loads(path.read_bytes())
        for role, observed in report['roles'].items():
            row = dict(profile=role, identity=dict(binary_sha256=report['qualified_engine'],
                       protocol_sha256=report['protocol']),
                       environment=dict(lease_result_sha256=report['default_lease']['sha256']),
                       business=dict(live=dict(observation=observed, acceptance_sha256=report['accepted_inputs'],
                           evidence_sha256={live.MEDIAWIKI_FULLTEXT_RECEIPT: ledger.digest(observed)})))
            self.assertEqual(live.mediawiki_fulltext_witness(row), observed)
            self.assertEqual(observed['default_two_clients']['statuses'], [503, 200, 200])
            self.assertEqual(observed['foreign_search_status'], 403)
            self.assertEqual([item['peer'] for item in observed['by_original_id']], [404, 404])
            row['profile'] = 'light' if role == 'primary' else 'primary'
            with self.assertRaises(ValueError):
                live.mediawiki_fulltext_witness(row)

    def test_full_text_rollback_preserves_title_discovery_on_both_apis(self):
        older = dict(mwmbl_v2=True, mediawiki_opensearch=True)
        enabled = dict(older, mediawiki_search=True)
        caps = dict(web_search=dict(optional_providers=enabled, limit=3),
                    responses=dict(web_search=dict(optional_providers=enabled, offline=True)))
        self.assertEqual(live.mediawiki_prior_capabilities(caps, full_text=True),
                         dict(web_search=dict(optional_providers=older, limit=3),
                              responses=dict(web_search=dict(optional_providers=older, offline=True))))
        for providers in (older, dict(enabled, mediawiki_search=1), dict(enabled, unknown=True)):
            for side in ('chat', 'responses'):
                bad = copy.deepcopy(caps)
                target = bad if side == 'chat' else bad['responses']
                target['web_search']['optional_providers'] = providers
                with self.assertRaises(ValueError):
                    live.mediawiki_prior_capabilities(bad, full_text=True)

    def test_each_role_has_three_answers_and_rejects_foreign_access(self):
        for role in ('primary', 'light'):
            with self.subTest(role=role):
                obs = live.mediawiki_witness(capacity(role))['business']
                self.assertEqual(set(obs['results']), {'sdk-chat', 'sdk-live', 'sdk-offline'})
                for item in obs['results'].values():
                    marker = '[source](<' + item['source'] + '>)'
                    self.assertEqual(item['text'].replace(marker, '').strip(), 'search')
                    self.assertTrue(item['characters'])
                    for begin, end in item['characters']:
                        self.assertEqual(item['text'][begin:end], marker)
                self.assertEqual(obs['cross_project_read'], [404, 404])
                self.assertEqual(obs['other_client_search'], 403)
                self.assertEqual(obs['independent_chat'], '42')
                self.assertGreater(obs['stream_events'], 0)

    def test_changing_answer_or_access_and_recomputing_digest_fails(self):
        for key, value in [('results', {}), ('stream_events', 0), ('other_client_search', 200),
                           ('cross_project_read', [200, 404])]:
            with self.subTest(key=key):
                row = capacity('primary')
                proof = row['business']['live']
                proof['observation']['business'][key] = value
                proof['evidence_sha256'][live.MEDIAWIKI_RECEIPT] = ledger.digest(proof['observation'])
                with self.assertRaises(ValueError):
                    live.mediawiki_witness(row)

    def test_swap_role_lease_binary_or_protocol_fails(self):
        for path, value in [('profile', 'primary'), ('environment.lease_result_sha256', '0' * 64),
                            ('identity.binary_sha256', '1' * 64), ('identity.protocol_sha256', '2' * 64)]:
            with self.subTest(path=path):
                row = capacity('light')
                parent = row
                *prefix, final = path.split('.')
                for name in prefix:
                    parent = parent[name]
                parent[final] = value
                with self.assertRaises(ValueError):
                    live.mediawiki_witness(row)

    def test_rollback_changes_only_provider_declarations(self):
        providers = dict(mwmbl_v2=True, mediawiki_opensearch=True)
        current = dict(web_search=dict(optional_providers=providers, limit=3),
                       responses=dict(web_search=dict(optional_providers=providers, offline=True),
                                      output_items=['web_search_call']))
        frozen = copy.deepcopy(current)
        previous = live.mediawiki_prior_capabilities(current)
        self.assertEqual(current, frozen)
        self.assertEqual(previous, dict(web_search=dict(optional_providers={'mwmbl_v2': True}, limit=3),
            responses=dict(web_search=dict(optional_providers={'mwmbl_v2': True}, offline=True),
                           output_items=['web_search_call'])))

    def test_missing_or_unreviewed_provider_cannot_qualify(self):
        expected = dict(mwmbl_v2=True, mediawiki_opensearch=True)
        for old in (None, {'mwmbl_v2': True}, dict(expected, extra=True),
                    dict(expected, mediawiki_opensearch=1), dict(expected, mwmbl_v2=False)):
            for side in ('chat','responses'):
                with self.subTest(value=old, side=side):
                    row = dict(web_search=dict(optional_providers=old if side=='chat' else expected),
                               responses=dict(web_search=dict(optional_providers=old if side=='responses' else expected)))
                    with self.assertRaises(ValueError):
                        live.mediawiki_prior_capabilities(row)


if __name__ == '__main__':
    unittest.main()
