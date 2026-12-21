"""Contract checks for the SDK recovery index. No live requests."""
from collections import Counter
from copy import deepcopy
import csv
import gzip
import json
import io
import unittest

from tools.serve_audit import stored_write_matrix as matrix

PYTHON = 'python-3.55.1'
NODE = 'node-7.47.0'


def request(data, name, key='requests'):
    return next(r for r in data[key] if r['name'] == name)


class RetainedTerminalReads(unittest.TestCase):
    def test_retain_beta_deletion_and_every_prior_observation(self):
        old = (matrix.EVIDENCE/matrix.beta_delete.TABLE/'matrix.csv').read_text()
        current = matrix.with_recorded_terminals()
        self.assertEqual(matrix.CURRENT_TABLE, matrix.recorded.TABLE)
        self.assertTrue(current.startswith(old))
        self.assertEqual(len(current[len(old):].splitlines()), 130)
        self.assertEqual(current, (matrix.EVIDENCE/matrix.CURRENT_TABLE/'matrix.csv').read_text())


class ConversationItemReads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = matrix.bound_record(matrix.EVIDENCE, matrix.ITEM_READS, 'observed.json.gz')

    def test_only_one_get_to_the_saved_target(self):
        rows = list(matrix.conversation_item_rows(matrix.EVIDENCE, self.items))
        self.assertEqual(len(rows), 324)
        self.assertEqual(len(set(rows)), len(rows))
        self.assertTrue(all(r[:2] == ('GET', matrix.ITEM) and r[8:10] == (1, '0') for r in rows))
        for key, count in [('disconnect', 18), ('200/item', 54), ('401/unauthorized', 18),
                           ('206/partial', 18), ('200/wrong-id', 18), ('200/projection', 18)]:
            self.assertEqual(sum(row[-2] == key for row in rows), count)

    def test_reject_changed_target_retry_and_identity(self):
        for change in ('target', 'retry', 'refresh', 'missing', 'item'):
            data = deepcopy(self.items)
            entry = data[NODE]['node']
            trace = entry['workload/401']['trace']
            if change == 'target':
                trace[0][1] += 'a'
            elif change == 'retry':
                trace[0][3] = '1'
            elif change == 'refresh':
                trace.append(trace[0])
            elif change == 'missing':
                del data[PYTHON]['async_']['key/lost']
            else:
                entry['key/captured']['outcome']['id'] = 'other'
            with self.subTest(change=change), self.assertRaises(ValueError):
                list(matrix.conversation_item_rows(matrix.EVIDENCE, data))


