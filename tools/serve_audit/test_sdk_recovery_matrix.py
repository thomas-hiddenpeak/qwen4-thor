"""No ordinary Responses control may stand in for an explicit beta request."""
import csv
from copy import deepcopy
import io
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from tools.serve_audit import sdk_recovery_matrix as matrix
from tools.serve_audit import stored_write_matrix as recovery


def rows(raw):
    return list(csv.DictReader(io.StringIO(raw)))


class CatalogueRegistration(unittest.TestCase):
    def inputs_with(self, replacements):
        read = Path.read_bytes

        def read_bytes(path):
            return replacements[path] if path in replacements else read(path)

        with patch.object(Path, 'read_bytes', read_bytes):
            return matrix.inputs()

    def test_registration_upgrades_do_not_relabel_the_original_catalogue(self):
        docs = matrix.EVIDENCE.parent
        expected = json.loads((matrix.EVIDENCE/'serve-combined-delivery-20261217/issued.json').read_bytes())
        for revision, stage in ((796, 'serve-tool-registration-20261224'),
                                (798, 'native-device-20261228')):
            with self.subTest(revision=revision):
                queue = dict(registered_baseline=revision, registration=f'evidence/{stage}/issued.json')
                data = json.dumps(dict(execution_queue=queue)).encode()
                values = self.inputs_with({docs/'serve-master-goals-v2.json': data})
                self.assertEqual(values['reference'], expected)

    def test_substituted_method_receipt_is_not_accepted_even_with_the_same_counts(self):
        original = matrix.EVIDENCE/'serve-combined-delivery-20261217/issued.json'
        changed = json.loads(original.read_bytes())
        changed['keyed_receipts'][0]['path'] = '/responses'
        with self.assertRaisesRegex(ValueError, 'method receipt'):
            self.inputs_with({original: json.dumps(changed).encode()})

    def test_historical_lookup_still_checks_the_current_registration(self):
        ledger = matrix.EVIDENCE.parent/'serve-master-goals-v2.json'
        current = json.loads(ledger.read_bytes())['execution_queue']
        issued = ledger.parent/current['registration']
        record = json.loads(issued.read_bytes())
        for change in (dict(status='FAIL'), dict(publication=dict(record['publication'], status='FAIL')),
                       dict(publication=dict(record['publication'],
                                             publication_revision=current['registered_baseline'] + 1))):
            with self.subTest(fields=list(change)), self.assertRaisesRegex(ValueError, 'registration'):
                self.inputs_with({issued: json.dumps(dict(record, **change)).encode()})


class RecordedTerminalRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old = matrix.build(table=recovery.beta_delete.TABLE)
        cls.new = matrix.build(table=recovery.recorded.TABLE)

    def test_only_both_get_selectors_gain_retained_terminal_coverage(self):
        self.assertEqual(self.new.encode(), (matrix.EVIDENCE/recovery.recorded.TABLE/'sdk.csv').read_bytes())
        report = matrix.summary(self.new)
        self.assertEqual([report[k] for k in ('observations', 'with_observations', 'beta_observations',
                                              'single_attempt_only')], [7730, 852, 1964, 114])
        changed = [(a, b) for a, b in zip(rows(self.old), rows(self.new), strict=True) if a != b]
        self.assertEqual(len(changed), 12)
        for old, new in changed:
            self.assertEqual(new['method'], 'GET')
            self.assertIn(new['target'], (recovery.recorded.TARGET, recovery.recorded.BETA))
            self.assertEqual(new['recorded_terminal_replay'], 'failed incomplete')
            self.assertEqual(new['historical_http_status_counts'], old['historical_http_status_counts'])
            reads = 7 if new['target'] == recovery.recorded.BETA else 6
            self.assertEqual(int(new['observations']) - int(old['observations']),
                             reads * (2 if new['sdk'].startswith('python-') else 1))

    def test_unmatched_or_derived_observations_do_not_establish_replay(self):
        original = (matrix.EVIDENCE/recovery.recorded.TABLE/'matrix.csv').read_text()
        lines = original.splitlines(keepends=True)
        i = next(i for i, line in enumerate(lines) if ',beta/incomplete,recorded_thor_memory,' in line
                 and ',resource,' in line)
        lines.append(lines.pop(i))
        inputs = matrix.inputs()
        for replacement in ('', lines[-1]*2, lines[-1].replace('beta/incomplete', 'standard/incomplete'),
                            lines[-1].replace(',resource,', ',resource_query,'),
                            lines[-1].replace('recorded_thor_memory', 'offline_variant'),
                            lines[-1].replace('200/incomplete', '200/completed')):
            with self.subTest(change=replacement), self.assertRaises(ValueError):
                matrix.join(observations=''.join(lines[:-1]) + replacement, **inputs)


class BetaDeleteRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.beta = recovery.beta_delete
        cls.versions = recovery.sdk_index(matrix.EVIDENCE)
        cls.business = recovery.bound_record(
            matrix.EVIDENCE, cls.beta.TABLE, 'observation.json.gz')['business']

    def test_only_the_beta_deletion_cells_gain_retry_evidence(self):
        before = rows(matrix.build(table=recovery.ITEM_READS))
        table = matrix.build(table=self.beta.TABLE)
        self.assertEqual(table.encode(), (matrix.EVIDENCE/self.beta.TABLE/'sdk.csv').read_bytes())
        report = matrix.summary(table)
        self.assertEqual([report[k] for k in ('observations', 'with_observations', 'beta_observations',
                                              'single_attempt_only')], [7600, 852, 1894, 114])
        changed = [(a, b) for a, b in zip(before, rows(table), strict=True) if a != b]
        self.assertEqual(sorted(b['sdk'] for _, b in changed), self.versions)
        for old, new in changed:
            self.assertEqual((new['method'], new['target'], new['single_attempt_only']),
                             ('DELETE', self.beta.TARGET, ''))
            self.assertEqual(new['historical_http_status_counts'], old['historical_http_status_counts'])
            extra = (2 if new['sdk'].startswith('python-') else 1)
            extra += new['sdk'] in ('node-7.47.0', 'python-3.55.1')
            self.assertEqual(int(new['observations']) - int(old['observations']), extra)
            self.assertEqual(new['outcomes'], '409/stored_write_outcome_unknown disconnect')
            self.assertEqual(new['sources'], 'offline_variant thor_tls')

    def test_lost_request_and_lost_reply_are_distinct(self):
        pairs = list(self.beta.rows(self.versions, self.business))
        for case, count in [('lost_request', 10), ('lost_reply', 2)]:
            self.assertEqual(sum(row[6] == case for row in pairs), count)
        self.assertTrue(all(row[7:11] == ('thor_tls', 2, '0 1', '409/' + self.beta.UNKNOWN)
                            for row in pairs))

    def test_reject_cross_selector_replays_and_unproven_outcomes(self):
        for case in ('query', 'beta', 'tenant', 'id', 'delete', 'body', 'retry', 'stop',
                     'code', 'error', 'extra', 'missing', 'retained', 'gone', 'chat', 'first'):
            data = deepcopy(self.business)
            events = data['events']
            record = next(e for e in events if e.get('mode') == 'node' and e['loss'] == 'after')
            first, retry = record['calls']
            by_name = {e['name']: e for e in events if 'name' in e}
            if case == 'query':
                retry['path'] = retry['path'].split('?')[0]
            elif case == 'beta':
                retry['beta'] = None
            elif case == 'tenant':
                by_name['foreign']['tenant'] = 'alpha'
            elif case == 'id':
                first['body']['id'] = by_name['plain-before']['body']['id']
            elif case == 'delete':
                first['body']['deleted'] = 1
            elif case == 'body':
                first['body']['object'] = 'response'
            elif case == 'retry':
                retry['count'] = '0'
            elif case == 'stop':
                retry['retry'] = ['true']
            elif case == 'code':
                record['code'] = 'conflict'
            elif case == 'error':
                retry['body']['error']['code'] = 'object_not_found'
            elif case == 'extra':
                record['calls'].append(retry)
            elif case == 'missing':
                events.remove(record)
            elif case == 'retained':
                by_name['plain-retained']['body']['output'] = []
            elif case == 'gone':
                by_name['agent-gone']['status'] = 200
            elif case == 'chat':
                by_name['chat']['body']['choices'][0]['message']['content'] = '0'
            elif case == 'first':
                next(e for e in events if e.get('loss') == 'before')['calls'][0]['status'] = 200
            with self.subTest(case=case), self.assertRaises(ValueError):
                list(self.beta.rows(self.versions, data))


