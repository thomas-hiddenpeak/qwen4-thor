"""Check Evals client types against the public records of three completed runs."""
import copy
import asyncio
import importlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from importlib.util import find_spec
import json
from pathlib import Path
import unittest


FIXTURE = Path(__file__).resolve().parents[2] / 'tests/fixtures/eval_score_reader_records.json'


@unittest.skipUnless(find_spec('openai'), 'requires the OpenAI Python SDK')
class EvalClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        records = json.loads(FIXTURE.read_bytes())
        cls.runs = records['runs']
        cls.items = records['output_items']

    def test_receipt_keeps_project_and_rejects_changed_http_headers(self):
        import openai
        from tools.serve_responses.eval_client import _receipt_client

        with openai.OpenAI(base_url='https://fixture.invalid/v1', api_key='test',
                           default_headers={'X-Scope':'initial'}) as client:
            reader = _receipt_client(client)
            client._custom_headers['X-Scope'] = 'later'
            self.assertEqual(reader._custom_headers['X-Scope'], 'initial')
            client._client.headers['X-Other'] = 'later'
            with self.assertRaisesRegex(ValueError, 'Shared HTTP headers'):
                reader._build_request(None)

    def test_strict_retrieve_and_list_keep_the_entire_resource(self):
        import openai
        from openai.pagination import SyncCursorPage
        from tools.serve_responses.eval_client import EvalOutputItem, EvalRun

        resources = {}
        for run in self.runs:
            path = '/v1/evals/{eval_id}/runs/{id}'.format(**run)
            resources[path] = run
            rows = [r for r in self.items if r['run_id'] == run['id']]
            resources[path + '/output_items'] = dict(object='list', data=rows, has_more=False,
                first_id=rows[0]['id'], last_id=rows[-1]['id'])
            for row in rows:
                resources[path + '/output_items/' + row['id']] = row

        http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
        def reply(request):
            self.assertEqual(request.method, 'GET')
            return http.Response(200, json=resources[request.url.path])

        transport = openai.DefaultHttpxClient(transport=http.MockTransport(reply), trust_env=False)
        with openai.OpenAI(api_key='offline', base_url='http://localhost/v1', http_client=transport,
                           max_retries=0, _strict_response_validation=True) as client:
            runs = client.evals.runs
            for run in self.runs:
                raw = runs.with_raw_response.retrieve(run['id'], eval_id=run['eval_id'])
                self.assertEqual(raw.parse(to=EvalRun).to_dict(), run)
                raw = runs.output_items.with_raw_response.list(run['id'], eval_id=run['eval_id'])
                expected = resources['/v1/evals/{eval_id}/runs/{id}/output_items'.format(**run)]
                page = raw.parse(to=SyncCursorPage[EvalOutputItem])
                self.assertEqual(page.to_dict(), expected)
                for item in expected['data']:
                    raw = runs.output_items.with_raw_response.retrieve(
                        item['id'], eval_id=run['eval_id'], run_id=run['id'])
                    self.assertEqual(raw.parse(to=EvalOutputItem).to_dict(), item)

    def test_run_counters_and_item_verdicts_include_partial_errors(self):
        from pydantic import ValidationError
        from tools.serve_responses.eval_client import AsyncEvalPage, EvalOutputItem, EvalPage, EvalRun

        counts = dict(total=1, passed=0, failed=1, errored=0)
        criterion = dict(testing_criteria="check", passed=1, failed=0)
        run = dict(self.runs[0], result_counts=counts, per_testing_criteria_results=[criterion])
        partial = dict(run, result_counts=dict(counts, failed=0, errored=1),
                       per_testing_criteria_results=[criterion, dict(criterion, passed=0)])
        self.assertEqual(EvalRun.model_validate(partial, strict=True).to_dict(), partial)
        for bad in (run, dict(run, result_counts=dict(counts, total=2)),
                    dict(run, result_counts=dict(counts, passed=-1, failed=2)),
                    dict(run, result_counts=dict(counts, total=2**53, failed=2**53))):
            with self.assertRaises(ValidationError):
                EvalRun.model_validate(bad, strict=True)
        passed, failed = self.items[:2]
        error = dict(code="invalid_request", message="Missing input")
        partial = dict(passed, status="error", sample=dict(passed["sample"], error=error))
        self.assertEqual(EvalOutputItem.model_validate(partial, strict=True).to_dict(), partial)
        for bad in (dict(passed, status="fail"), dict(failed, status="pass"),
                    dict(passed, status="error")):
            with self.assertRaises(ValidationError):
                EvalOutputItem.model_validate(bad, strict=True)
            page = dict(object="list", data=[bad], first_id=bad["id"],
                        last_id=bad["id"], has_more=False)
            for page_type in (EvalPage[EvalOutputItem], AsyncEvalPage[EvalOutputItem]):
                with self.assertRaises(ValidationError):
                    page_type.model_validate(page, strict=True)

    def test_model_usage_and_uncoerced_run_counters(self):
        from pydantic import ValidationError
        from tools.serve_responses.eval_client import AsyncEvalPage, EvalPage, EvalRun

        run = self.runs[0]
        used, = run["per_model_usage"]
        # A grader may run several models for one source row, or finish
        # a call while the first result is still pending.
        embed = dict(model_name="embed", invocation_count=2, prompt_tokens=17,
                     cached_tokens=17, completion_tokens=0, total_tokens=17)
        for models in (None, [], [used, embed], [dict(embed, extra="extension")]):
            valid = dict(run, per_model_usage=models)
            self.assertEqual(EvalRun.model_validate(valid).to_dict(), valid)
        for invalid in ([used, dict(used)], [used, dict(embed, cached_tokens=18)],
                        [dict(embed, model_name="")], [dict(embed, run_model_name="shadow")],
                        [dict(embed, total_tokens=16)], [dict(embed, invocation_count=0)],
                        [dict(embed, cached_tokens=-1)], [dict(embed, invocation_count=True)],
                        [dict(embed, invocation_count=2**53)], [dict(embed, invocation_count="1")]):
            value = dict(run, per_model_usage=invalid)
            page = dict(object="list", data=[value], first_id=value["id"], last_id=value["id"], has_more=False)
            with self.subTest(models=invalid):
                with self.assertRaises(ValidationError):
                    EvalRun.model_validate(value)
                for cls in (EvalPage[EvalRun], AsyncEvalPage[EvalRun]):
                    with self.assertRaises(ValidationError):
                        cls.model_validate(page)

    def test_raw_result_counters_are_not_boolean_or_text(self):
        from pydantic import ValidationError
        from tools.serve_responses.eval_client import EvalRun
        run = self.runs[0]
        # raw.parse(to=EvalRun) delegates to the SDK's default Pydantic
        # conversions even when strict HTTP response validation is enabled.
        for raw in (True, "1"):
            for name in ("passed", "total", "criterion"):
                value = dict(run, result_counts=dict(total=1, passed=1, failed=0, errored=0),
                             per_testing_criteria_results=[dict(testing_criteria="grade", passed=1, failed=0)])
                if name == "criterion":
                    value["per_testing_criteria_results"][0]["passed"] = raw
                else:
                    value["result_counts"][name] = raw
                with self.subTest(field=name, raw=raw), self.assertRaises(ValidationError):
                    EvalRun.model_validate(value)

    def test_status_and_grade_types_cannot_bypass_verdict_checks(self):
        from pydantic import ValidationError
        from tools.serve_responses.eval_client import EvalOutputItem, EvalRun
        item = self.items[0]
        for model, body in [(EvalRun, self.runs[0]), (EvalOutputItem, item)]:
            with self.assertRaises(ValidationError):
                model.model_validate(dict(body, status="other"))
        for changes in (dict(passed="true"), dict(passed=1), dict(score=True), dict(score="1")):
            results = [dict(item["results"][0], **changes)]
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                EvalOutputItem.model_validate(dict(item, results=results))

    def test_nullable_fields_still_require_the_key_and_error_shape(self):
        from pydantic import ValidationError
        from tools.serve_responses.eval_client import EvalOutputItem, EvalRun

        fields = ('model', 'name', 'per_model_usage', 'per_testing_criteria_results', 'error')
        run = dict(self.runs[0], **dict.fromkeys(fields))
        self.assertEqual(EvalRun.model_validate(run, strict=True).to_dict(), run)
        for field in fields:
            with self.subTest(field=field), self.assertRaises(ValidationError):
                EvalRun.model_validate({k: v for k, v in run.items() if k != field}, strict=True)
        error = {'code': 'internal_error', 'message': 'Grader unavailable'}
        item = copy.deepcopy(self.items[0])
        item['sample']['error'] = error
        self.assertEqual(EvalOutputItem.model_validate(item, strict=True).sample.error.to_dict(), error)
        self.assertEqual(EvalRun.model_validate(dict(run, error=error), strict=True).error.to_dict(), error)
        for invalid in ({'code': 'internal_error'}, 'internal_error', False):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                EvalRun.model_validate(dict(run, error=invalid), strict=True)
            item['sample']['error'] = invalid
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                EvalOutputItem.model_validate(item, strict=True)
        del item['sample']['error']
        with self.assertRaises(ValidationError):
            EvalOutputItem.model_validate(item, strict=True)

    def test_definition_and_run_require_nullable_string_metadata(self):
        from pydantic import ValidationError
        from tools.serve_responses.eval_client import EvalDefinition, EvalRun

        rows = self._exchanges()
        definition = next(r['reply'] for r in rows if r['path'] == '/v1/evals' and r['method'] == 'POST')
        for model, record in [(EvalDefinition, definition), (EvalRun, self.runs[0])]:
            for metadata in (None, {}, {'revision': '702'}):
                value = dict(record, metadata=metadata)
                self.assertEqual(model.model_validate(value, strict=True).to_dict(), value)
            for malformed in ({k: v for k, v in record.items() if k != 'metadata'},
                              dict(record, metadata={'revision': 702}), dict(record, metadata=[])):
                with self.subTest(model=model.__name__), self.assertRaises(ValidationError):
                    model.model_validate(malformed, strict=True)

    @staticmethod
    def _exchanges():
        path = FIXTURE.parents[2] / 'docs/evidence/serve-evals-20261125/issued-six-sdk-wire.json'
        return json.loads(path.read_bytes())['python-3.55.1']['requests']

    def test_write_recovery_is_a_single_marked_lookup(self):
        import openai
        from tools.serve_responses.eval_client import recover_eval_write, recover_eval_write_async

        rows = [r for r in self._exchanges() if r['method'] == 'POST'][:3]
        info = dict(header='Idempotency-Key', lookup_field='q4t_replay_only', lookup_value=True,
                    match='same_client_key_target_and_body', replay='current_resource',
                    missing_receipt='stored_write_outcome_unknown',
                    post_paths=['/v1/evals', '/v1/evals/{eval_id}', '/v1/evals/{eval_id}/runs'])
        caps = dict(evals=dict(write_receipts=info))
        options = dict(key='original-1', capabilities=caps)
        body = {'name': 'first'}
        calls = []
        http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])

        def reply(request):
            calls.append(request.url.path)
            self.assertEqual(request.method, 'POST')
            self.assertEqual(request.headers['Idempotency-Key'], options['key'])
            self.assertEqual(json.loads(request.content), dict(body, q4t_replay_only=True))
            if status == 307:
                return http.Response(307, headers={'location': '/v1/evals/eval_other'})
            return http.Response(status, json=value)

        args = dict(api_key='offline', base_url='http://localhost/v1', max_retries=2)
        transport = openai.DefaultHttpxClient(transport=http.MockTransport(reply), trust_env=False)
        with openai.OpenAI(**args, http_client=transport) as client:
            status = 200
            for name in ('IDEMPOTENCY-key', 'x-stainless-RETRY-count'):
                other = client.with_options(default_headers={name:'7'})
                with self.assertRaisesRegex(ValueError, 'operation headers'):
                    recover_eval_write(other, '/v1/evals', body, **options)
            self.assertFalse(calls)
            for row in rows:
                value = row['reply']
                result = recover_eval_write(client, row['path'], body, **options)
                self.assertEqual(result.to_dict(), value)
            self.assertEqual(calls, [r['path'] for r in rows])
            for target, key, original, capabilities in (
                ('/v1/evals', 'ok', body, {}), ('/v1/evals', 'a,b', body, caps),
                ('/v1/evals', 'ok', {'q4t_replay_only': False}, caps),
                ('/v1/evals/eval_1/../runs', 'ok', body, caps),
                ('/v1/evals', 'ok', body, dict(evals=dict(write_receipts=dict(info, post_paths=[])))),
            ):
                with self.assertRaises(ValueError):
                    recover_eval_write(client, target, original, key=key, capabilities=capabilities)
            self.assertEqual(len(calls), 3)
            for row, field in [(rows[1], 'id'), (rows[2], 'eval_id')]:
                value = dict(row['reply'], **{field: 'eval_other'})
                with self.assertRaises(ValueError):
                    recover_eval_write(client, row['path'], body, **options)
            for status in (409, 503):
                value = {'error': {'message': 'unknown'}}
                with self.assertRaises(openai.APIStatusError):
                    recover_eval_write(client, rows[0]['path'], body, **options)
            self.assertEqual(len(calls), 7)

        async def lookup():
            transport = openai.DefaultAsyncHttpxClient(transport=http.MockTransport(reply), trust_env=False)
            async with openai.AsyncOpenAI(**args, http_client=transport) as client:
                return await recover_eval_write_async(client, rows[2]['path'], body, **options)

        status, value = 200, rows[2]['reply']
        self.assertEqual(asyncio.run(lookup()).to_dict(), value)
        self.assertEqual(len(calls), 8)
        status = 307
        with self.assertRaises(openai.APIStatusError) as error:
            asyncio.run(lookup())
        self.assertEqual(error.exception.status_code, status)
        self.assertEqual(len(calls), 9)
        for config in (dict(default_query={'extra': '1'}), dict(base_url='http://localhost/v1#extra')):
            transport = openai.DefaultHttpxClient(transport=http.MockTransport(reply), trust_env=False)
            with openai.OpenAI(**(args | config), http_client=transport) as client:
                with self.assertRaisesRegex(ValueError, 'Unexpected SDK query'):
                    recover_eval_write(client, rows[0]['path'], body, **options)
        self.assertEqual(len(calls), 9)
        self.assertEqual(body, {'name': 'first'})

    def test_read_rechecks_shared_defaults_after_opening_the_view(self):
        import openai
        from tools.serve_responses.eval_client import checked_eval_reads

        http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
        transport = openai.DefaultHttpxClient(
            transport=http.MockTransport(lambda request: self.fail('Unexpected transport call')), trust_env=False)
        with openai.OpenAI(api_key='offline', base_url='http://localhost/v1', http_client=transport) as api:
            view = checked_eval_reads(api)
            transport.params = {'after': 'eval_other'}
            with self.assertRaisesRegex(ValueError, 'Unexpected SDK query'):
                view.evals.retrieve('eval_original')
            self.assertEqual(dict(transport.params), {'after': 'eval_other'})

    def test_page_requires_typed_cursors_for_all_resources(self):
        from pydantic import ValidationError
        from tools.serve_responses.eval_client import AsyncEvalPage, EvalDefinition, EvalOutputItem, EvalPage, EvalRun

        types = {'eval': EvalDefinition, 'eval.run': EvalRun, 'eval.run.output_item': EvalOutputItem}
        pages = [r['reply'] for r in self._exchanges() if r['reply'].get('object') == 'list']
        self.assertEqual({page['data'][0]['object'] for page in pages}, set(types))
        for page in pages:
            item = types[page['data'][0]['object']]
            empty = dict(object='list', data=[], first_id='', last_id='', has_more=False)
            equivalents = (page, empty)
            invalid = [{k: v for k, v in page.items() if k != name} for name in empty]
            invalid.extend([dict(page, object='eval'), dict(page, has_more='false'),
                            dict(page, first_id=None), dict(page, last_id='wrong'),
                            dict(empty, last_id='orphan'), dict(empty, has_more=True)])
            for model in (EvalPage[item], AsyncEvalPage[item]):
                for value in equivalents:
                    self.assertEqual(model.model_validate(value, strict=True).to_dict(), value)
                for value in invalid:
                    with self.subTest(model=model.__name__), self.assertRaises(ValidationError):
                        model.model_validate(value, strict=True)

    def test_one_page_contains_distinct_resources_of_one_parent(self):
        from pydantic import ValidationError
        from tools.serve_responses.eval_client import (
            AsyncEvalPage, EvalDefinition, EvalOutputItem, EvalPage, EvalRun,
        )

        definition = next(r['reply'] for r in self._exchanges()
                          if r['path'] == '/v1/evals' and r['method'] == 'POST')
        first, second, last = self.items[:3]
        for kind, records in (
            (EvalDefinition, [definition, definition]),
            (EvalRun, [self.runs[0], dict(self.runs[1], eval_id='different')]),
            (EvalRun, [self.runs[0], self.runs[0], self.runs[1]]),
            (EvalOutputItem, [first, dict(second, id=''), last]),
            (EvalOutputItem, [first, dict(second, eval_id='different')]),
            (EvalOutputItem, [first, dict(second, run_id='different')]),
            (EvalOutputItem, [first, dict(second, datasource_item_id=0)]),
        ):
            page = dict(object='list', data=records, has_more=False,
                        first_id=records[0]['id'], last_id=records[-1]['id'])
            for model in (EvalPage[kind], AsyncEvalPage[kind]):
                with self.subTest(page=model), self.assertRaises(ValidationError):
                    model.model_validate(page, strict=True)

    def test_output_identity_is_checked_before_a_page_is_published(self):
        import openai
        from tools.serve_responses.eval_client import AsyncEvalPage, EvalOutputItem, EvalPage

        http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
        first, second, third, last = self.items[:4]
        cases = (
            ('filtered descending', None, [[last, third], [first]], 2),
            ('resumed', first['id'], [[second, third], [last]], 2),
            ('same page', None, [[first, first, second]], 0),
            ('wrong initial run', None, [[dict(first, run_id='elsewhere')]], 0),
            ('wrong initial eval', None, [[dict(first, eval_id='elsewhere')]], 0),
            ('after in middle', first['id'], [[second, first, last]], 0),
            ('earlier page', None, [[first, second], [third], [first, last]], 2),
            ('same ID new index', None, [[first, second], [dict(third, id=first['id']), last]], 1),
            ('same index new ID', None, [[first, second], [dict(third, datasource_item_id=0), last]], 1),
            ('wrong next run', None, [[first], [dict(second, run_id='elsewhere')]], 1),
            ('wrong next eval', None, [[first], [dict(second, eval_id='elsewhere')]], 1),
            ('negative index', None, [[dict(first, datasource_item_id=-1)]], 0),
            ('unsafe index', None, [[dict(first, datasource_item_id=2**53)]], 0),
        )
        config = dict(api_key='offline', base_url='http://localhost/proxy/v1',
                      max_retries=0, _strict_response_validation=True)
        for name, start, pages, accepted in cases:
            args = dict(eval_id=first['eval_id'], limit=3, order='desc' if 'descending' in name else 'asc')
            if start:
                args['after'] = start
            for asynchronous in (False, True):
                calls, emitted = [], []

                def reply(request):
                    i = len(calls)
                    expected = pages[i - 1][-1]['id'] if i else start
                    self.assertEqual(request.url.params.get('after'), expected)
                    self.assertEqual(request.url.params['order'], args['order'])
                    rows = pages[i]
                    calls.append(request.url)
                    return http.Response(200, json=dict(
                        object='list', first_id=rows[0]['id'], last_id=rows[-1]['id'],
                        data=rows, has_more=i + 1 < len(pages)))

                async def read_async():
                    transport = openai.DefaultAsyncHttpxClient(transport=http.MockTransport(reply))
                    async with openai.AsyncOpenAI(http_client=transport, **config) as client:
                        api = client.evals.runs.output_items.with_raw_response
                        raw = await api.list(first['run_id'], **args)
                        async for page in raw.parse(to=AsyncEvalPage[EvalOutputItem]).iter_pages():
                            emitted.append(page.to_dict()['data'])

                def read_sync():
                    transport = openai.DefaultHttpxClient(transport=http.MockTransport(reply))
                    with openai.OpenAI(http_client=transport, **config) as client:
                        api = client.evals.runs.output_items.with_raw_response
                        raw = api.list(first['run_id'], **args)
                        for page in raw.parse(to=EvalPage[EvalOutputItem]).iter_pages():
                            emitted.append(page.to_dict()['data'])

                with self.subTest(name=name, asynchronous=asynchronous):
                    errors = (ValueError, openai.APIResponseValidationError)
                    with self.assertRaises(errors) if accepted < len(pages) else nullcontext():
                        if asynchronous:
                            asyncio.run(read_async())
                        else:
                            read_sync()
                    self.assertEqual(emitted, pages[:accepted])
                    self.assertEqual(len(calls), len(pages))

    def test_failed_page_does_not_consume_new_ids_on_retry(self):
        import openai
        from tools.serve_responses.eval_client import EvalPage, EvalRun

        http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
        a, b, c = self.runs
        for strict in (True, False):
            # Changing a previously unseen record before a repeat must not
            # poison a subsequent retry of the same cursor.
            pages = iter([[dict(a, eval_id='another')], [a, b], [c, a], [c]])

            def reply(request):
                data = next(pages)
                self.assertEqual(request.url.params.get('after'), b['id'] if data[0] is c else None)
                return http.Response(200, json=dict(
                    object='list', data=data, first_id=data[0]['id'], last_id=data[-1]['id'],
                    has_more=len(data) > 1))

            transport = openai.DefaultHttpxClient(transport=http.MockTransport(reply))
            with self.subTest(strict=strict), openai.OpenAI(
                    api_key='offline', base_url='http://localhost/v1', max_retries=0,
                    http_client=transport, _strict_response_validation=strict) as client:
                api = client.evals.runs.with_raw_response
                with self.assertRaisesRegex(ValueError, 'requested parent'):
                    api.list(a['eval_id']).parse(to=EvalPage[EvalRun])
                first = api.list(a['eval_id']).parse(to=EvalPage[EvalRun])
                with self.assertRaisesRegex(ValueError, 'repeated continuation cursor'):
                    first.get_next_page()
                self.assertEqual(first.get_next_page().data[0].id, c['id'])
                self.assertIsNone(next(pages, None))

    def test_cursor_uses_the_original_sdk_request_sync_and_async(self):
        import openai
        from tools.serve_responses.eval_client import AsyncEvalPage, EvalOutputItem, EvalPage

        http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
        rows = [r for r in self._exchanges() if r['path'].endswith('/output_items')]
        self.assertEqual(len(rows), 2)
        item = rows[0]['reply']['data'][0]
        args = dict(eval_id=item['eval_id'], limit=1)
        calls = []

        def reply(request):
            row = rows[len(calls)]
            self.assertEqual((request.method, request.url.path, request.url.query.decode()),
                             (row['method'], row['path'], row['query']))
            calls.append(row['trace'])
            return http.Response(200, json=row['reply'])

        config = dict(api_key='offline', base_url='http://localhost/v1', max_retries=0,
                      _strict_response_validation=True)

        def check(page, index):
            self.assertEqual(page.to_dict(), rows[index]['reply'])
            self.assertIsInstance(page.data[0], EvalOutputItem)
            self.assertIs(page.has_next_page(), index == 0)

        transport = http.MockTransport(reply)
        with openai.OpenAI(http_client=openai.DefaultHttpxClient(transport=transport), **config) as client:
            raw = client.evals.runs.output_items.with_raw_response.list(item['run_id'], **args)
            page = raw.parse(to=EvalPage[EvalOutputItem])
            check(page, 0)
            check(page.get_next_page(), 1)
        self.assertEqual(len(calls), 2)
        calls.clear()

        async def run():
            transport = openai.DefaultAsyncHttpxClient(transport=http.MockTransport(reply))
            async with openai.AsyncOpenAI(http_client=transport, **config) as client:
                raw = await client.evals.runs.output_items.with_raw_response.list(item['run_id'], **args)
                page = raw.parse(to=AsyncEvalPage[EvalOutputItem])
                check(page, 0)
                check(await page.get_next_page(), 1)

        asyncio.run(run())
        self.assertEqual(len(calls), 2)

    def test_checked_reads_preserve_failed_continuation_for_explicit_retry(self):
        import openai
        from tools.serve_responses.eval_client import (
            AsyncEvalPage, EvalOutputItem, EvalPage, checked_eval_reads)

        http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
        rows = [r for r in self._exchanges() if r['path'].endswith('/output_items')]
        item = rows[0]['reply']['data'][0]
        args = dict(eval_id=item['eval_id'], limit=1)
        config = dict(api_key='offline', base_url='http://localhost/v1', max_retries=2,
                      _strict_response_validation=True)
        calls = []

        def reply(request):
            row = rows[min(1, len(calls))]
            self.assertEqual((request.method, request.url.path, request.url.query.decode()),
                             ('GET', row['path'], row['query']))
            calls.append(request.headers['x-stainless-retry-count'])
            data = json.dumps(row['reply'])
            if len(calls) == 3:
                data = '{"last_id":null,' + data[1:]
            return http.Response(206 if len(calls) == 2 else 200, content=data,
                                 headers={'Content-Type': 'application/json'})

        with openai.OpenAI(http_client=http.Client(transport=http.MockTransport(reply)), **config) as client:
            api = checked_eval_reads(client).evals.runs.output_items.with_raw_response
            page = api.list(item['run_id'], **args).parse(to=EvalPage[EvalOutputItem])
            for error in ('headers', 'Duplicate'):
                with self.assertRaisesRegex(ValueError, error):
                    page.get_next_page()
            self.assertEqual(page.get_next_page().to_dict(), rows[1]['reply'])
            self.assertEqual(client.max_retries, 2)
            self.assertEqual(calls, ['0'] * 4)
        calls.clear()

        async def run():
            transport = http.AsyncClient(transport=http.MockTransport(reply))
            async with openai.AsyncOpenAI(http_client=transport, **config) as client:
                api = checked_eval_reads(client).evals.runs.output_items.with_raw_response
                raw = await api.list(item['run_id'], **args)
                page = raw.parse(to=AsyncEvalPage[EvalOutputItem])
                for error in ('headers', 'Duplicate'):
                    with self.assertRaisesRegex(ValueError, error):
                        await page.get_next_page()
                self.assertEqual((await page.get_next_page()).to_dict(), rows[1]['reply'])
                self.assertEqual(client.max_retries, 2)
                self.assertEqual(calls, ['0'] * 4)

        asyncio.run(run())

    def test_cursor_stops_at_terminal_and_rejects_cycles_before_yielding(self):
        import openai
        from tools.serve_responses.eval_client import AsyncEvalPage, EvalOutputItem, EvalPage

        http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
        first, last = [r['reply'] for r in self._exchanges() if r['path'].endswith('/output_items')]
        first_id, last_id = first['last_id'], last['last_id']
        self.assertNotEqual(first_id, last_id)
        row = first['data'][0]
        empty = dict(object='list', data=[], first_id='', last_id='', has_more=False)
        cases = (
            ('normal', None, [first, last], [first_id, last_id], False),
            ('resumed terminal', first_id, [last], [last_id], False),
            ('empty after last record', last_id, [empty], [''], False),
            ('immediate repeat', None, [first, dict(first, has_more=False)], [first_id], True),
            ('longer cycle', None, [first, dict(last, has_more=True), first], [first_id, last_id], True),
            ('resumed repeat', first_id, [first], [], True),
            ('cycle to initial cursor', first_id,
             [dict(last, has_more=True), dict(first, has_more=False)], [last_id], True),
        )
        config = dict(api_key='offline', base_url='http://localhost/v1',
                      max_retries=0, _strict_response_validation=True)

        for name, start, replies, expected, invalid in cases:
            args = dict(eval_id=row['eval_id'], limit=1)
            if start is not None:
                args['after'] = start
            for asynchronous in (False, True):
                calls, emitted = [], []

                def reply(request):
                    i = len(calls)
                    self.assertLess(i, len(replies), 'client made an extra HTTP request')
                    after = start if i == 0 else replies[i - 1]['last_id']
                    self.assertEqual(request.url.params.get('after'), after)
                    self.assertEqual(request.url.params['limit'], '1')
                    self.assertTrue(request.url.path.endswith('/' + row['run_id'] + '/output_items'))
                    calls.append(request.url)
                    return http.Response(200, json=replies[i])

                def sync_run():
                    transport = openai.DefaultHttpxClient(transport=http.MockTransport(reply))
                    with openai.OpenAI(http_client=transport, **config) as client:
                        raw = client.evals.runs.output_items.with_raw_response.list(row['run_id'], **args)
                        initial = raw.parse(to=EvalPage[EvalOutputItem])
                        for page in initial.iter_pages():
                            emitted.append(page.last_id)
                        self.assertIsNone(page.next_page_info())
                        with self.assertRaisesRegex(RuntimeError, 'No next page'):
                            page.get_next_page()

                async def async_run():
                    transport = openai.DefaultAsyncHttpxClient(transport=http.MockTransport(reply))
                    async with openai.AsyncOpenAI(http_client=transport, **config) as client:
                        raw = await client.evals.runs.output_items.with_raw_response.list(row['run_id'], **args)
                        initial = raw.parse(to=AsyncEvalPage[EvalOutputItem])
                        async for page in initial.iter_pages():
                            emitted.append(page.last_id)
                        self.assertIsNone(page.next_page_info())
                        with self.assertRaisesRegex(RuntimeError, 'No next page'):
                            await page.get_next_page()

                with self.subTest(scenario=name, asynchronous=asynchronous):
                    expected_error = (self.assertRaisesRegex(ValueError, 'repeated continuation cursor')
                                      if invalid else nullcontext())
                    with expected_error:
                        if asynchronous:
                            asyncio.run(async_run())
                        else:
                            sync_run()
                    self.assertEqual(emitted, expected)
                    self.assertEqual(len(calls), len(replies))

    def test_two_callers_can_retry_one_page_and_both_reject_a_later_cycle(self):
        import openai
        from tools.serve_responses.eval_client import AsyncEvalPage, EvalOutputItem, EvalPage

        http = importlib.import_module(openai.DefaultHttpxClient.__mro__[1].__module__.split('.')[0])
        first, last = [r['reply'] for r in self._exchanges() if r['path'].endswith('/output_items')]
        first_id, last_id = first['last_id'], last['last_id']
        row = first['data'][0]
        calls = []
        replies = {None: first, first_id: dict(last, has_more=True), last_id: first}

        def reply(request):
            after = request.url.params.get('after')
            calls.append(after)
            return http.Response(200, json=replies[after])

        args = dict(eval_id=row['eval_id'], limit=1)
        config = dict(api_key='offline', base_url='http://localhost/v1',
                      max_retries=0, _strict_response_validation=True)
        transport = openai.DefaultHttpxClient(transport=http.MockTransport(reply))
        with openai.OpenAI(http_client=transport, **config) as client:
            raw = client.evals.runs.output_items.with_raw_response.list(row['run_id'], **args)
            page = raw.parse(to=EvalPage[EvalOutputItem])
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(page.get_next_page) for _ in range(2)]
                branches = [task.result() for task in futures]
            for branch in branches:
                self.assertEqual(branch.to_dict(), replies[first_id])
                with self.assertRaisesRegex(ValueError, 'repeated continuation cursor'):
                    branch.get_next_page()
        self.assertEqual(calls, [None, first_id, first_id, last_id, last_id])
        calls.clear()

        async def run():
            transport = openai.DefaultAsyncHttpxClient(transport=http.MockTransport(reply))
            async with openai.AsyncOpenAI(http_client=transport, **config) as client:
                raw = await client.evals.runs.output_items.with_raw_response.list(row['run_id'], **args)
                page = raw.parse(to=AsyncEvalPage[EvalOutputItem])
                branches = await asyncio.gather(page.get_next_page(), page.get_next_page())
                for branch in branches:
                    self.assertEqual(branch.to_dict(), replies[first_id])
                    with self.assertRaisesRegex(ValueError, 'repeated continuation cursor'):
                        await branch.get_next_page()

        asyncio.run(run())
        self.assertEqual(calls, [None, first_id, first_id, last_id, last_id])