class StoredWriteMatrix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = matrix.inputs(matrix.EVIDENCE)
        cls.table = matrix.build()

    def reject(self, mutate):
        data = deepcopy(self.source)
        mutate(data)
        with self.assertRaises(ValueError):
            list(matrix.rows(**data))

    def select(self, **filters):
        return list(csv.DictReader(io.StringIO(matrix.select(self.table, **filters))))

    def test_complete_index_keeps_published_prefix(self):
        published = matrix.EVIDENCE/matrix.DIRECTORY/'matrix.csv'
        self.assertEqual(self.table.encode(), published.read_bytes())
        self.assertEqual(self.table, matrix.select(self.table))
        self.assertTrue(self.table.startswith(matrix.previous.build()))
        rows = self.select()
        key = ('path', 'sdk', 'operation', 'format', 'case')
        self.assertEqual(len(rows), 938)
        self.assertEqual(len({tuple(r[k] for k in key) for r in rows}), len(rows))
        self.assertEqual(Counter(r['evidence'] for r in rows[358:]),
                         {matrix.WRITES: 400, matrix.METADATA: 70,
                          matrix.CREATION: 60, matrix.DIRECTORY: 50})

    def test_sdk_modes_and_source_labels(self):
        rows = self.select()[358:]
        for sdk in self.source['versions']:
            modes = ['async', 'sync'] if sdk.startswith('python-') else ['async']
            for mode in modes:
                group = [r for r in rows if r['sdk'] == sdk and r['operation'].endswith('_'+mode)]
                self.assertEqual(Counter(r['source'] for r in group),
                                 {'offline_sdk': 31, 'offline_variant': 27})
                self.assertEqual(Counter(r['sdk_access'] for r in group),
                                 {'sdk_post': 47, 'resource': 11})
                self.assertEqual(sum(r['format'] == 'sse' for r in group), 3)
                for row in group:
                    self.assertEqual(row['http_attempts'], '1')
                    self.assertEqual(row['retry_counts'], '' if row['evidence'] == matrix.CREATION else '0')

    def test_exact_combined_filters(self):
        errors = self.select(error_code=matrix.STALE)
        self.assertEqual(Counter(r['method'] for r in errors), {'GET': 10, 'POST': 10})
        match = self.select(sdk=NODE, path=matrix.DETAIL, operation='retrieve_async',
                            error_code=matrix.STALE)
        self.assertEqual([r['case'] for r in match], ['stale_first_detail'])
        self.assertEqual(len(self.select(path=matrix.APPEND)), 160)
        self.assertEqual(self.select(sdk='node'), [])
        self.assertEqual(self.select(error_code='history_changed'), [])
        self.assertEqual(self.select(path=matrix.CHAT+'/'), [])
        self.assertEqual(self.select(sdk=NODE, operation='lookup_sync'), [])

    def test_delete_matrix_preserves_history_and_trace_provenance(self):
        table = matrix.with_deletes()
        self.assertTrue(table.startswith(self.table))
        self.assertEqual(table.encode(), (matrix.EVIDENCE/matrix.CONVERSATION_DELETE/'matrix.csv').read_bytes())
        rows = list(csv.DictReader(io.StringIO(table)))[938:]
        self.assertEqual(len(rows), 60)
        self.assertEqual(sum(int(r['http_attempts']) for r in rows), 90)
        self.assertEqual(Counter(r['path'] for r in rows),
                         {matrix.DETAIL: 20, matrix.CONVERSATION: 20, matrix.ITEM: 20})
        for row in rows:
            self.assertEqual(row['method'], 'DELETE')
            self.assertEqual(row['source'], 'offline_sdk')
            self.assertEqual(row['evidence'], matrix.CHAT_DELETE if row['path'] == matrix.DETAIL
                             else matrix.CONVERSATION_DELETE)
            self.assertEqual(row['retry_counts'], '0 1' if row['case'] == 'lost' else '0')
        selected = matrix.select(table, sdk=NODE, path=matrix.ITEM, operation='delete_async',
                                 error_code='stored_write_outcome_unknown')
        self.assertEqual([r['case'] for r in csv.DictReader(io.StringIO(selected))], ['lost', 'conflict'])

    def test_delete_matrix_rejects_wrong_mode_version_route_and_extra_retry(self):
        methods = {(p, NODE): 'resource' for p in (matrix.DETAIL, matrix.CONVERSATION, matrix.ITEM)}
        def one(stage):
            return {NODE: matrix.bound_record(matrix.EVIDENCE, stage, 'sdk.json')[NODE]}
        chat = one(matrix.CHAT_DELETE)
        original = one(matrix.CONVERSATION_DELETE)
        for mutate in (lambda x: x.update(version='6.34.0'),
                       lambda x: x['reports'].pop('conversation-async'),
                       lambda x: x['reports']['item-async']['conflict'].append('1'),
                       lambda x: x['reports']['conversation-async'].update(lost=['0', '0'])):
            data = deepcopy(original)
            mutate(data[NODE])
            with self.assertRaises(ValueError):
                list(matrix.delete_rows([NODE], methods, chat, data))
        methods[(matrix.ITEM, NODE)] = 'generic'
        with self.assertRaises(ValueError):
            list(matrix.delete_rows([NODE], methods, chat, original))

    def test_missing_sdk_and_retried_calls(self):
        self.reject(lambda d: d['readers'].pop(NODE))
        self.reject(lambda d: d['readers'][PYTHON].pop('async'))
        self.reject(lambda d: d['writes'][PYTHON].pop('sync'))
        self.reject(lambda d: d['readers'][PYTHON]['async'].pop())
        self.reject(lambda d: d['readers'][NODE]['async'].append(['detail-b', 200, '1']))
        self.reject(lambda d: d['writes'][NODE]['node'][0].__setitem__(2, 2))
        self.reject(lambda d: d['guarded']['after-metadata-'+PYTHON]['cases']['async'].pop())

    def test_original_receipt_requires_key_and_owned_route(self):
        def lookup(d):
            return next(r for r in d['original']['requests'] if r['name'].endswith('-lookup'))
        for change in ({'stored': None}, {'method': 'GET'}, {'body': '{}'},
                       {'path': matrix.ROOT+'/../items'}, {'path': matrix.CHAT+'/other/messages'}):
            with self.subTest(change=change):
                self.reject(lambda d: lookup(d).update(change))

    def test_metadata_condition_and_explicit_nonretry(self):
        for name, change in [('edit-a', {'keyed': False}), ('lookup-a', {'path': matrix.CHAT}),
                             ('stale-lookup', {'tenant': 'other'}), ('stale-lookup', {'retry': []}),
                             ('detail-a', {'history': ['1'*32]})]:
            with self.subTest(name=name, change=change):
                self.reject(lambda d: request(d, name, 'guard_requests').update(change))
        self.reject(lambda d: d['guard_wire'].update({'stale-lookup.request': '{}'}))

    def test_history_binding_before_first_read(self):
        self.reject(lambda d: d['clients'][NODE]['history'].update({'create-c': '0'*32}))
        self.reject(lambda d: d['readers'][PYTHON]['history'].pop('lookup-c'))
        for name, change in [('create-b', {'history': []}), ('create-a', {'history': ['a'*32, 'b'*32]}),
                             ('lookup-c', {'keyed': 'a'}), ('detail-b', {'tenant': 'other'}),
                             ('stale-first-detail', {'retry': []}), ('stale-first-detail', {'method': 'POST'}),
                             ('messages-c', {'path': matrix.CHAT})]:
            with self.subTest(name=name):
                self.reject(lambda d: request(d, name).update(change))

    def test_history_wire_content_and_terminal(self):
        def corrupt(data, name, before, after):
            key = name+'.wire'
            self.assertIn(before, data['wire'][key])
            data['wire'][key] = data['wire'][key].replace(before, after, 1)
        for name, before, after in [('lookup-a', '42', '41'), ('messages-b', 'user', 'tool'),
                                    ('create-c', '[DONE]', '[FAIL]'), ('lookup-c', 'thor', 'test'),
                                    ('create-d', 'completion_tokens', 'completion_tokeNs')]:
            with self.subTest(name=name):
                self.reject(lambda d: corrupt(d, name, before, after))


