"""Check Evals client types against the public records of three completed runs."""
import copy
import asyncio
import importlib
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
