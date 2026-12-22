"""Native registry schema and actual C++ values; no synthetic model claim."""
import json
import os
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator

from tools.serve_responses.test_contract import ROOT, errors


class PromptContract(unittest.TestCase):
    def test_named_responses_history_on_registration_and_version_read(self):
        rows = [dict(type='multi_agent_call', action='wait_agent', id=None,
                     call_id='wait', arguments='{"target":"root/reader"}'),
                dict(type='message', id='child', role='assistant', status='completed',
                     agent=dict(agent_name='root/reader'),
                     content=[dict(type='output_text', text='794', annotations=[])]),
                dict(type='multi_agent_call_output', action='wait_agent', call_id='wait',
                     output=[dict(type='output_text', text='794')])]
        definition = dict(request=dict(input=rows), variables={})
        for name, extra in (('prompt_create', {}), ('prompt_append', dict(expected_revision=1))):
            body = dict(definition=definition, **extra)
            self.assertTrue(errors(body, name))
            self.assertFalse(errors(body, 'agent_history_' + name))
            for changed in (dict(definition, api='realtime'),
                            dict(definition, request=dict(input=rows, multi_agent=dict(enabled=True))),
                            dict(definition, request=dict(input=[dict(rows[0], action='other')]))):
                self.assertTrue(errors(dict(body, definition=changed), 'agent_history_' + name))
        version = dict(id='p', object='prompt.version', version='1', created_at=1, definition=definition)
        self.assertFalse(errors(version, 'prompt_version'))
        for source in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'):
            paths = json.loads((ROOT/'docs'/source).read_bytes())['paths']
            for endpoint in ('/v1/prompts', '/v1/prompts/{prompt_id}/versions'):
                post = paths[endpoint]['post']
                headers = [p['name'] for p in post['parameters'] if p['in'] == 'header']
                self.assertEqual(headers.count('OpenAI-Beta'), 1)
                self.assertFalse(any(p['name'] == 'beta' for p in post['parameters']))
                body = post['requestBody']['content']['application/json']
                self.assertEqual(set(body['x-q4t-selector-schemas']), {'default', 'responses_multi_agent=v1'})

    def test_closed_mutations_and_revision_bounds(self):
        definition = dict(request=dict(instructions='Answer {{who}}',
            input=[dict(role='user', content='{{question}}')]),
            variables=dict(who='string', question='input_text'))
        self.assertFalse(errors(dict(definition=definition), 'prompt_create'))
        self.assertFalse(errors(dict(definition=definition, expected_revision=1), 'prompt_append'))
        self.assertFalse(errors(dict(default_version='2', expected_revision=1), 'prompt_select'))
        for revision in (None, 0, -1, 1.5, 9007199254740992):
            self.assertTrue(errors(dict(default_version='2', expected_revision=revision), 'prompt_select'))
        self.assertTrue(errors(dict(definition=definition, owner='other'), 'prompt_create'))
        definition['request']['store'] = False
        self.assertTrue(errors(dict(definition=definition), 'prompt_create'))

    def test_official_prompt_reference_typed_variables(self):
        for value in ('42', dict(type='input_text', text='42'),
            dict(type='input_image', image_url='data:image/png;base64,AA==', detail='auto'),
            dict(type='input_file', file_id='file_a')):
            request = dict(prompt=dict(id='prompt_a', version='1', variables=dict(x=value)))
            self.assertFalse(errors(request, 'response_create'))
        self.assertTrue(errors(dict(prompt=dict(id='prompt_a', variables=dict(x=42))), 'response_create'))

    def test_realtime_definition_on_create_append_and_read(self):
        samples = json.loads((ROOT/'tools/serve_realtime/prompt_definitions.json').read_bytes())
        self.assertEqual(set(samples), {'first', 'second', 'file', 'image', 'tool'})
        for name, definition in samples.items():
            with self.subTest(name=name):
                self.assertFalse(errors(dict(definition=definition), 'prompt_create'))
                self.assertFalse(errors(dict(definition=definition, expected_revision=2), 'prompt_append'))
                version = dict(id='prompt_1', object='prompt.version', version='2',
                               created_at=1, definition=definition)
                self.assertFalse(errors(version, 'prompt_version'))
                for mode in ('responses', 'unknown', None):
                    self.assertTrue(errors(dict(definition, api=mode), 'prompt_definition'))
                self.assertTrue(errors(dict(request=definition['request'],
                                            variables=definition['variables']), 'prompt_definition'))

    def test_session_and_response_fields_remain_distinct(self):
        def valid(api, **request):
            return not errors(dict(api=api, request=request, variables={}), 'prompt_definition')
        for n in (1, 4096, 'inf'):
            self.assertTrue(valid('realtime', max_output_tokens=n))
        for n in (0, 4097, 1.5, False, '1', None):
            self.assertFalse(valid('realtime', max_output_tokens=n))
        self.assertTrue(valid('responses', max_output_tokens=4097, temperature=0))
        self.assertFalse(valid('responses', max_output_tokens='inf'))
        self.assertTrue(valid('realtime', type='realtime', input=None, tracing=None,
                              audio=dict(input=dict(transcription=None, noise_reduction=None))))
        self.assertFalse(valid('responses', input=None))
        for request in (dict(type='transcription'), dict(audio=dict(input=dict(unknown=True))),
                        dict(output_modalities=['video']), dict(temperature=0), dict(prompt=None)):
            self.assertFalse(valid('realtime', **request))
        for mode in ('responses', 'realtime'):
            self.assertFalse(valid(mode, store=False))
            self.assertFalse(valid(mode, input=[dict(role='user', content='x')]*513))

    def test_request_credentials_do_not_belong_to_templates(self):
        mcp = dict(type='mcp', server_label='docs', server_url='https://example.test/mcp')
        for mode in ('responses', 'realtime'):
            def invalid(**request):
                return bool(errors(dict(api=mode, request=request, variables={}), 'prompt_definition'))
            self.assertFalse(invalid(tools=[mcp]))
            self.assertFalse(invalid(tools=[dict(mcp, headers={})]))
            self.assertFalse(invalid(tools=[dict(mcp, authorization='')]))
            for private in (dict(authorization='dummy'), dict(headers={'X-Test':'fixture'})):
                tools = [dict(mcp, **private)]
                self.assertTrue(invalid(tools=tools))
                self.assertTrue(invalid(input=[dict(type='additional_tools', role='developer', tools=tools)]))
                self.assertTrue(invalid(input=[dict(type='tool_search_output', call_id='s', tools=tools)]))
        for kind, field, label in [('shell', 'environment', 'container_auto'),
                                   ('code_interpreter', 'container', 'auto')]:
            policy = dict(type='allowlist', allowed_domains=['example.test'],
                          domain_secrets=[dict(domain='example.test', name='KEY', value='dummy')])
            tool = dict(type=kind, **{field: dict(type=label, network_policy=policy)})
            definition = dict(request=dict(tools=[tool]), variables={})
            self.assertTrue(errors(definition, 'prompt_definition'))
            self.assertFalse(errors(dict(tools=[tool]), 'response_create'))

    def test_paths_versions_and_query_identifiers(self):
        path = '/v1/prompts/{prompt_id}/versions/{version}'
        for source in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'):
            spec = json.loads((ROOT/'docs'/source).read_bytes())
            params = {p['name']: Draft202012Validator(p['schema'])
                      for p in spec['paths'][path]['get']['parameters']}
            self.assertTrue(params['prompt_id'].is_valid('p_1'))
            self.assertFalse(params['prompt_id'].is_valid('p_1\n'))
            for value in ('1', '123456789', '', '0', '01', '1\n', '1234567890'):
                expected = value in ('1', '123456789')
                self.assertEqual(params['version'].is_valid(value), expected)
                body = dict(default_version=value, expected_revision=1)
                self.assertEqual(not errors(body, 'prompt_select'), expected)
        self.assertTrue(errors(dict(after='id\n'), 'prompt_query'))

    def test_consumer_references_and_resolved_versions(self):
        valid = dict(id='p1', version='1', variables={'q':dict(type='input_text', text='{{x}}')})
        for kind in ('response_create', 'agent_history_response_create', 'realtime_session'):
            def ok(prompt):
                body = dict(prompt=prompt)
                if kind == 'realtime_session':
                    body['type'] = 'realtime'
                return not errors(body, kind)
            self.assertTrue(ok(valid))
            self.assertTrue(ok(None))
            self.assertTrue(ok(dict(id='p1', version=None, variables=None)))
            for change in (dict(id='a\n'), dict(id='x'*129), dict(id='é'), dict(version=''),
                           dict(version='01'), dict(version='1\n'), dict(variables={'x y':'a'}),
                           dict(variables={str(k):'a' for k in range(65)})):
                with self.subTest(kind=kind, change=change):
                    self.assertFalse(ok(dict(valid, **change)))
        self.assertFalse(errors(valid,'prompt_resolved'))
        self.assertTrue(errors(dict(id='p1'),'prompt_resolved'))
        self.assertTrue(errors(dict(valid,version=None),'prompt_resolved'))

    def test_actual_native_resources_response_and_events(self):
        path = Path(os.environ.get('Q4T_PROMPT_WIRE', str(ROOT/
            'docs/evidence/serve-prompt-output-fix-20261110/fixtures/prompt-wire.jsonl')))
        checked = 0
        for line in path.read_text().splitlines():
            value = json.loads(line)
            name = {'prompt': 'prompt_resource', 'prompt.version': 'prompt_version',
                    'prompt.deleted': 'prompt_deleted', 'list': 'prompt_list',
                    'response': 'response'}.get(value.get('object'))
            if 'sequence_number' in value:
                name = 'response_event'
            self.assertIsNotNone(name)
            failure = errors(value, name)
            self.assertFalse(failure, [e.message for e in failure][:3])
            checked += 1
        self.assertGreater(checked, 10)
        output = os.environ.get('Q4T_TEST_OUTPUT_DIR')
        if output:
            (Path(output)/'prompt-wire-review.json').write_text(json.dumps(dict(checked=checked))+'\n')


if __name__ == '__main__':
    unittest.main()