class ApplicationWrites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        evidence = matrix.EVIDENCE
        output = evidence/matrix.COMPLETE_WRITES
        cls.observed = json.loads(gzip.decompress((output/'agents.json.gz').read_bytes()))
        cls.table = matrix.with_applications(observed=cls.observed)
        raw = (evidence/matrix.WORKSPACE/'tls.json.gz').read_bytes()
        cls.tls = json.loads(gzip.decompress(raw))
        cls.workspace_table = matrix.with_workspaces(observed=cls.tls)
        current = evidence/matrix.REGISTRIES
        cls.registry = dict(
            routes=json.loads((current/'routes.json').read_bytes()),
            observation=json.loads(gzip.decompress((current/'observation.json.gz').read_bytes())),
            clients=json.loads(gzip.decompress((current/'clients.json.gz').read_bytes())))
        cls.complete = matrix.with_registries(observed=cls.registry)
        cls.warm = json.loads((evidence/matrix.PREWARM/'issued-six-sdk-wire.json').read_bytes())
        cls.session = matrix.bound_record(
            evidence, matrix.AGENTS, 'observation.json.gz')['after']['business']['session']
        with (evidence/matrix.METHODS).open(newline='') as source:
            cls.methods = {('/v1'+r['path'], r['sdk']): r['sdk_access']
                           for r in csv.DictReader(source) if r['method'] == 'POST'}

    def test_published_agent_and_task_rows_are_retained(self):
        prefix = (matrix.EVIDENCE/matrix.CONVERSATION_DELETE/'matrix.csv').read_bytes()
        self.assertTrue(self.table.encode().startswith(prefix))
        self.assertEqual((matrix.EVIDENCE/matrix.COMPLETE_WRITES/'matrix.csv').read_bytes(),
                         self.table.encode())
        rows = list(csv.DictReader(io.StringIO(self.table)))
        self.assertEqual(len(rows), 1140)
        self.assertEqual(Counter(r['source'] for r in rows[998:]),
                         dict(offline_sdk=120, cpu_tls_sdk=12, offline_variant=10))

    def test_published_workspace_writes_are_retained(self):
        full = self.workspace_table
        self.assertTrue(full.startswith(self.table))
        output = matrix.EVIDENCE/matrix.WORKSPACE/'matrix.csv'
        self.assertEqual(output.read_bytes(), full.encode())
        rows = list(csv.DictReader(io.StringIO(full)))
        self.assertEqual(len(rows), 1180)
        self.assertEqual(Counter(r['method'] for r in rows[1140:]), {'DELETE': 20, 'POST': 20})
        self.assertEqual(Counter(r['case'] for r in rows[1140:]),
                         {'lost_reply': 10, 'lost_before_dispatch': 30})
        self.assertTrue(all(r['source'] == 'cpu_tls_sdk' and r['retry_counts'] == '0 1'
                            for r in rows[1140:]))

    def test_published_application_writes_are_retained(self):
        self.assertTrue(self.complete.startswith(self.workspace_table))
        self.assertEqual((matrix.EVIDENCE/matrix.REGISTRIES/'matrix.csv').read_bytes(),
                         self.complete.encode())
        rows = list(csv.DictReader(io.StringIO(self.complete)))
        self.assertEqual(len(rows), 1580)
        self.assertEqual(Counter(r['sdk_access'] for r in rows[1180:]),
                         {'sdk_post':300, 'sdk_delete':100})
        self.assertTrue(all(r['source']=='offline_sdk' and r['outcome']=='409/'+matrix.UNKNOWN
                            for r in rows[1180:]))
        self.assertEqual(len({(r['method'], r['path'], r['sdk']) for r in rows
                              if r['method'] != 'GET'}), 63*6)

    def test_method_source_and_lookup_errors_are_separate(self):
        def rows(**kwargs):
            return list(csv.DictReader(io.StringIO(matrix.select(self.table, **kwargs))))
        self.assertEqual(len(rows(method='DELETE')), 60)
        self.assertEqual(len(rows(method='GET')), 50)
        self.assertFalse(rows(method='GET', path=matrix.EVENTS))
        tls = rows(method='POST', source='cpu_tls_sdk')
        self.assertEqual(len(tls), 12)
        self.assertTrue(all(r['path']=='/v1/batches' and not r['retry_counts'] for r in tls))
        self.assertEqual(len(rows(path=matrix.RUNS, error_code='stored_result_unavailable')), 10)
        self.assertEqual(len(rows(path=matrix.EVENTS, error_code=matrix.UNKNOWN)), 20)
        self.assertEqual({r['sdk_access'] for r in rows(path=matrix.EVENTS, sdk='node-6.34.0')},
                         {'sdk_post'})
        self.assertEqual({r['sdk_access'] for r in rows(path=matrix.EVENTS, sdk=NODE)}, {'resource'})

    def test_reject_agent_retargeting_changed_body_and_lost_key(self):
        def reject(mutation):
            observations = deepcopy(self.observed)
            mutation(observations[PYTHON])
            with self.assertRaises(ValueError):
                list(matrix.agent_rows(list(observations), self.methods, observations,
                                       self.warm, self.session))
        reject(lambda r: r['reports'].pop('sync'))
        reject(lambda r: r.update(access='generic'))
        reject(lambda r: r['reports']['async'].pop('cancel'))
        reject(lambda r: r['reports']['async']['tool'].update(outcome='200/ok'))
        reject(lambda r: r['reports']['sync']['update']['attempts'].append({}))
        for change in (dict(key=None), dict(body_sha256='a'*64), dict(path='/v1/other'),
                       dict(count='0')):
            reject(lambda r: r['reports']['sync']['tool']['attempts'][1].update(change))

    def test_reject_unbound_task_receipts(self):
        def read(stage, path):
            return matrix.bound_record(matrix.EVIDENCE, stage, path)
        data = dict(versions=matrix.sdk_index(matrix.EVIDENCE),
                    batches=read(matrix.BATCH, 'clients.json.gz'),
                    evals=read(matrix.EVAL, 'recovered.json'),
                    requests=read(matrix.EVAL, 'observation.json.gz')['after']['business']['requests'],
                    wire=read(matrix.EVAL, 'wire.json.gz'))
        for change in (lambda d: d['batches']['lookup'][NODE].update(batch='other'),
                       lambda d: d['batches']['lookup'][PYTHON].update(calls=3),
                       lambda d: d['evals'][PYTHON]['results']['edit-lookup'].pop(),
                       lambda d: request(d, 'foreign-lookup').update(tenant='alpha'),
                       lambda d: request(d, 'deleted').update(should_retry=None),
                       lambda d: request(d, 'run-final').update(path=matrix.EVALS),
                       lambda d: d['wire'].update({'run-lookup.request': '{}'})):
            edited = deepcopy(data)
            change(edited)
            with self.assertRaises(ValueError):
                list(matrix.task_rows(**edited))


    def test_workspace_rejects_lost_or_retargeted_receipts(self):
        def mutate(fn):
            data = deepcopy(self.tls)
            profile = data['clients'][PYTHON]['reports']['sync']
            fn(profile, data['control'])
            with self.assertRaises(ValueError):
                matrix.with_workspaces(observed=data)

        mutate(lambda r, c: r.pop('artifact'))
        mutate(lambda r, c: r['artifact']['attempts'][0].update(status=200))
        mutate(lambda r, c: r['session']['attempts'][1].update(stop=[]))
        mutate(lambda r, c: r['file']['attempts'][1].update(count='0'))
        mutate(lambda r, c: r['file']['attempts'][1].update(sha256='0'*64))
        mutate(lambda r, c: r['prewarm']['attempts'][1].update(key='new'))
        mutate(lambda r, c: r['prewarm']['attempts'][1].update(result='other'))
        mutate(lambda r, c: c['paths'].update(session='other'))
        mutate(lambda r, c: c['bodies']['file'].update(path='/workspace/other'))

        def duplicate(_profile, control):
            listing, = [row for row in control['checks'] if row['path'].endswith('?limit=50')]
            page = json.loads(listing['wire'])
            page['data'].append(page['data'][0])
            listing['wire'] = json.dumps(page)
        mutate(duplicate)

    def test_reject_unverified_registry_attempts(self):
        def reject(fn):
            data = deepcopy(self.registry)
            probes = data['observation']['after']['business']
            fn(data['routes'], probes['requests'], data['clients'][PYTHON]['reports'])
            with self.assertRaises(ValueError):
                list(matrix.registry_rows(matrix.sdk_index(matrix.EVIDENCE), data['routes'],
                                          probes, data['clients']))
        reject(lambda r, p, c: r.pop())
        reject(lambda r, p, c: r[0].update(template='/v1/threads/{thread_id}/runs/{run_id}/cancel'))
        reject(lambda r, p, c: p[1].update(retry=[]))
        reject(lambda r, p, c: p[1].update(beta='agents=v1'))
        reject(lambda r, p, c: p[1].update(tenant='beta'))
        reject(lambda r, p, c: c['sync'][0][2].append('2'))
        reject(lambda r, p, c: c['async'][0].__setitem__(1, '/v1/threads'))
        reject(lambda r, p, c: c.pop('async'))