class ConversationItemRecovery(unittest.TestCase):
    def test_item_index_only_adds_item_reads(self):
        before = rows(matrix.build(table=recovery.responses.TABLE))
        table = matrix.build(table=recovery.ITEM_READS)
        self.assertEqual(table.encode(), (matrix.EVIDENCE/recovery.ITEM_READS/'sdk.csv').read_bytes())
        report = matrix.summary(table)
        self.assertEqual([report[k] for k in ('observations', 'with_observations', 'beta_observations',
                                              'single_attempt_only')], [7588, 852, 1882, 120])
        changed = [b for a, b in zip(before, rows(table), strict=True) if a != b]
        self.assertEqual(len(changed), 6)
        self.assertEqual({r['sdk'] for r in changed}, set(recovery.sdk_index(matrix.EVIDENCE)))
        for row in changed:
            self.assertEqual((row['method'], row['target'], row['observed_access']),
                             ('GET', recovery.ITEM, 'sdk_get'))
            self.assertEqual(row['observations'], '72' if row['sdk'].startswith('python-')
                             and row['sdk'] != 'python-2.8.1' else '36')


class SDKRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = matrix.inputs()
        root = matrix.EVIDENCE / recovery.BETA_RECOVERY
        cls.traces = recovery.bound_record(matrix.EVIDENCE, recovery.BETA_RECOVERY, 'results.json.gz')['new']
        cls.events = recovery.with_beta_recovery(clients=cls.traces)
        cls.sdk = matrix.join(observations=cls.events, **cls.inputs)
        cls.published = root

    def test_publication_preserves_original_tables(self):
        prior = (matrix.EVIDENCE / recovery.BATCH_RECEIPTS / 'matrix.csv').read_bytes()
        self.assertTrue(self.events.encode().startswith(prior))
        self.assertEqual(self.events.encode(), (self.published/'matrix.csv').read_bytes())
        self.assertEqual(self.sdk.encode(), (self.published/'sdk.csv').read_bytes())
        base = rows(self.inputs['business'])
        sdk = rows(matrix.select(self.sdk, scope='official'))
        self.assertEqual(base, [{k: row[k] for k in base[0]} for row in sdk])
        extensions = rows(matrix.select(self.sdk, scope='extension'))
        self.assertEqual(len(extensions), 8 * 6)
        self.assertTrue(all(not r['sdk_access'] and r['declaration'] == 'outside_reference'
                            and int(r['observations']) for r in extensions))
        report = matrix.summary(self.sdk)
        self.assertEqual(report['observations'], len(rows(self.events)))
        self.assertEqual((report['beta_rows'], report['beta_observations']), (42, 360))
        self.assertEqual(report['declarations_by_sdk_row'],
                         dict(exact_success=217*6, pending=12*6, additional_keyed_success=2*6,
                              outside_reference=8*6))
        self.assertTrue(all(r['observations'] == '0' for r in sdk if r['declaration'] == 'pending'))

    def test_input_pages_preserve_both_paths_and_the_old_matrix(self):
        root = matrix.EVIDENCE/recovery.INPUT_PAGES
        events = recovery.with_input_pages()
        self.assertEqual(events.encode(), (root/'matrix.csv').read_bytes())
        self.assertTrue(events.startswith(self.events))
        added = rows(events)[len(rows(self.events)):]
        self.assertEqual(len(added), 504)
        current = matrix.join(observations=events, **self.inputs)
        self.assertEqual(current.encode(), (root/'sdk.csv').read_bytes())
        report = matrix.summary(current)
        self.assertEqual((report['observations'], report['with_observations'],
                          report['beta_observations'], report['single_attempt_only']), (4208, 834, 612, 120))
        affected = {recovery.INPUT_ROUTE, recovery.INPUT_ROUTE+recovery.BETA_SUFFIX}
        for prior, now in zip(rows(self.sdk), rows(current), strict=True):
            if now['target'] not in affected:
                self.assertEqual(prior, now)
                continue
            new = [r for r in added if r['path'] == now['target'] and r['sdk'] == now['sdk']]
            self.assertEqual(len(new), int(now['observations'])-int(prior['observations']))
            self.assertEqual({r['sdk_access'] for r in new}, {'sdk_get'})
            self.assertIn('disconnect', now['outcomes'].split())
            self.assertIn('200/invalid_page', now['outcomes'].split())

    def test_page_failures_and_cursor_changes_cannot_be_published(self):
        source = recovery.bound_record(matrix.EVIDENCE, recovery.INPUT_PAGES, 'observed.json.gz')
        for damage in ('omit', 'alias', 'ordering', 'retry', 'selector', 'cursor', 'header', 'outcome'):
            clients = deepcopy(source)
            data = clients['node-7.47.0']['node']
            row = data['workload/beta/explicit']
            query = row['trace'][0][2]
            if damage == 'omit':
                del data['key/regular/lost']
            elif damage == 'alias':
                row['trace'] = data['workload/regular/explicit']['trace']
            elif damage == 'ordering':
                query[-1][1] = 'desc'
            elif damage == 'retry':
                row['trace'] *= 2
            elif damage == 'selector':
                query.remove(['beta','true'])
            elif damage == 'cursor':
                query[0][1] = 'item_other'
            elif damage == 'header':
                data['workload/regular/multi']['trace'][0][4] = None
            else:
                data['key/regular/503']['outcome'] = row['outcome']
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                list(recovery.input_page_rows(matrix.EVIDENCE, clients))

    def test_conversation_recovery_only_changes_the_six_list_entries(self):
        root = matrix.EVIDENCE/recovery.CONVERSATION_PAGES
        prior = matrix.EVIDENCE/recovery.INPUT_PAGES
        events = recovery.with_conversation_pages()
        self.assertEqual(events.encode(), (root/'matrix.csv').read_bytes())
        self.assertTrue(events.encode().startswith((prior/'matrix.csv').read_bytes()))
        current = matrix.join(observations=events, **self.inputs)
        self.assertEqual(current.encode(), (root/'sdk.csv').read_bytes())
        report = matrix.summary(current)
        self.assertEqual((report['observations'], report['with_observations'],
                          report['beta_observations'], report['single_attempt_only']), (4514, 840, 612, 120))
        changed = set()
        for old, new in zip(rows((prior/'sdk.csv').read_text()), rows(current), strict=True):
            if old == new:
                continue
            self.assertEqual((new['method'], new['target']), ('GET', recovery.APPEND))
            self.assertEqual(new['sources'], 'offline_sdk offline_variant')
            self.assertEqual(new['observed_access'], 'sdk_get')
            self.assertTrue({'400/invalid_request', '200/empty', '200/repeated_item', 'disconnect'}
                            <= set(new['outcomes'].split()))
            changed.add(new['sdk'])
        self.assertEqual(changed, set(self.inputs['versions']))

    def test_checked_multipart_preserves_history_and_only_adds_two_routes(self):
        root = matrix.EVIDENCE/recovery.MULTIPART_HELPERS
        prior = matrix.EVIDENCE/recovery.CONVERSATION_PAGES
        current = matrix.join(observations=recovery.with_multipart_helpers(), **self.inputs)
        self.assertEqual(current.encode(), (root/'sdk.csv').read_bytes())
        self.assertTrue((root/'matrix.csv').read_bytes().startswith((prior/'matrix.csv').read_bytes()))
        report = matrix.summary(current)
        self.assertEqual((report['observations'], report['with_observations'],
                          report['beta_observations'], report['single_attempt_only']), (4574, 840, 612, 120))
        changed = set()
        for old, new in zip(rows((prior/'sdk.csv').read_text()), rows(current), strict=True):
            if old == new:
                continue
            self.assertEqual(new['method'], 'POST')
            self.assertEqual(int(new['observations'])-int(old['observations']),
                             3 if new['sdk'].startswith('node-') else 6)
            self.assertIn(recovery.MULTIPART_HELPERS, new['evidence'].split())
            self.assertTrue({'409/stored_write_outcome_unknown', 'disconnect', '200/same_id'}
                            <= set(new['outcomes'].split()))
            changed.add((new['target'], new['sdk']))
        self.assertEqual(changed, {(route, sdk) for sdk in self.inputs['versions']
                                   for route in ('/v1/files', '/v1/uploads/{upload_id}/parts')})

    def test_upload_flow_only_extends_the_four_upload_operations(self):
        root = matrix.EVIDENCE/recovery.UPLOAD_SESSION
        prior = matrix.EVIDENCE/recovery.MULTIPART_HELPERS
        current = matrix.join(observations=recovery.with_upload_sessions(), **self.inputs)
        self.assertEqual(current.encode(), (root/'sdk.csv').read_bytes())
        self.assertTrue((root/'matrix.csv').read_bytes().startswith((prior/'matrix.csv').read_bytes()))
        report = matrix.summary(current)
        self.assertEqual((report['observations'], report['with_observations'],
                          report['beta_observations'], report['single_attempt_only']), (4674, 840, 612, 120))
        changes = {'/v1/uploads': 6, '/v1/uploads/{upload_id}/parts': 2,
                   '/v1/uploads/{upload_id}/cancel': 1, '/v1/uploads/{upload_id}/complete': 1}
        changed = set()
        for old, new in zip(rows((prior/'sdk.csv').read_text()), rows(current), strict=True):
            if old == new:
                continue
            self.assertEqual(new['method'], 'POST')
            self.assertIn(new['target'], changes)
            count = changes[new['target']] * (1 if new['sdk'].startswith('node-') else 2)
            self.assertEqual(int(new['observations'])-int(old['observations']),count)
            self.assertEqual(new['single_attempt_only'], old['single_attempt_only'])
            self.assertIn(recovery.UPLOAD_SESSION, new['evidence'].split())
            changed.add((new['target'],new['sdk']))
        self.assertEqual(changed, {(route,sdk) for sdk in self.inputs['versions'] for route in changes})

    def test_file_content_only_adds_the_six_content_rows(self):
        root = matrix.EVIDENCE/recovery.FILE_CONTENT
        prior = matrix.EVIDENCE/recovery.UPLOAD_SESSION
        current = matrix.join(observations=recovery.with_file_content(), **self.inputs)
        self.assertEqual(current.encode(), (root/'sdk.csv').read_bytes())
        self.assertTrue((root/'matrix.csv').read_bytes().startswith((prior/'matrix.csv').read_bytes()))
        report = matrix.summary(current)
        self.assertEqual((report['observations'], report['with_observations'],
                          report['beta_observations'], report['single_attempt_only']), (4724, 846, 612, 120))
        changed = set()
        for old, new in zip(rows((prior/'sdk.csv').read_text()), rows(current), strict=True):
            if old == new:
                continue
            self.assertEqual((new['method'],new['target']), ('GET','/v1/files/{file_id}/content'))
            self.assertEqual(old['observations'], '0')
            self.assertEqual(int(new['observations']), 5 if new['sdk'].startswith('node-') else 10)
            self.assertEqual(new['evidence'], recovery.FILE_CONTENT)
            self.assertEqual(new['sources'], 'native_tls_fixture')
            self.assertEqual(set(new['outcomes'].split()),
                             {'200/verified','200/digest_mismatch','404/object_not_found'})
            changed.add(new['sdk'])
        self.assertEqual(changed,set(self.inputs['versions']))

    def test_full_replay_only_adds_checked_gets_for_the_two_routes(self):
        root = matrix.EVIDENCE/recovery.TOOL_REPLAY
        prior = matrix.EVIDENCE/recovery.FILE_CONTENT
        current = matrix.build()
        self.assertEqual(current.encode(), (root/'sdk.csv').read_bytes())
        self.assertTrue((root/'matrix.csv').read_bytes().startswith((prior/'matrix.csv').read_bytes()))
        report = matrix.summary(current)
        self.assertEqual((report['observations'], report['with_observations'],
                          report['beta_observations'], report['single_attempt_only']), (4884, 846, 692, 120))
        changed = set()
        route = '/v1/responses/{response_id}'
        for old, new in zip(rows((prior/'sdk.csv').read_text()), rows(current), strict=True):
            if old == new:
                continue
            self.assertEqual(new['method'], 'GET')
            beta = new['target'].endswith(matrix.BETA)
            self.assertEqual(new['target'], route + (matrix.BETA if beta else ''))
            self.assertEqual(int(new['observations']) - int(old['observations']),
                             8 if new['sdk'].startswith('node-') else 16)
            self.assertIn(recovery.TOOL_REPLAY, new['evidence'].split())
            self.assertIn('replay_async', new['operations'].split())
            self.assertEqual('replay_sync' in new['operations'].split(), new['sdk'].startswith('python-'))
            changed.add((new['sdk'], beta))
        self.assertEqual(changed, {(sdk, beta) for sdk in self.inputs['versions'] for beta in (False, True)})

    def test_replay_must_use_one_full_get_without_changing_the_observed_cursor(self):
        original = recovery.bound_record(matrix.EVIDENCE, recovery.TOOL_REPLAY, 'indexed.json.gz')
        for damage in ('missing','cursor','write','suffix','retry','target','beta','access','call','result'):
            data = deepcopy(original)
            trace = data['python-2.8.1']['sync']
            prior, after, calls = trace['invalid-call-beta']
            if damage == 'missing':
                trace.pop('file-same-missing-ordinary')
            elif damage == 'cursor':
                after[3] -= 1
            elif damage == 'write':
                calls[0][0] = 'POST'
            elif damage == 'suffix':
                calls[0][2]['starting_after'] = '0'
            elif damage == 'retry':
                calls[0][3] = '1'
            elif damage == 'target':
                calls[0][1] += '_other'
            elif damage == 'beta':
                calls[0][2].pop('beta')
            elif damage == 'access':
                calls[0][4] = 'resource'
            elif damage == 'call':
                calls.append(calls[0])
            else:
                after[1] = prior[1]
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                list(recovery.tool_replay_rows(matrix.EVIDENCE, data))

    def test_verified_file_binds_expected_source_and_owner(self):
        original = recovery.bound_record(matrix.EVIDENCE, recovery.FILE_CONTENT, 'tls.json')
        for damage in ('index','retry','digest','extra','wrong','owner','cleanup','missing','length'):
            clients = deepcopy(original)
            call = clients['calls']['python-2.8.1-async']
            if damage == 'index':
                call['events'][0][1] = call['events'][1][1]
            elif damage == 'retry':
                call['events'][1][3] = '1'
            elif damage == 'digest':
                call['results'][0][1] = call['results'][1][1]
            elif damage == 'extra':
                call['events'].append(call['events'][1])
            elif damage == 'wrong':
                call['results'][3][1] = call['results'][0][1]
            elif damage == 'owner':
                call['events'][4][-1] = 200
            elif damage == 'cleanup':
                clients['ports_free'] = False
            elif damage == 'missing':
                clients['stored'].pop()
            else:
                clients['files']['empty']['bytes'] = 1
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                list(recovery.file_content_rows(matrix.EVIDENCE, clients))

    def test_upload_lost_confirmations_and_assembly_are_bound(self):
        original = recovery.bound_record(matrix.EVIDENCE, recovery.UPLOAD_SESSION, 'tls.json')
        for damage in ('key','id','duplicate','parent','missing_drop','completion','terminal',
                       'reorder','download','owner','extra_file','cleanup','receipts','retry'):
            clients = deepcopy(original)
            call = clients['calls']['node-7.47.0-node']
            events = call['events']
            if damage == 'key':
                events[5][1] = events[3][1]
            elif damage == 'id':
                events[5][4] = events[0][4]
            elif damage == 'duplicate':
                events.append(events[4])
            elif damage == 'parent':
                events[6][0] = events[1][0]
            elif damage == 'missing_drop':
                events[8][7] = False
            elif damage == 'completion':
                events[9][6] = None
            elif damage == 'terminal':
                events[2][5] = 'pending'
            elif damage == 'reorder':
                clients['sessions'][events[4][4]]['parts'].reverse()
            elif damage == 'download':
                call['download'] = ''
            elif damage == 'owner':
                call['other'] = [200,events[4][4]]
            elif damage == 'extra_file':
                clients['files'].append(events[9][6])
            elif damage == 'cleanup':
                clients['closed'] = False
            elif damage == 'receipts':
                clients['receipts'] -= 1
            else:
                events[4][2] = '1'
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                list(recovery.upload_session_rows(matrix.EVIDENCE, clients))

    def test_multipart_requires_the_same_key_id_parent_and_single_commit(self):
        original = recovery.bound_record(matrix.EVIDENCE, recovery.MULTIPART_HELPERS, 'tls.json')
        for damage in ('duplicate', 'selector', 'key', 'parent', 'id', 'retry', 'stored',
                       'receipts', 'cleanup', 'missing', 'fixture'):
            clients = deepcopy(original)
            call = clients['calls']['python-2.8.1-async']
            events = call['events']
            if damage == 'duplicate':
                events.append(events[1])
            elif damage == 'selector':
                events[2][1] = events[1][1]
            elif damage == 'key':
                events[2][2] = events[0][2]
            elif damage == 'parent':
                events[5][1] = clients['calls']['node-6.34.0-node']['events'][5][1]
            elif damage == 'id':
                events[5][5] = events[1][5]
            elif damage == 'retry':
                events[4][3] = '1'
            elif damage == 'stored':
                clients['sessions'][call['upload']]['parts'].append(events[4][5])
            elif damage == 'receipts':
                clients['receipts'] += 1
            elif damage == 'cleanup':
                clients['ports_free'] = False
            elif damage == 'missing':
                events[0][-1] = 'true'
            else:
                clients['host'] = 'unverified'
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                list(recovery.multipart_rows(matrix.EVIDENCE, clients))

    def test_conversation_cannot_lose_progress_errors_or_history(self):
        original = recovery.bound_record(matrix.EVIDENCE, recovery.CONVERSATION_PAGES, 'observed.json.gz')
        for damage in ('restart', 'extra_get', 'missing', 'wrong_item', 'cursor_param', 'empty', 'mixed'):
            clients = deepcopy(original)
            data = clients['python-3.55.1']['async_']
            retry = data['workload/explicit']['trace']
            if damage == 'restart':
                retry[0][2].pop(0)
            elif damage == 'extra_get':
                data['workload/removed']['trace'] *= 2
            elif damage == 'missing':
                data.pop('key/reattached')
            elif damage == 'wrong_item':
                data['key/captured']['outcome']['data'][3]['input'] = 'changed'
            elif damage == 'cursor_param':
                data['workload/removed']['outcome'][-1] = 'limit'
            elif damage == 'empty':
                data['key/removed']['outcome'] = data['key/empty']['outcome']
            else:
                data['key/mixed']['outcome'] = data['key/appended']['outcome']
            with self.subTest(damage=damage), self.assertRaises(ValueError):
                list(recovery.conversation_page_rows(matrix.EVIDENCE, clients))

    def test_query_and_source_remain_explicit(self):
        for sdk in self.inputs['versions']:
            beta = rows(matrix.select(self.sdk, path='/responses?beta=true', method='POST', sdk=sdk))
            self.assertEqual(len(beta), 1)
            record = beta[0]
            self.assertEqual(record['sources'], 'offline_variant')
            self.assertEqual(record['source_headers'], 'Idempotency-Key X-Stainless-Retry-Count')
            access = 'resource' if record['sdk_access'] == 'resource' else 'resource_query sdk_post'
            self.assertEqual(record['observed_access'], access)
            ordinary = rows(matrix.select(self.sdk, path='/v1/responses', method='POST', sdk=sdk))
            self.assertEqual(len(ordinary), 1)
            self.assertNotEqual(record['observations'], ordinary[0]['observations'])
            self.assertNotIn('beta', ordinary[0]['target'])
            self.assertEqual(rows(matrix.select(self.sdk, path='/responses?beta=false', sdk=sdk)), [])
        get = '/v1/responses/{response_id}?beta=true'
        self.assertEqual(len(rows(recovery.select(self.events, method='GET', path=get,
                                                  operation='resume_async'))), 60)
        self.assertEqual(len(rows(recovery.select(self.events, method='DELETE', path=get))), 10)
        self.assertEqual(len(rows(recovery.select(self.events, access='sdk_get'))), 10)

    def test_single_attempts_are_not_counted_as_receipt_lookups(self):
        selected = rows(matrix.select(self.sdk, single_attempt_only=True))
        self.assertEqual(len(selected), 120)
        self.assertTrue(all(r['sources'] == 'offline_variant' and
                            all(k.startswith('single_write_') for k in r['operations'].split())
                            for r in selected))
        for sdk in ('python-2.8.1', 'python-2.33.0', 'node-6.34.0'):
            row, = rows(matrix.select(self.sdk, sdk=sdk, path='/evals/{eval_id}/runs/{run_id}/cancel'))
            self.assertEqual((row['sdk_access'], row['observed_access']), ('legacy_cancel', 'sdk_post'))
        self.assertFalse(matrix.summary(self.sdk)['declared_non_get_without_observations'])

    def test_single_post_rejects_path_alias_retry_and_mismatched_payload(self):
        original = recovery.bound_record(matrix.EVIDENCE, recovery.BETA_RECOVERY, 'results.json.gz')['post']
        for action, field, value in [('evals', 1, '/gateway/v1/evals/eval_a/runs/run_a'),
                                     ('batch', 2, '1'), ('vector', 3, None),
                                     ('transcriptions', 5, {}), ('complete', 5, {'part_ids': ['part_b']})]:
            clients = deepcopy(original)
            row = next(r for r in clients['node-6.34.0']['async_'] if r[0] == action)
            row[4][0][field] = value
            with self.assertRaises(ValueError):
                list(recovery.single_post_rows(matrix.EVIDENCE, clients))

    def test_no_unmatched_or_missing_controls(self):
        path = '/v1/responses?beta=true'
        with self.assertRaises(ValueError):
            matrix.join(observations=recovery.with_batch_receipts(), **self.inputs)
        for altered in (path+'&beta=true', path+'#suffix', '/v1/responses?beta=1'):
            with self.assertRaises(ValueError):
                matrix.join(observations=self.events.replace(path, altered, 1), **self.inputs)
        for key in ('observations', 'business'):
            values = dict(self.inputs, observations=self.events)
            with self.assertRaises(ValueError):
                matrix.join(**dict(values, **{key: values[key].replace('node-6.34.0', 'unknown', 1)}))
        original = self.inputs['business']
        with self.assertRaises(ValueError):
            matrix.join(observations=self.events, **dict(self.inputs, business=original+original.splitlines()[1]))
        with self.assertRaises(ValueError):
            matrix.join(observations=self.events, **dict(self.inputs, business=original.rsplit('\n', 2)[0]))
        declared = self.inputs['declared'].copy()
        del declared['POST', path]
        with self.assertRaises(ValueError):
            matrix.join(observations=self.events, **dict(self.inputs, declared=declared))

    def test_wrong_wire_parameters_never_publish(self):
        for name, field, change in [
                ('recover', 0, lambda _: 'GET'), ('recover', 1, lambda p: p.partition('?')[0]),
                ('project', 1, lambda p: p+'&beta=true'), ('items', 1, lambda p: p+'&q=x'),
                ('next', 1, lambda p: p.replace('after=', 'before=')),
                ('resume-zero', 1, lambda p: p.replace('after=0', 'after=1')),
                ('resume', 1, lambda p: p+'&starting_after=0'),
                ('resume-project', 1, lambda p: p.replace('include', 'x')),
                ('resume-multi', 3, lambda _: None), ('stream', 2, lambda _: '1'),
                ('cancel', 4, lambda _: 'original'), ('cancel', 5, lambda _: {}),
                ('stream', 5, lambda b: dict(b, q4t_replay_only=1)),
                ('create', 5, lambda b: dict(b, q4t_replay_only=True)),
                ('delete', 1, lambda p: p.replace('resp_', 'resp_other'))]:
            with self.subTest(name=name, field=field):
                data = deepcopy(self.traces)
                attempt = next(r for r in data['node-7.47.0']['async_'] if r[0] == name)[3][0]
                attempt[field] = change(attempt[field])
                with self.assertRaises(ValueError):
                    list(recovery.beta_rows(matrix.EVIDENCE, data))

    def test_no_extra_attempt_or_false_terminal(self):
        for change in ('retry', 'accepted', 'missing', 'mode', 'access'):
            data = deepcopy(self.traces)
            client = data['python-2.8.1']
            row = next(r for r in client['sync'] if r[0] == 'resume-foreign')
            if change == 'retry':
                row[3] *= 2
            elif change == 'accepted':
                row[2] = 'completed'
            elif change == 'mode':
                del client['async_']
            elif change == 'access':
                row[1] = 'resource'
            else:
                client['sync'].pop()
            with self.assertRaises(ValueError):
                list(recovery.beta_rows(matrix.EVIDENCE, data))
