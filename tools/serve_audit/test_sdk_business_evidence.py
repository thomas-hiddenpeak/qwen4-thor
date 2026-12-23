"""Prevent cross-method or cross-version promotion of incomplete wire evidence."""
import csv
import io
import json
from pathlib import Path
import unittest

from .sdk_business_evidence import Catalog, CLIENTS, index, render
from .stream_sdk_evidence import actor
from .transcription_sdk_evidence import transcription


class BusinessEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog([('GET', '/agents/{id}'), ('GET', '/agents/automations'),
                                ('POST', '/responses'), ('POST', '/responses?beta=true')])

    def wire(self, method='POST', path='/v1/responses', **changes):
        return dict(method=method, path=path, trace='req-1', status=200, **changes)

    def test_public_query_selectors(self):
        match = self.catalog.match
        self.assertIsNone(match(self.wire()))
        self.assertEqual(match(self.wire(query='')), ('POST', '/responses'))
        self.assertEqual(match(self.wire(query='limit=1&beta=true')), ('POST', '/responses?beta=true'))
        for query in ('beta=false', 'beta=true&beta=true', 'beta='):
            with self.subTest(query=query), self.assertRaises(ValueError):
                match(self.wire(query=query))

    def test_static_path_beats_id_and_method_must_exist(self):
        self.assertEqual(self.catalog.match(self.wire('GET', '/v1/agents/automations')),
                         ('GET', '/agents/automations'))
        self.assertEqual(self.catalog.match(self.wire('GET', '/v1/agents/agent_123')),
                         ('GET', '/agents/{id}'))
        with self.assertRaises(ValueError):
            self.catalog.match(self.wire('POST', '/v1/agents/automations'))

    def test_legacy_eval_cancel_is_versioned_and_retains_the_wire_route(self):
        catalog = Catalog.published()
        path = '/v1/evals/eval_example/runs/evalrun_one'
        operation = ('POST', '/evals/{eval_id}/runs/{run_id}/cancel')
        legacy = {'python-2.8.1', 'python-2.33.0', 'node-6.34.0'}
        packets = []
        for sdk in CLIENTS:
            wire = self.wire('POST', path, query='')
            if sdk in legacy:
                self.assertEqual(catalog.match(wire, client=sdk), operation)
                for change in ({'query': 'unexpected=1'}, {'path': path + '/'},
                               {'path': path.replace('/runs/', '/jobs/')}):
                    with self.assertRaises(ValueError):
                        catalog.match(wire | change, client=sdk)
            else:
                with self.assertRaises(ValueError):
                    catalog.match(wire, client=sdk)
                wire['path'] += '/cancel'
            packets.append((sdk, wire | {'trace': sdk}))
        counts, missing = index(catalog, [('evals', (618, packets, {'200': 6}))])
        self.assertEqual(missing, [])
        for sdk, wire in packets:
            tag = 'evals@legacy-path' if sdk in legacy else 'evals'
            self.assertEqual(counts[operation, sdk], {(tag, 200): 1})
            self.assertEqual(catalog.match(wire | {'method':'GET', 'path':path}, client=sdk),
                             ('GET', '/evals/{eval_id}/runs/{run_id}'))

    def test_ambiguous_parameter_shapes_rejected(self):
        for patterns in [('/things/{one}', '/things/{two}'), ('/{name}/1', '/things/{id}')]:
            with self.subTest(patterns=patterns), self.assertRaisesRegex(ValueError, 'ambiguous'):
                Catalog([('GET', p) for p in patterns]).match(self.wire('GET', '/v1/things/1'))

    def test_missing_queries_are_retained_unassigned(self):
        item = self.wire()
        counts, missing = index(self.catalog, [('uploads', (588, [(CLIENTS[0], item)], {'200': 1}))])
        self.assertFalse(counts)
        self.assertEqual((missing[0]['trace'], missing[0]['sdk'], missing[0]['revision']),
                         ('req-1', CLIENTS[0], 588))

    def test_stream_get_requires_original_query_identity_and_sdk(self):
        original = dict(method="GET", url="/v1/responses/resp_1?stream=true", version="6.34.0",
                        status=200, trace="req-stream")
        def read(wire):
            return actor(dict(id="resp_1", status="completed", sdk="node-6.34.0", requests=[wire]),
                         "node-6.34.0", "resp_1", "read")
        self.assertEqual(read(original)[1]["query"], "stream=true")
        for change in ({"version":"7.47.0"}, {"url":"/v1/responses/resp_1"},
                       {"url":"/v1/responses/resp_2?stream=true"}, {"status":404}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                read(original | change)

    def test_stream_evidence_preserves_sdk_and_serving_generation(self):
        table, manifest = render()
        rows = list(csv.DictReader(io.StringIO(table)))
        source = manifest["sources"]
        read = next(r for r in rows if r["path"] == "/responses/{response_id}" and r["method"] == "GET")
        self.assertTrue(all("stream-tls/200=1" in read[c] for c in CLIENTS))
        self.assertEqual(source["stream-tls"]["requests"], 7)
        self.assertEqual(source["stream-tls"]["direct_http_controls"], 2)
        old, new = (source["stream-gateway-" + phase] for phase in ("prepare", "restore"))
        self.assertGreater(new["generation"], old["generation"])
        self.assertNotEqual(old["manifest"], new["manifest"])
        self.assertEqual(new["manifest"], source["stream-model-restore"]["manifest"])
        self.assertIn("stream-gateway-restore/200=1", read["node-7.47.0"])
        self.assertNotIn("stream-gateway-restore", read["python-3.55.1"])

    def test_completion_recovery_counts_only_the_four_sdk_exchanges(self):
        table, manifest = render()
        row = next(r for r in csv.DictReader(io.StringIO(table))
                   if (r['method'], r['path']) == ('POST', '/completions'))
        generations = {}
        for role in ('primary', 'fallback'):
            for phase in ('prepare', 'restore'):
                label = f'completion-{role}-{phase}'
                source = manifest['sources'][label]
                self.assertEqual((source['revision'], source['requests'], source['direct_http_controls']),
                                 (608, 4, 1))
                self.assertEqual(source['sdk'], 'python-3.55.1')
                for status in ('200=3', '400=1'):
                    self.assertIn(label + '/' + status, row[source['sdk']].split())
                self.assertTrue(all(label + '/' not in row[other] for other in CLIENTS if other != source['sdk']))
                generations[role, phase] = source
            self.assertGreater(generations[role, 'restore']['generation'], generations[role, 'prepare']['generation'])
        self.assertNotEqual(generations['primary', 'prepare']['manifest'], generations['primary', 'restore']['manifest'])
        self.assertEqual(generations['primary', 'restore']['manifest'], generations['fallback', 'restore']['manifest'])

    def test_issued_inference_outcomes_belong_to_the_client_that_sent_them(self):
        table, manifest = render()
        rows = {(r['method'], r['path']): r for r in csv.DictReader(io.StringIO(table))}
        for sdk in CLIENTS:
            label = 'inference-issued-' + sdk
            source = manifest['sources'][label]
            self.assertEqual((source['sdk'], source['revision'], source['requests']), (sdk, 606, 7))
            for method, path, statuses in [('GET', '/models', ('200=1',)),
                    ('GET', '/models/{model}', ('200=1', '404=1')),
                    ('POST', '/completions', ('200=2',)), ('POST', '/embeddings', ('200=2',))]:
                row = rows[method, path]
                for status in statuses:
                    self.assertIn(label + '/' + status, row[sdk].split())
                self.assertTrue(all(label + '/' not in row[other] for other in CLIENTS if other != sdk))

    def test_duplicate_trace_unknown_sdk_and_bad_total_rejected(self):
        packet = self.wire(query='')
        bad = [([(CLIENTS[0], packet)] * 2, {'200': 2}),
               ([('unknown-1', packet)], {'200': 1}), ([(CLIENTS[0], packet)], {'404': 1})]
        for rows, statuses in bad:
            with self.subTest(rows=rows, statuses=statuses), self.assertRaises(ValueError):
                index(self.catalog, [('trial', (590, rows, statuses))])

    def test_mixed_speech_requires_typed_source_and_actual_wire(self):
        folder = Path(__file__).resolve().parents[2] / 'docs/evidence/serve-transcription-discovery-20261128'
        capture = json.loads((folder / 'sdk-wire/device-transcription.json').read_bytes())
        witness = json.loads((folder / 'device.json').read_bytes())
        witness['trace'] = witness['authenticated_requests'][1]['trace']
        label, packet = transcription(capture, witness, witness['source_sha256'])
        self.assertEqual((label, packet['trace']), ('python-3.55.1', witness['trace']))
        for change in ({'method':'GET'}, {'path':'/v1/audio/translations'}, {'sdk':'3.42.1'},
                       {'trace':'another-request'}, {'source_sha256':'0'*64}, {'labels':['A','A']},
                       {'wire_sha256':'0'*64}, {'request':{'response_format':'json'}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                transcription(capture | change, witness, witness['source_sha256'])

    def test_mixed_speech_matrix_distinguishes_transports_and_generations(self):
        table, manifest = render()
        rows = list(csv.DictReader(io.StringIO(table)))
        speech = next(r for r in rows if r['path'] == '/audio/transcriptions' and r['method'] == 'POST')
        sources = {k:v for k,v in manifest['sources'].items() if k.startswith('speech-') and not k.startswith('speech-issued-')}
        self.assertEqual(len(sources), 7)
        self.assertEqual(sum(v['requests'] for v in sources.values()), 8)
        self.assertTrue(all(k+'/200=1' in speech['python-3.55.1'] for k in sources))
        self.assertTrue(all(all(k+'/200=' not in speech[c] for k in sources)
                            for c in CLIENTS if c != 'python-3.55.1'))
        self.assertEqual(sources['speech-tls']['direct_http_controls'], 1)
        self.assertTrue(sources['speech-capacity-primary']['mtp'])
        self.assertFalse(sources['speech-capacity-light']['mtp'])
        before, after = (sources['speech-gateway-'+p] for p in ('prepare','restore'))
        self.assertGreater(after['generation'], before['generation'])
        self.assertNotEqual(before['manifest'], after['manifest'])
        self.assertEqual(after['manifest'], sources['speech-model-restore']['manifest'])
        for client in CLIENTS:
            for mode in ('json', 'sse'):
                label = f'speech-issued-{client}-{mode}'
                self.assertIn(label+'/200=1', speech[client])
                meta = manifest['sources'][label]
                self.assertEqual((meta['sdk'], meta['mode'], meta['manifest']),
                                 (client, mode, before['manifest']))
                self.assertTrue(all(label+'/200=' not in speech[other] for other in CLIENTS if other != client))

    def test_issued_interpreter_containers_and_owned_reads_use_all_six_sdks(self):
        table, manifest = render()
        rows = {(r['method'], r['path']):r for r in csv.DictReader(io.StringIO(table))}
        for client in CLIENTS:
            suite = 'interpreter-issued-' + client
            for method in [('POST', '/containers'), ('POST', '/responses'), ('GET', '/responses/{response_id}')]:
                cell = rows[method][client]
                self.assertIn(suite + '/200=1', cell.split())
                self.assertEqual(suite + '/404=1' in cell.split(), method[0] == 'GET')
            self.assertEqual(manifest['sources'][suite]['sdk'], client)
            self.assertFalse(any(row['suite'] == suite for row in manifest['unassigned']))

    def test_issued_container_operations_have_independent_wire_evidence(self):
        table, manifest = render()
        self.assertEqual(manifest['sources']['containers']['requests'], 90)
        container_rows = [row for row in csv.DictReader(io.StringIO(table))
                          if row['path'].split('/')[1] == 'containers']
        self.assertEqual(len(container_rows), 9)
        for row in container_rows:
            for client in CLIENTS:
                self.assertRegex(row[client], r'containers/200=[12]\b')
        self.assertFalse(any(r['suite'] == 'containers' for r in manifest['unassigned']))

    def test_published_matrix_matches_reconstruction(self):
        directory = Path(__file__).resolve().parents[2] / 'docs/evidence/serve-sdk-business-index-20261128'
        table, manifest = render()
        self.assertEqual((directory/'business.csv').read_bytes(), table.encode())
        self.assertEqual(json.loads((directory/'sources.json').read_bytes()), manifest)
        goals = json.loads((directory.parents[1] / 'serve-master-goals-v2.json').read_bytes())
        for task_id in ('A12', 'Q03'):
            published = next(t for t in goals['tasks'] if t['id'] == task_id)['sdk_business_evidence_20261128']
            with self.subTest(task=task_id):
                for key in ('source_requests', 'assigned_requests', 'methods_with_success', 'method_sdk_pairs_with_success'):
                    self.assertEqual(published[key], manifest[key], key)
                self.assertEqual(published['unassigned'], len(manifest['unassigned']))


    def test_batch_recovery_keeps_the_writer_and_reader_on_their_original_sides(self):
        table, manifest = render()
        rows = list(csv.DictReader(io.StringIO(table)))
        cancel = next(r for r in rows if r['method'] == 'POST' and r['path'].endswith('/cancel')
                      and r['path'].startswith('/batches/'))
        for incident in ('model', 'gateway'):
            with self.subTest(incident=incident):
                before = 'batch-' + incident + '-submit'
                after = 'batch-' + incident + '-restore'
                self.assertEqual(manifest['sources'][before]['phase'], 'before_incident')
                self.assertEqual(manifest['sources'][after]['phase'], 'after_recovery')
                initial, recovered = manifest['sources'][before], manifest['sources'][after]
                self.assertGreater(recovered['generation'], initial['generation'])
                self.assertEqual(initial['manifest'], recovered['initial_manifest'])
                self.assertEqual(initial['manifest'] == recovered['manifest'], incident == 'model')
                self.assertIn(before+'/429=1', cancel['python-3.55.1'])
                self.assertIn(after+'/409=1', cancel['node-7.47.0'])
                self.assertNotIn(after+'/', cancel['python-3.55.1'])
                self.assertNotIn(before+'/', cancel['node-7.47.0'])

    def test_original_historical_wire_receipts(self):
        table, summary = render()
        records = list(csv.DictReader(io.StringIO(table)))
        self.assertEqual(len(records), summary['methods'])
        self.assertEqual(summary['source_requests'], summary['assigned_requests'] + len(summary['unassigned']))
        self.assertEqual(len(set((r['method'], r['path']) for r in records)), 231)
        plain = next(r for r in records if r['method'] == 'POST' and r['path'] == '/responses')
        beta = next(r for r in records if r['method'] == 'POST' and r['path'] == '/responses?beta=true')
        self.assertIn('vectors/200=1', plain['python-3.55.1'])
        self.assertIn('responses/200=', beta['node-7.47.0'])
        self.assertIn('responses/200=', plain['python-2.8.1'])
        for sdk in ('python-2.8.1', 'node-6.34.0'):
            sources = beta[sdk].split()
            self.assertFalse(any(cell.startswith('responses/') for cell in sources))
            self.assertIn('background-cancel-issued/200=1', sources)
        self.assertTrue(any(r['path'] == '/v1/responses' for r in summary['unassigned']))


class InferenceCompatibilityMatrixTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools.serve_audit import inference_contract_cases, sdk_business_matrix
        cls.contract = inference_contract_cases
        cls.matrix = sdk_business_matrix
        cls.evidence = Path(__file__).resolve().parents[2] / 'docs/evidence'
        cls.directory = cls.evidence / 'serve-inference-sdk-matrix-20261204'

    def test_published_matrix_reproduces_with_request_and_reader_identity(self):
        table, summary = self.matrix.assemble(self.evidence, self.directory, self.contract.verify)
        self.assertEqual(table, (self.directory/'matrix.csv').read_text())
        frozen = json.loads((self.directory/'matrix.json').read_bytes())
        for key, value in json.loads(json.dumps(summary)).items():
            self.assertEqual(value, frozen[key], key)
        self.assertEqual(summary['current_validation_errors'], 18)
        self.assertEqual(summary['current_chat_streams'], 6)
        self.assertEqual(summary['current_sdk_requests'], 36)
        self.assertEqual(summary['current_error_responses'], 30)
        self.assertEqual(summary['current_model_starts'], 2)
        self.assertEqual(summary['observed_business_error_pairs'],458)
        rows = {(r['method'],r['path'],r['sdk']):r for r in csv.DictReader(io.StringIO(table))}
        self.assertEqual(len(rows), summary['methods'] * len(summary['sdk_versions']))
        for sdk in summary['sdk_versions']:
            with self.subTest(sdk=sdk):
                self.assertIn('400/invalid_request/temperature',rows['POST','/chat/completions',sdk]['typed_business_validation'])
                self.assertEqual(rows['POST','/chat/completions',sdk]['typed_device_stream'],'chat_completions')
                self.assertEqual(rows['POST','/completions',sdk]['typed_device_stream'],'text_completions')
                self.assertIn('404/model_not_found/model',rows['POST','/responses',sdk]['typed_business_validation'])
                self.assertEqual(rows['POST','/responses?beta=true',sdk]['typed_business_validation'],'')
                stored = rows['GET','/responses/{response_id}',sdk]
                self.assertEqual(stored['typed_device_stream'],'responses_events')
                self.assertEqual(stored['recorded_terminal_replay'],'failed incomplete')
                self.assertTrue({'mediawiki-primary','mediawiki-fallback'} <= set(stored['post_recovery_stream'].split()))
        self.assertEqual(summary['prior_recovery_reader_observations'], 12)
        self.assertEqual(summary['recovered_stream_pairs'], 6)

    def test_rehashing_the_sdk_and_raw_error_cannot_move_the_invalid_field(self):
        from copy import deepcopy
        proof = json.loads((self.directory/'business.json').read_bytes())
        sdk = self.contract.VERSIONS[0]
        source = json.loads((self.directory/'sdk-wire'/(sdk+'.json')).read_bytes())
        for target in ('param','code','type'):
            wrong = deepcopy(source)
            wrong['outcomes'][1][target] = wrong['captures'][1]['error'][target] = 'other'
            with self.subTest(target=target), self.assertRaisesRegex(ValueError,'error envelope differs'):
                self.contract.verify(wrong,sdk,proof['model'])

    def test_index_rejects_duplicate_operation_and_swapped_headers(self):
        for content in ('method,path\nGET,/a\nGET,/a\n', 'path,method\n/a,GET\n'):
            with self.subTest(content=content), self.assertRaises(ValueError):
                self.matrix.indexed_rows(content, ['method','path'])

    def test_selected_responses_need_exact_query_fresh_trace_and_matching_sdk(self):
        from copy import deepcopy
        sdk = self.contract.VERSIONS[0]
        proof = json.loads((self.directory/'business.json').read_bytes())
        initial = json.loads((self.directory/'sdk-wire'/(sdk+'.json')).read_bytes())
        exact = json.loads((self.directory/'sdk-query-wire'/(sdk+'.json')).read_bytes())
        model = proof['model']
        def verify(selected):
            return self.matrix.verify_selected(initial,selected,sdk,model,self.contract.verify)
        self.assertEqual(len(verify(exact)), 2)
        for query in (None, 'beta=true'):
            wrong = deepcopy(exact)
            if query is None:
                del wrong['captures'][0]['query']
            else:
                wrong['captures'][0]['query'] = query
            with self.subTest(query=query), self.assertRaisesRegex(ValueError, 'public Responses route'):
                verify(wrong)
        wrong = deepcopy(exact)
        wrong['version'] = self.contract.VERSIONS[1].split('-', 1)[1]
        with self.assertRaisesRegex(ValueError, 'wrong selector SDK'):
            verify(wrong)
        wrong = deepcopy(exact)
        wrong['outcomes'][0]['request_id'] = wrong['captures'][0]['request_id'] = initial['captures'][1]['request_id']
        with self.assertRaisesRegex(ValueError, 'exception identity'):
            verify(wrong)
        wrong = deepcopy(exact)
        wrong['captures'][0]['error']['message'] += ' changed'
        with self.assertRaisesRegex(ValueError, 'raw error changed'):
            verify(wrong)

    def test_one_rehashed_sdk_tail_does_not_qualify_the_other_five(self):
        import copy
        import tempfile
        from shutil import copyfile
        proof = json.loads((self.directory/'business.json').read_bytes())
        original = proof['prior_recovery_streams']
        with tempfile.TemporaryDirectory() as temp:
            tempdir = Path(temp)
            subdir = tempdir/'sdk-recovery-wire'
            subdir.mkdir()
            for role in original['archived_run_sha256']:
                copyfile(self.directory/subdir.name/(role+'.json'), subdir/(role+'.json'))
            primary = subdir/'primary.json'
            rows = json.loads(primary.read_bytes())
            rows['python']['2.8.1']['tail'] = rows['python']['2.8.1']['tail'][:-1]
            primary.write_text(json.dumps(rows))
            altered = copy.deepcopy(original)
            altered['archived_run_sha256']['primary'] = self.matrix.sha(primary)
            with self.assertRaisesRegex(ValueError, 'wrong recovered SDK reader'):
                self.matrix.recovered_readers(self.evidence, tempdir, altered, {}, self.contract.VERSIONS)