class RegistryResourceMethods(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = matrix.EVIDENCE/matrix.RESOURCES
        cls.observed = json.loads(gzip.decompress((directory/'resources.json.gz').read_bytes()))
        cls.table = matrix.with_resources(observed=cls.observed)
        cls.routes = matrix.bound_record(matrix.EVIDENCE, matrix.REGISTRIES, 'routes.json')
        with (matrix.EVIDENCE/matrix.METHODS).open(newline='') as source:
            cls.methods = {(r['method'], '/v1'+r['path'], r['sdk']): r['sdk_access']
                           for r in csv.DictReader(source)}

    def test_preserves_generic_calls_and_adds_only_available_methods(self):
        self.assertEqual((matrix.EVIDENCE/matrix.RESOURCES/'matrix.csv').read_bytes(),
                         self.table.encode())
        previous = matrix.EVIDENCE/matrix.REGISTRIES/'matrix.csv'
        self.assertTrue(self.table.encode().startswith(previous.read_bytes()))
        rows = list(csv.DictReader(io.StringIO(self.table)))[1580:]
        self.assertEqual(len(rows), 245)
        self.assertEqual(Counter(r['source'] for r in rows),
                         {'offline_variant': 185, 'offline_sdk': 60})
        self.assertEqual(Counter(r['sdk'] for r in rows),
                         {NODE: 36, 'node-6.34.0': 13, PYTHON: 72, 'python-3.42.1': 72,
                          'python-2.8.1': 26, 'python-2.33.0': 26})
        self.assertTrue(all(r['sdk_access'] == 'resource' and
                            self.methods[r['method'],r['path'],r['sdk']] == 'resource'
                            for r in rows))

    def test_filter_by_access_does_not_relabel_generic_calls(self):
        def count(path, access, sdk=None, method='POST', source=None):
            data = matrix.select(self.table, path=path, access=access, sdk=sdk,
                                 method=method, source=source, error_code=matrix.UNKNOWN)
            return len(list(csv.DictReader(io.StringIO(data))))
        self.assertEqual(count('/v1/agents', 'resource', NODE), 1)
        self.assertEqual(count('/v1/agents', 'sdk_post', NODE), 1)
        self.assertEqual(count('/v1/agents', 'resource', 'node-6.34.0'), 0)
        self.assertEqual(count('/v1/prompts', 'resource'), 0)
        self.assertEqual(count('/v1/prompts', 'sdk_post'), 10)
        self.assertEqual(count('/v1/threads', 'resource', source='offline_variant'), 10)
        self.assertEqual(count('/v1/threads', 'resource', source='offline_sdk'), 0)
        self.assertEqual(count('/v1/threads/{thread_id}', 'sdk_delete', method='DELETE'), 10)
        self.assertEqual(count('/v1/threads/{thread_id}', 'resource', method='DELETE'), 10)

    def test_reject_resource_retargeting_body_drift_or_additional_retries(self):
        def reject(mutate):
            data = deepcopy(self.observed)
            modes = data['clients'][NODE]['reports']
            first = modes['async'][0]
            mutate(modes, first, first['attempts'])
            with self.assertRaises(ValueError):
                list(matrix.resource_rows(matrix.sdk_index(matrix.EVIDENCE),
                                          self.methods, self.routes, data))
        reject(lambda modes, r, a: modes.update(sync=[]))
        reject(lambda modes, r, a: modes['async'].pop())
        reject(lambda modes, r, a: modes['async'].append(r))
        reject(lambda modes, r, a: r.update(resource='post'))
        reject(lambda modes, r, a: r.update(code='other'))
        reject(lambda modes, r, a: r.update(status=200))
        reject(lambda modes, r, a: a.append(a[-1]))
        reject(lambda modes, r, a: a[1].update(url='https://q4t.invalid/v1/threads'))
        reject(lambda modes, r, a: a[1].update(count=['0']))
        reject(lambda modes, r, a: a[1].update(beta=['agents=v1']))
        reject(lambda modes, r, a: a[1].update(body='{}'))
        reject(lambda modes, r, a: [attempt.update(body='{}') for attempt in a])
        reject(lambda modes, r, a: modes['async'][13]['attempts'][0].update(body='{}'))


class VectorWrites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        e = matrix.EVIDENCE
        raw = (e/matrix.VECTORS/'tls.json.gz').read_bytes()
        cls.observed = json.loads(gzip.decompress(raw))
        cls.table = matrix.with_vectors(observed=cls.observed)
        with (e/matrix.METHODS).open(newline='') as source:
            cls.methods = {(r['method'], '/v1'+r['path'], r['sdk']): r['sdk_access']
                           for r in csv.DictReader(source)}

    def test_published_vector_writes_are_retained(self):
        e = matrix.EVIDENCE
        self.assertTrue(self.table.encode().startswith((e/matrix.RESOURCES/'matrix.csv').read_bytes()))
        self.assertEqual((e/matrix.VECTORS/'matrix.csv').read_bytes(), self.table.encode())
        rows = list(csv.DictReader(io.StringIO(self.table)))
        self.assertEqual(len(rows), 1895)
        self.assertEqual(Counter(r['method'] for r in rows[1825:]), {'POST':50, 'DELETE':20})
        self.assertTrue(all(r['source']=='cpu_tls_sdk' and r['sdk_access']=='resource'
                            and r['retry_counts']=='0 1' and r['outcome']=='409/'+matrix.UNKNOWN
                            for r in rows[1825:]))

    def test_vector_retry_cannot_retarget_or_hide_a_failed_delete(self):
        def reject(mutate):
            data = deepcopy(self.observed)
            records = {r['name']:r for r in data['records']}
            modes = data['clients'][PYTHON]['reports']
            mutate(records, modes, modes['sync']['detach'])
            with self.assertRaises(ValueError):
                list(matrix.vector_rows(matrix.sdk_index(matrix.EVIDENCE), self.methods, data))
        reject(lambda r, m, a: r['isolated'].update(other=False))
        reject(lambda r, m, a: r['delayed-delete'].update(stop=[]))
        reject(lambda r, m, a: r['check-file'].update(wire=r['missing']['wire']))
        reject(lambda r, m, a: r['remove'].update(count=1))
        reject(lambda r, m, a: m.pop('async'))
        reject(lambda r, m, a: m['async'].pop('batch'))
        reject(lambda r, m, a: a.update(stop='true'))
        reject(lambda r, m, a: a.update(status=200))
        reject(lambda r, m, a: a['attempts'][1].update(count='0'))
        reject(lambda r, m, a: a['attempts'][1].update(path='/v1/vector_stores/other'))
        reject(lambda r, m, a: m['sync']['change']['attempts'][0].update(sha256='f'*64))


class FileResourceWrites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        e = matrix.EVIDENCE
        raw = (e/matrix.FILE_RESOURCES/'tls.json.gz').read_bytes()
        cls.observed = json.loads(gzip.decompress(raw))
        cls.table = matrix.with_file_resources(observed=cls.observed)
        with (e/matrix.METHODS).open(newline='') as source:
            cls.methods = {(r['method'], '/v1'+r['path'], r['sdk']): r['sdk_access']
                           for r in csv.DictReader(source)}

    def test_file_resource_rows(self):
        e = matrix.EVIDENCE
        self.assertTrue(self.table.encode().startswith((e/matrix.VECTORS/'matrix.csv').read_bytes()))
        self.assertEqual((e/matrix.FILE_RESOURCES/'matrix.csv').read_bytes(), self.table.encode())
        rows = list(csv.DictReader(io.StringIO(self.table)))
        self.assertEqual(len(rows), 1995)
        added = rows[1895:]
        self.assertEqual(Counter(r['method'] for r in added), {'POST':50, 'DELETE':50})
        self.assertEqual(Counter(r['format'] for r in added), {'json':74, 'multipart':26})
        self.assertEqual(Counter(r['sdk_access'] for r in added),
                         {'resource':90, 'sdk_post':6, 'sdk_delete':4})
        self.assertTrue(all(r['source']=='cpu_tls_sdk' and r['retry_counts']=='0 1'
                            and r['outcome']=='409/'+matrix.UNKNOWN for r in added))

    def test_reject_missing_attempts_retargeting_and_incorrect_write_results(self):
        def reject(mutate):
            data = deepcopy(self.observed)
            clients = data['sdk-a']['clients']
            reports = clients[PYTHON]['reports']['async']
            mutate(clients, reports, reports['remove_copy']['attempts'])
            with self.assertRaises(ValueError):
                list(matrix.file_resource_rows(matrix.sdk_index(matrix.EVIDENCE), self.methods, data))
        reject(lambda c, r, a: c.pop(NODE))
        reject(lambda c, r, a: r.pop('version'))
        reject(lambda c, r, a: a.append(a[-1]))
        reject(lambda c, r, a: a[1].update(count='0'))
        reject(lambda c, r, a: a[1].update(path='/v1/containers/other/files/id'))
        reject(lambda c, r, a: a[1].update(stop=[]))
        reject(lambda c, r, a: a[1].update(status=200))
        reject(lambda c, r, a: a[1]['reply']['error'].update(code='wrong_error'))
        reject(lambda c, r, a: a[0]['reply'].update(deleted=False))
        reject(lambda c, r, a: r['default']['attempts'][0]['reply'].update(default_version='1'))
        reject(lambda c, r, a: r['default']['attempts'][1].update(body='e30='))

    def test_reject_multipart_field_or_content_drift_on_either_send(self):
        import base64
        for name, before, after in [('skill', b'name="files"', b'name="other"'),
                                    ('version', b'PK', b'XX'), ('copy', b'release.txt', b'bad.txt')]:
            for index in (0, 1):
                data = deepcopy(self.observed)
                reports = data['sdk-a']['clients'][PYTHON]['reports']['sync']
                attempt = reports[name]['attempts'][index]
                body = base64.b64decode(attempt['body'])
                self.assertIn(before, body)
                attempt['body'] = base64.b64encode(body.replace(before, after, 1)).decode()
                with self.assertRaises(ValueError):
                    list(matrix.file_resource_rows(matrix.sdk_index(matrix.EVIDENCE),
                                                   self.methods, data))


class SessionResourceWrites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = matrix.EVIDENCE/matrix.SESSION_WRITES
        cls.observed = {'routes':json.loads((folder/'routes.json').read_bytes())}
        for key in ('observation', 'wire', 'clients'):
            cls.observed[key] = json.loads(gzip.decompress((folder/(key+'.json.gz')).read_bytes()))
        cls.table = matrix.with_sessions(observed=cls.observed)

    def test_session_rows(self):
        e = matrix.EVIDENCE
        self.assertTrue(self.table.encode().startswith((e/matrix.FILE_RESOURCES/'matrix.csv').read_bytes()))
        self.assertEqual((e/matrix.SESSION_WRITES/'matrix.csv').read_bytes(), self.table.encode())
        rows = list(csv.DictReader(io.StringIO(self.table)))
        self.assertEqual(len(rows), 2277)
        added = rows[1995:]
        self.assertEqual(Counter(r['source'] for r in added), {'offline_sdk':280, 'thor_tls':2})
        self.assertEqual(Counter(r['sdk_access'] for r in added),
                         {'sdk_post':210, 'sdk_delete':70, 'resource':2})
        self.assertTrue(all(r['outcome']=='409/'+matrix.UNKNOWN and r['retry_counts']=='0 1'
                            and r['http_attempts']=='2' for r in added))

    def test_reject_misleading_attempts_and_changed_targets(self):
        def reject(mutate):
            data = deepcopy(self.observed)
            business = data['observation']['after']['business']
            rows = {r['name']:r for r in business['requests']}
            mutate(data, business['lost'], rows)
            with self.assertRaises(ValueError):
                list(matrix.session_rows(matrix.sdk_index(matrix.EVIDENCE), data))
        reject(lambda d, r, p: d['clients'].pop(NODE))
        reject(lambda d, r, p: d['clients'][PYTHON]['reports']['async'][0][2].append('2'))
        reject(lambda d, r, p: d['routes'][0].update(beta='chatkit_beta=v1'))
        reject(lambda d, r, p: p['guard-2'].update(method='POST'))
        reject(lambda d, r, p: p['lost-session-0'].update(status=409))
        reject(lambda d, r, p: p['lost-secret-1'].update(tenant='beta'))
        reject(lambda d, r, p: p['lost-session-1'].update(retry=[]))
        reject(lambda d, r, p: r['secret'].update(issued=False))
        reject(lambda d, r, p: r['session']['attempts'][1].update(count=0))
        reject(lambda d, r, p: d['wire'].update({'lost-session-1.request':'{}'}))
        reject(lambda d, r, p: d['wire'].update({'lost-secret-0.wire':'{"value":"sensitive"}'}))


class ChatKitBrowserWrites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = matrix.EVIDENCE/matrix.BROWSER
        cls.observed = {key:json.loads(gzip.decompress((folder/(key+'.json.gz')).read_bytes()))
                        for key in ('observation', 'wire', 'clients')}
        cls.table = matrix.with_browser(observed=cls.observed)

    def test_each_declared_write_has_six_clients(self):
        e = matrix.EVIDENCE
        self.assertTrue(self.table.encode().startswith((e/matrix.SESSION_WRITES/'matrix.csv').read_bytes()))
        self.assertEqual((e/matrix.BROWSER/'matrix.csv').read_bytes(), self.table.encode())
        rows = list(csv.DictReader(io.StringIO(self.table)))
        self.assertEqual(len(rows), 2297)
        added = rows[2277:]
        self.assertEqual(Counter(r['format'] for r in added), {'json':10, 'multipart':10})
        self.assertTrue(all(r['source']=='thor_tls' and r['sdk_access']=='sdk_post' and
                            r['outcome']=='409/'+matrix.UNKNOWN and r['retry_counts']=='0 1'
                            and r['http_attempts']=='2' for r in added))
        writes = {(r['method'], r['path'], r['sdk']) for r in rows if r['method'] != 'GET'}
        for filename in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'):
            paths = json.loads((matrix.EVIDENCE.parent/filename).read_bytes())['paths']
            endpoints = {(method.upper(), path) for path, entries in paths.items()
                         for method, op in entries.items() if any(
                             arg.get('in') == 'header' and arg['name'] in
                             ('X-Stainless-Retry-Count', 'Idempotency-Key')
                             for arg in op.get('parameters', []))}
            self.assertEqual(len(endpoints), 110)
            self.assertEqual(writes, {(method, path, sdk) for method, path in endpoints
                                      for sdk in matrix.sdk_index(matrix.EVIDENCE)})

    def test_reject_changed_uploads_titles_or_lost_control_state(self):
        import base64
        def reject(mutate):
            data = deepcopy(self.observed)
            reports = data['clients'][PYTHON]['reports']
            mutate(reports['sync']['title']['attempts'], reports['async']['upload']['attempts'],
                   data['wire'])
            with self.assertRaises(ValueError):
                list(matrix.browser_rows(matrix.sdk_index(matrix.EVIDENCE), data))
        reject(lambda t, u, w: t.pop())
        reject(lambda t, u, w: u[1].update(stop=[]))
        reject(lambda t, u, w: t[1].update(count='0'))
        reject(lambda t, u, w: u[1].update(status=200))
        reject(lambda t, u, w: t[0]['reply'].update(title='old'))
        reject(lambda t, u, w: t[1].update(body='e30='))
        reject(lambda t, u, w: u[1].update(body=base64.b64encode(
            base64.b64decode(u[1]['body']).replace(b'release.txt', b'other.txt')).decode()))
        reject(lambda t, u, w: w.update({'listing.wire':'{"data":[]}'}))
        reject(lambda t, u, w: w.update({'current.wire':json.dumps(
            dict(json.loads(w['current.wire']), title='old'))}))


class SessionResourceMethods(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = matrix.EVIDENCE/matrix.SESSION_RESOURCES
        cls.observed = json.loads(gzip.decompress((directory/'resources.json.gz').read_bytes()))
        cls.lookups = json.loads(gzip.decompress((directory/'lookups.json.gz').read_bytes()))
        cls.table = matrix.with_session_resources(observed=cls.observed, lookups=cls.lookups)
        cls.routes = matrix.bound_record(matrix.EVIDENCE, matrix.SESSION_WRITES, 'routes.json')
        with (matrix.EVIDENCE/matrix.METHODS).open(newline='') as source:
            cls.methods = {(r['method'], '/v1'+r['path'], r['sdk']): r['sdk_access']
                           for r in csv.DictReader(source)}

    def test_resource_and_generic_evidence_remain_distinct(self):
        self.assertEqual(self.table.encode(),
                         (matrix.EVIDENCE/matrix.SESSION_RESOURCES/'matrix.csv').read_bytes())
        self.assertTrue(self.table.encode().startswith(
            (matrix.EVIDENCE/matrix.BROWSER/'matrix.csv').read_bytes()))
        rows = list(csv.DictReader(io.StringIO(self.table)))[2297:2494]
        self.assertEqual(len(rows), 197)
        self.assertEqual(Counter(r['source'] for r in rows),
                         {'offline_sdk': 70, 'offline_variant': 127})
        self.assertEqual(Counter(r['format'] for r in rows),
                         {'empty': 65, 'json': 105, 'multipart': 18, 'sdp': 9})
        self.assertEqual(Counter(r['sdk'] for r in rows),
                         {NODE: 26, 'node-6.34.0': 13, PYTHON: 52, 'python-3.42.1': 52,
                          'python-2.8.1': 26, 'python-2.33.0': 28})
        self.assertEqual({r['template'] for r in self.routes} - {r['path'] for r in rows},
                         {'/v1/realtime/translations/calls', '/v1/realtime/traces/{trace_id}'})
        self.assertTrue(all(r['sdk_access'] == self.methods[r['method'], r['path'], r['sdk']]
                            == 'resource' for r in rows))

    def reject(self, index, mutate, sdk=NODE):
        data = deepcopy(self.observed)
        rows = data['clients'][sdk]['reports']['async']
        entry = next(r for r in rows if r['index'] == index)
        mutate(entry, entry['attempts'][1])
        with self.assertRaises(ValueError):
            list(matrix.session_resource_rows(matrix.sdk_index(matrix.EVIDENCE),
                                              self.methods, self.routes, data))

    def test_changed_target_beta_or_protocol(self):
        self.reject(2, lambda r, a: a.update(url='https://q4t.invalid/v1/evals/eval_one'))
        self.reject(3, lambda r, a: a.update(beta=[]))
        self.reject(18, lambda r, a: a.update(beta=[]), PYTHON)
        self.reject(19, lambda r, a: a.update(beta=['realtime=v1']))
        self.reject(11, lambda r, a: r.update(resource='live.sessions.create'))
        self.reject(15, lambda r, a: a.update(body='e30='))
        self.reject(16, lambda r, a: a.update(count=['0']))
        self.reject(25, lambda r, a: r.update(code='other'))
        self.reject(26, lambda r, a: r['attempts'].append(a))

    def test_real_multipart_parts_and_raw_sdp(self):
        import base64
        def corrupt(old, new):
            def apply(_, attempt):
                raw = base64.b64decode(attempt['body'])
                self.assertIn(old, raw)
                attempt['body'] = base64.b64encode(raw.replace(old, new)).decode()
            return apply
        self.reject(0, corrupt(b'fixture.mp4', b'other.mp4'))
        self.reject(6, corrupt(b'language', b'name'), PYTHON)
        self.reject(6, corrupt(b'q4t fixture', b''))
        self.reject(9, corrupt(b'audio/wav', b'audio/mp3'))
        self.reject(9, corrupt(b'cons_a', b'cons_b'), PYTHON)
        self.reject(20, lambda r, a: a.update(media=['application/json']))
        self.reject(20, corrupt(b'v=0', b'v=1'), PYTHON)

    def test_public_access_matches_each_protected_route_and_sdk(self):
        table = list(csv.DictReader(io.StringIO(self.table)))
        self.assertEqual(len(table), 2744)
        self.assertEqual(len({tuple(r.values()) for r in table}), len(table))
        keys = lambda r: (r['method'], r['path'], r['sdk'])
        writes = {keys(r) for r in table if r['method'] != 'GET'}
        public = {keys(r) for r in table if r['method'] != 'GET' and r['sdk_access'] == 'resource'}
        self.assertEqual(public, {k for k in writes if self.methods.get(k) == 'resource'})
        self.assertEqual((len(writes), len(public)), (660, 479))
        self.assertEqual(Counter(r['outcome'] for r in table[2494:]), {
            '200/ok': 160, '409/stored_write_outcome_unknown': 50,
            '409/idempotency_key_conflict': 20, '409/stored_result_unavailable': 20})

    def test_receipts_require_exact_single_read_and_matching_result(self):
        cases = matrix.receipt_cases()
        def reject(name, mutate):
            data = deepcopy(self.lookups)
            rows = data[PYTHON]['reports']['sync']
            entry = next(r for r in rows if r['case'] == name)
            mutate(entry, entry['attempts'][0])
            with self.assertRaises(ValueError):
                list(matrix.receipt_resource_rows(matrix.sdk_index(matrix.EVIDENCE),
                                                  self.methods, cases, data))
        reject('create-lookup', lambda r, a: a.update(key=['other']))
        reject('edit-lookup', lambda r, a: a['body'].pop('q4t_replay_only'))
        reject('run-lookup', lambda r, a: a['body'].update(q4t_replay_only=1))
        reject('run-final', lambda r, a: r['identity'].update(status='in_progress'))
        reject('python-2.8.1-chat-lookup', lambda r, a: r['identity'].update(id='other'))
        reject('python-2.33.0-append-lookup', lambda r, a: r['items'].clear())
        reject('route', lambda r, a: r.update(code=matrix.UNKNOWN))
        reject('other-owner', lambda r, a: r.update(status=200))
        reject('gone', lambda r, a: r['attempts'].append(a))


class BatchLookup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = matrix.EVIDENCE/matrix.BATCH_RECEIPTS
        cls.clients = json.loads(gzip.decompress((directory/'results.json.gz').read_bytes()))['new']
        cls.versions = matrix.sdk_index(matrix.EVIDENCE)
        cls.wire = matrix.bound_record(matrix.EVIDENCE, matrix.BATCH, 'wire.json.gz')

    def test_only_keyed_replies_enter_the_matrix(self):
        table = matrix.with_batch_receipts(clients=self.clients)
        self.assertEqual(table.encode(), (matrix.EVIDENCE/matrix.BATCH_RECEIPTS/'matrix.csv').read_bytes())
        self.assertTrue(table.encode().startswith(
            (matrix.EVIDENCE/matrix.SESSION_RESOURCES/'matrix.csv').read_bytes()))
        batch = matrix.select(table, path='/v1/batches', method='POST')
        rows = list(csv.DictReader(io.StringIO(batch)))
        self.assertEqual(len(rows), 42)
        self.assertTrue(all(row['source']=='cpu_tls_sdk' and not row['retry_counts'] for row in rows[:12]))
        self.assertTrue(all(row['source']=='offline_sdk' and row['retry_counts']=='0' and
                            row['http_attempts']=='1' and row['sdk_access']=='sdk_post' for row in rows[12:]))
        cases = matrix.select(batch, error_code=matrix.UNKNOWN, access='sdk_post')
        self.assertEqual(Counter(r['operation'] for r in csv.DictReader(io.StringIO(cases))),
                         {'lookup_async':6, 'lookup_sync':4})

    def test_status_identity_and_keyed_body_cannot_drift(self):
        for case, change in [('final.wire', dict(id='other')), ('lookup.wire', dict(status='failed')),
                             ('lookup.request', dict(q4t_replay_only=False)),
                             ('foreign-lookup.wire', dict(error=dict(code='other')))]:
            wire = dict(self.wire)
            wire[case] = json.dumps(dict(json.loads(wire[case]), **change))
            with self.subTest(case=case), self.assertRaises(ValueError):
                list(matrix.batch_lookup_rows(self.versions, self.clients, wire))

    def test_missing_or_retried_probe_is_not_evidence(self):
        for mutate in (lambda x:x.pop(NODE), lambda x:x[PYTHON].pop('sync'),
                       lambda x:x[NODE]['async_'][0].__setitem__(3, '1'),
                       lambda x:x[NODE]['async_'][0].__setitem__(2, 2),
                       lambda x:x[PYTHON]['sync'].pop(1)):
            data = deepcopy(self.clients)
            mutate(data)
            with self.assertRaises(ValueError):
                list(matrix.batch_lookup_rows(self.versions, data, self.wire))
