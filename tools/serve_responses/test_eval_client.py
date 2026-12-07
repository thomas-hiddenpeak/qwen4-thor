"""Check Evals client types against the public records of three completed runs."""
import copy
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
