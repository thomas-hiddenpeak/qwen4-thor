"""Cross-check the read-only guide against the SDK index and actual upload traces."""
import base64
from collections import Counter
from copy import deepcopy
import csv
import json
import unittest

from tools.serve_audit import single_attempt_guide as guide
from tools.serve_audit.creation_recovery_matrix import EVIDENCE, bound_record


class SingleAttemptGuideTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = guide.current()
        with (EVIDENCE / guide.sdk.recovery.CURRENT_TABLE / 'sdk.csv').open(newline='') as src:
            cls.index = list(csv.DictReader(src))
        inputs = guide.sdk.inputs()
        cls.versions = inputs['versions']
        cls.issued = inputs['reference']['publication']

    def test_keep_single_send_advice_even_after_a_proven_retry_rejection(self):
        self.assertEqual(len(self.versions), 6)
        self.assertEqual(sum(int(r['observations']) for r in self.rows), 572)
        native = [r for r in self.rows if 'native_tls_fixture' in r['sources'].split()]
        self.assertEqual(len(native), 12)
        for row in native:
            self.assertIn(row['target'], (guide.UPLOAD+'complete', guide.UPLOAD+'cancel'))
            self.assertEqual(row['sources'], 'native_tls_fixture offline_variant')
            self.assertEqual(row['next_step'], 'unconfirmed')
            self.assertEqual(row['original_result_receipt'], 'no')
        for version in self.versions:
            rows = guide.select(self.rows, sdk=version)
            self.assertEqual(Counter(r['next_step'] for r in rows), dict(
                read_status=4, read_visibility=1, read_activity=1, unconfirmed=3, no_result_receipt=11))
            self.assertTrue(all(r['automatic_retry'] == 'no' for r in rows))
            for row in rows:
                if row['target'] == guide.DELETE:
                    self.assertEqual((row['single_attempt_only'], row['sources'], row['next_step'],
                                      row['original_result_receipt']),
                                     ('', 'offline_variant thor_tls', 'read_visibility', 'no'))
                else:
                    self.assertEqual(row['single_attempt_only'], 'yes')
                self.assertEqual(bool(row['get_target']), row['next_step'].startswith('read_'))

    def test_beta_is_never_substituted(self):
        for path in ('/responses/compact', '/responses/input_tokens'):
            for suffix in ('', '?beta=true'):
                row, = guide.select(self.rows, path=path+suffix, sdk='python-2.8.1')
                self.assertEqual(row['target'], '/v1'+path+suffix)
                self.assertEqual(row['next_step'], 'no_result_receipt')
        for route in ('/responses/{response_id}', '/responses/{response_id}?beta=false',
                      '/responses/{response_id}?beta=true&beta=true'):
            with self.assertRaises(ValueError):
                guide.select(self.rows, method='DELETE', path=route)
        with self.assertRaises(ValueError):
            guide.select(self.rows, method='GET', path=guide.DELETE)
        with self.assertRaises(ValueError):
            guide.select(self.rows, sdk='python-0.0.0')
        for row in guide.select(self.rows, method='DELETE'):
            self.assertEqual(row['get_target'], '/v1/responses/{response_id}?beta=true')
            self.assertEqual(row['next_step'], 'read_visibility')
            self.assertEqual(row['cancelled_status'], '')

    def test_newer_reads_preserve_the_route_and_the_original_evidence(self):
        evidence = Counter()
        caveats = []
        for row in self.rows:
            if row['prior_dispatch_caveat']:
                self.assertEqual(row['target'], guide.STORE + '/search')
                caveats.append(row['sdk'])
            if row['get_target']:
                evidence[row['read_pair_evidence']] += row['offline_read_pairs']
                self.assertEqual(row['original_result_receipt'], 'no')
            else:
                self.assertEqual((row['read_pair_evidence'], row['offline_read_pairs']), ('', 0))
        self.assertEqual(evidence, {guide.CANCEL_READ: 860, guide.OTHER_READ: 560})
        self.assertCountEqual(caveats, ['node-6.34.0', 'node-7.47.0'])

    def test_direct_checks_do_not_change_original_receipts(self):
        selected = [row for row in self.rows if row['direct_first_send']]
        cancellations = {p+'/cancel' for p in guide.CANCEL}
        unconfirmed = {guide.UPLOAD+'complete', guide.UPLOAD+'cancel', guide.CHATKIT}
        search = guide.STORE+'/search'
        direct = set(guide.COMPUTE) | cancellations | {guide.DELETE,search} | unconfirmed
        self.assertEqual(Counter(row['target'] for row in selected),
                         {target:6 for target in direct})
        self.assertEqual(sum(row['direct_checks'] for row in selected), 1296)
        self.assertEqual(Counter(row['direct_phase'] for row in self.rows), {'send_and_check_once':120})
        for row in self.rows:
            self.assertNotIn('direct_reader', row)
            self.assertIn(row['target'], direct)
            action = 'read_status' if row['target'] in cancellations else 'no_result_receipt'
            if row['target'] == guide.DELETE:
                action = 'read_visibility'
            if row['target'] in unconfirmed:
                action = 'unconfirmed'
            if row['target'] == search:
                action = 'read_activity'
            self.assertEqual((row['next_step'],row['original_result_receipt'],row['automatic_retry'],
                              row['direct_delivery']), (action,'no','no','source_checkout'))
            self.assertTrue(row['direct_source'])
            compute = row['target'].startswith(('/v1/responses/compact', '/v1/responses/input_tokens'))
            self.assertEqual(row['direct_source'] == guide.COMPUTE_SELECTORS, compute)
            factor = 2 if compute else 1
            if row['sdk'].startswith('python-'):
                sync, async_ = row['direct_first_send'].split()
                self.assertEqual(sync+'_async', async_)
                self.assertIn('.py:', sync)
                self.assertEqual(row['direct_checks'], factor * (6 if row['sdk']=='python-2.8.1' else 12))
            else:
                self.assertIn('.mjs:', row['direct_first_send'])
                self.assertEqual(row['direct_checks'], factor * 6)
                if '/responses/compact' in row['target']:
                    self.assertEqual(row['direct_first_send'], 'tools/serve_responses/compact_client.mjs:compactWindow')

    def test_compaction_requires_both_header_variants_on_the_same_route(self):
        row, = guide.select(self.rows, path='/responses/compact?beta=true', sdk='node-7.47.0')
        stage = guide.COMPUTE_SELECTORS
        capture = bound_record(EVIDENCE, stage, 'observed.json.gz')[row['sdk']]
        for name, at, replacement in [('original', 4, None), ('partial', 2, []), ('disconnect', 3, '1')]:
            altered = deepcopy(capture)
            altered['node']['workload/agent/beta/compact/'+name]['trace'][0][at] = replacement
            with self.subTest(case=name), self.assertRaises(ValueError):
                guide.with_direct_results([dict(row)], {stage: {row['sdk']: altered}}, selectors=True)

    def test_unconfirmed_writes_bind_the_first_call_only(self):
        records = bound_record(EVIDENCE, guide.GRANTS, 'observed.json.gz')
        for path, method in ((guide.CHATKIT,'cancelChatKitSessionOnce'),
                             (guide.UPLOAD+'complete','completeUploadOnce'),
                             (guide.UPLOAD+'cancel','cancelUploadOnce')):
            row, = guide.select(self.rows, path=path, sdk='node-7.47.0')
            self.assertEqual((row['next_step'], row['get_target']), ('unconfirmed',''))
            self.assertTrue(row['direct_first_send'].endswith(':'+method))
            with self.assertRaises(ValueError):
                guide.with_direct_results([dict(row, next_step='read_status')], {guide.GRANTS:records})
            spec = guide.DIRECT[path]
            bad = deepcopy(records[row['sdk']])
            trace = bad['node']['key/'+spec.lost]['trace']
            trace.append(trace[0])
            with self.assertRaises(ValueError):
                guide.direct_checks(row, spec, bad)

    def test_cancel_proof_binds_parent_path_suffix_header_and_read_policy(self):
        for path in guide.CANCEL:
            row, = guide.select(self.rows, path=path+'/cancel', sdk='node-7.47.0')
            spec = guide.DIRECT[row['target']]
            capture = bound_record(EVIDENCE, spec.stage, 'observed.json.gz')[row['sdk']]
            self.assertEqual(guide.direct_checks(row, spec, capture), 6)
            self.assertEqual(row['get_target'], path)
            self.assertIn('cancelJobOnce', row['direct_first_send'])
            for index, value in [(0, 'GET'), (1, '/gateway'+spec.example_path.removesuffix('/cancel')),
                                 (1, '/gateway'+spec.example_path.replace('_demo', '_other', 1)),
                                 (4, None if spec.beta_header else 'assistants=v2')]:
                damaged = deepcopy(capture)
                damaged['node']['workload/'+spec.accepted]['trace'][0][index] = value
                with self.assertRaises(ValueError):
                    guide.direct_checks(row, spec, damaged)
            for change in (dict(next_step='no_result_receipt'), dict(automatic_retry='yes'),
                           dict(original_result_receipt='yes')):
                with self.assertRaises(ValueError):
                    guide.with_direct_results([dict(row, **change)], {spec.stage: {row['sdk']: capture}})

    def test_direct_proof_binds_sdk_selector_attempt_and_outcome(self):
        row, = guide.select(self.rows, path='/responses/input_tokens?beta=true', sdk='python-3.55.1')
        spec = guide.DIRECT[row['target']]
        capture = bound_record(EVIDENCE, spec.stage, 'observed.json.gz')[row['sdk']]
        self.assertEqual(guide.direct_checks(row, spec, capture), 12)
        for bad in (dict(capture, version='2.8.1'), dict(capture, async_={}),
                    dict(capture, sync={}), dict(capture, node=capture['sync'])):
            with self.assertRaises(ValueError):
                guide.direct_checks(row, spec, bad)
        for key, value in (
            ('outcome', 68.0), ('outcome', 'accepted'),
            ('trace', [['POST', '/gateway/v1/responses/input_tokens', [], '0', None]]),
            ('trace', [['POST', '/gateway/v1/responses/compact', [['beta','true']], '0', None]]),
            ('trace', [['POST', '/gateway/v1/responses/input_tokens', [['beta','true']], '1', None]]),
        ):
            bad = deepcopy(capture)
            bad['async_']['workload/'+spec.accepted][key] = value
            with self.assertRaises(ValueError):
                guide.direct_checks(row, spec, bad)
        for name in (spec.accepted, spec.rejected, spec.lost):
            bad = deepcopy(capture)
            bad['sync']['key/'+name]['trace'] *= 2
            with self.assertRaises(ValueError):
                guide.direct_checks(row, spec, bad)
            del bad['sync']['key/'+name]
            with self.assertRaises(ValueError):
                guide.direct_checks(row, spec, bad)

    def test_response_delete_evidence_is_not_shared_across_selectors(self):
        for version in self.versions:
            ordinary, = [row for row in self.index if row['method']=='DELETE'
                         and row['target']=='/v1/responses/{response_id}' and row['sdk']==version]
            marked, = guide.select(self.rows, method='DELETE', sdk=version)
            self.assertEqual(ordinary['outcomes'], '409/stored_write_outcome_unknown')
            self.assertEqual((marked['outcomes'], marked['get_target']),
                             ('409/stored_write_outcome_unknown disconnect', guide.DELETE))
            self.assertEqual(set(ordinary['evidence'].split()),
                             {guide.sdk.recovery.SESSION_WRITES, guide.sdk.recovery.SESSION_RESOURCES})
            self.assertEqual(set(marked['evidence'].split()),
                             {guide.sdk.recovery.BETA_RECOVERY, guide.sdk.recovery.beta_delete.TABLE})
            method = 'delete_response_once' if version.startswith('python-') else 'deleteResponseOnce'
            self.assertIn(method, marked['direct_first_send'])
            self.assertEqual(marked['original_result_receipt'], 'no')
            self.assertNotIn(ordinary['target'], guide.DIRECT)

    def test_deletion_proof_must_use_delete_and_the_same_beta_selection(self):
        row, = guide.select(self.rows, method='DELETE', sdk='python-2.8.1')
        spec = guide.DIRECT[guide.DELETE]
        record = bound_record(EVIDENCE, spec.stage, 'observed.json.gz')[row['sdk']]
        for index, value in ((0,'POST'), (2,[]), (2,[['beta','true'],['beta','true']])):
            bad = deepcopy(record)
            bad['async_']['key/'+spec.lost]['trace'][0][index] = value
            with self.assertRaises(ValueError):
                guide.direct_checks(row, spec, bad)
        with self.assertRaises(ValueError):
            guide.with_direct_results([dict(row, method='POST')], {spec.stage:{row['sdk']:record}})

    def test_read_pairs_require_matching_routes_and_complete_unique_coverage(self):
        cancel, other = map(guide.read_pairs, (guide.CANCEL_READ, guide.OTHER_READ))
        for changed in (other[:-1], other + [other[0]], [dict(other[0], get_target='wrong'), *other[1:]],
                        [dict(other[0], observed_access='wrong'), *other[1:]]):
            with self.assertRaises(ValueError):
                guide.with_reads(deepcopy(self.rows), {guide.CANCEL_READ: cancel, guide.OTHER_READ: changed})

    def test_repeated_search_can_extend_retention_even_without_hits(self):
        store = '/v1/vector_stores/{vector_store_id}'
        rows = guide.select(self.rows, method='POST', path=store + '/search')
        self.assertEqual({r['sdk'] for r in rows}, set(self.versions))
        for row in rows:
            self.assertEqual((row['next_step'], row['get_target']), ('read_activity', store))
            self.assertEqual(row['resend_risk'], 'new_search_may_extend_retention')
            self.assertEqual(row['original_result_receipt'], 'no')
            self.assertEqual(row['automatic_retry'], 'no')
            name = 'search_vector_store_once' if row['sdk'].startswith('python-') else 'searchVectorStoreOnce'
            self.assertIn(name, row['direct_first_send'])

    def test_no_fallback_for_wrong_store_or_selector(self):
        row, = guide.select(self.rows, path=guide.STORE+'/search', sdk='node-6.34.0')
        spec = guide.DIRECT[row['target']]
        records = {spec.stage:bound_record(EVIDENCE, spec.stage, 'observed.json.gz')}
        for delta in (dict(get_target='/v1/wrong'),dict(resend_risk='no'),dict(target=row['target']+'?beta=true')):
            with self.assertRaises(ValueError):
                guide.with_direct_results([dict(row, **delta)], records)
        records[spec.stage][row['sdk']]['node']['key/anchor']['trace'][0][1] = '/gateway/v1/vector_stores/vs_other/search'
        with self.assertRaises(ValueError):
            guide.with_direct_results([dict(row)], records)

    def test_preserve_parents_and_access(self):
        for row in self.rows:
            if row['next_step'] != 'read_status':
                continue
            self.assertEqual(row['get_target'] + '/cancel', row['target'])
            evals = '/evals/' in row['target']
            self.assertEqual(row['cancelled_status'], 'canceled' if evals else 'cancelled')
            if evals and row['sdk'] in ('node-6.34.0', 'python-2.8.1', 'python-2.33.0'):
                self.assertEqual((row['sdk_access'], row['observed_access']), ('legacy_cancel', 'sdk_post'))
                self.assertEqual(row['get_access'], 'resource')

    def test_no_fallback_for_route_or_sdk_drift(self):
        write = next(r for r in self.index if r['method'] == 'DELETE' and r['target'] == guide.DELETE)
        read = next(r for r in self.index if r['method'] == 'GET' and r['target'] == guide.DELETE)
        for altered in (self.index + [write], self.index + [dict(write, target='/v1/new')],
                        [dict(r, single_attempt_only='yes') if r == write else r for r in self.index],
                        [dict(r, outcomes='200/deleted') if r == write else r for r in self.index],
                        [dict(r, evidence='unknown') if r == write else r for r in self.index],
                        [r for r in self.index if r != write], [r for r in self.index if r != read],
                        [dict(r, historical_http_status_counts='404=1') if r == read else r
                         for r in self.index]):
            with self.assertRaises(ValueError):
                list(guide.classify(altered, self.versions))

    def test_no_upload_or_session_get_on_either_package(self):
        recorded = bound_record(EVIDENCE, guide.CANCEL_LOOKUP, 'observation.json.gz')['result']
        self.assertEqual(set(recorded['reopened']['clients']), set(self.versions))
        for row in self.rows:
            cancelled = row['target'] == '/v1/uploads/{upload_id}/cancel'
            self.assertEqual(row['newer_cancelled_upload_evidence'], guide.CANCEL_LOOKUP if cancelled else '')
            self.assertEqual(row['newer_chatkit_status_evidence'],
                             guide.CHATKIT_LOOKUP if row['target'] == guide.CHATKIT else '')
            completed = row['target'] == '/v1/uploads/{upload_id}/complete'
            self.assertEqual(row['newer_completed_upload_evidence'], guide.files.STAGE if completed else '')
            if row['next_step'] == 'unconfirmed':
                self.assertNotIn(('GET', row['target'].rsplit('/', 1)[0]),
                                 {(r['method'], r['target']) for r in self.index})
        old = bound_record(EVIDENCE, guide.files.STAGE, 'readback.json')
        for role in ('primary', 'fallback'):
            for field in ('manifest', 'parameters'):
                changed = deepcopy(old)
                changed['pair'][role][field] = 'wrong' if field == 'manifest' else {
                    '/v1/uploads': ['q4t_replay_only']}
                with self.assertRaises(ValueError):
                    guide.verify_packages(self.issued, changed)
        with self.assertRaises(ValueError):
            guide.verify_packages(dict(self.issued, publication_revision=795), old)

    def test_newer_engine_returns_current_upload_via_creation_only(self):
        proof = bound_record(EVIDENCE, guide.files.STAGE, 'observation.json.gz')
        result = proof['result']
        self.assertEqual(result['status'], 'PASS')
        self.assertNotEqual(result['engine'], result['registered_engine'])
        calls = {r['name']: r for r in result['business']['requests']}

        def recorded(name):
            return json.loads(base64.b64decode(proof['base64'][name], validate=True))

        create = calls['upload-create']
        current = calls['current']
        for field in ('tenant', 'method', 'path', 'test_key'):
            self.assertEqual(create[field], current[field])
        self.assertTrue(create['test_key'])
        self.assertEqual((current['method'], current['path'], current['status']),
                         ('POST', '/service/v1/uploads', 200))
        self.assertEqual(recorded('current.request'),
                         dict(recorded('upload-create.request'), q4t_replay_only=True))
        pending = recorded('upload-lookup.wire')
        done = recorded('current.wire')
        self.assertEqual((pending['status'], done['status']), ('pending', 'completed'))
        self.assertEqual(pending['id'], done['id'])
        self.assertTrue(done['file']['id'])
        for action in ('finish', 'finish-again'):
            self.assertEqual(calls[action]['path'], current['path'] + '/' + done['id'] + '/complete')
            self.assertEqual(recorded(action + '.request'), recorded('finish.request'))
            self.assertEqual(recorded(action + '.wire'), done)
