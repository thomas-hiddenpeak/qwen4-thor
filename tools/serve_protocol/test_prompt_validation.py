"""Additional native semantics of persisted Prompt definitions."""
import json
from pathlib import Path
import unittest

from tools.serve_protocol.check_contract import Validator


class PromptHistory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        docs = Path(__file__).resolve().parents[2] / 'docs'
        app = json.loads((docs/'serve-application-v1.schema.json').read_bytes())
        cls.schema = Validator(dict(app, **{'$ref': '#/$defs/prompt_definition'}))

    def test_variable_names_use_bytes_and_only_ascii_separators(self):
        for key in ('x', '参'*21+'x', 'x\xa0y', 'a'*64, '参'*22, 'x\n', 'x y', 'x}', ''):
            body = dict(request=dict(input='{{'+key+'}}'), variables={key: 'string'})
            with self.subTest(key=key):
                self.assertEqual(self.schema.is_valid(body), key in ('x', '参'*21+'x', 'x\xa0y', 'a'*64))

    def test_variables_in_message_text_and_instructions(self):
        def valid(kind, **request):
            return self.schema.is_valid(dict(request=request, variables={'x': kind}))
        self.assertTrue(valid('input_text', instructions='{{ x }}', input='{{x}}{{x}}'))
        self.assertTrue(valid('input_image', input=[dict(role='user', content=[
            dict(type='input_text', text='{{x}}')])]))
        self.assertTrue(valid('input_file', input='{{x}}'))
        for kind in ('input_file', 'input_image'):
            self.assertFalse(valid(kind, instructions='{{x}}'))
        for value in ('unused', '{{unknown}}', '{{x}', '{{x}}{{', '{{\tx}}'):
            self.assertFalse(valid('string', input=value))
        self.assertTrue(valid('string', input='{{x}} }}'))

    def test_part_counts_are_per_message_and_include_empty_text(self):
        limit = '{{x}}'*1024
        def valid(*messages):
            body = dict(request=dict(input=[dict(role='user', content=v) for v in messages]),
                        variables={'x':'string'})
            return self.schema.is_valid(body)
        self.assertTrue(valid(limit, limit))
        self.assertFalse(valid(limit+'tail'))
        self.assertFalse(valid([dict(type='input_text', text=limit), dict(type='input_text', text='')]))
        self.assertTrue(valid('prefix'+'{{x}}'*1023))

    def test_search_calls_own_results_in_responses_templates(self):
        def valid(*items, api='responses'):
            return self.schema.is_valid(dict(api=api, variables={}, request=dict(input=list(items))))
        call = dict(type='tool_search_call', arguments={}, call_id='c')
        result = dict(type='tool_search_output', tools=[], call_id='c')
        progress = dict(result, status='in_progress')
        self.assertTrue(valid(call, progress, result))
        self.assertTrue(valid(call, dict(result, status='incomplete')))
        self.assertTrue(valid(call, dict(call, call_id='x'), dict(result, call_id='x'), result))
        self.assertTrue(valid(result, api='realtime'))
        for items in ((call,), (result,), (call, progress), (call, result, result),
                      (call, result, call, result), (call, dict(result, call_id='x'))):
            self.assertFalse(valid(*items))
        for key in (None, '', '测'*86, 2, []):
            self.assertFalse(valid(dict(call, call_id=key), dict(result, call_id=key)))

    def test_server_calls_are_independent_of_client_calls(self):
        def valid(*items):
            return self.schema.is_valid(dict(variables={}, request=dict(input=list(items))))
        call = dict(type='tool_search_call', arguments={}, execution='server', call_id=None)
        result = dict(type='tool_search_output', tools=[], execution='server', call_id=None)
        self.assertTrue(valid(call, result))
        self.assertTrue(valid(call, call, result, result))
        self.assertFalse(valid(call))
        self.assertFalse(valid(result))
        self.assertFalse(valid(call, dict(result, call_id='x')))
        self.assertFalse(valid(call, dict(result, execution='client', call_id='x')))
