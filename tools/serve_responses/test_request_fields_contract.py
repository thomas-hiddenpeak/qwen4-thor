"""Check frozen SDK defaults against the public schema, independently of C++."""
import hashlib
import json
import unittest

from tools.serve_responses.test_contract import ROOT, SCHEMA, errors, resolve


class RequestFieldsContract(unittest.TestCase):
    def test_omitted_reasoning_is_output_only_and_never_contains_text(self):
        response = dict(id='resp_1', object='response', created_at=42, model='cpu',
                        output=[], error=None, incomplete_details=None, instructions=None,
                        access_programs=None, metadata={}, parallel_tool_calls=True,
                        temperature=0, tool_choice='auto', tools=[], top_p=1)
        receipt = dict(id='rs_a', type='reasoning', action='removed', reason='turn_boundary')
        projection = dict(response, input_transformations=[receipt])
        for kind in ('response', 'agent_response'):
            self.assertFalse(errors(response, kind))
            self.assertFalse(errors(projection, kind))
            for invalid in (None, [], [dict(receipt, text='private')], [dict(receipt, id='')],
                            [dict(receipt, action='kept')], [dict(receipt, reason='model_mismatch')],
                            [dict(receipt, type='message')], [dict(receipt, id=None)]):
                self.assertTrue(errors(dict(response, input_transformations=invalid), kind))
            event = dict(type='response.completed', response=projection, sequence_number=3)
            self.assertFalse(errors(event, kind + '_event'))
        for kind in ('response_create', 'agent_history_response_create'):
            self.assertTrue(errors(dict(input='hi', input_transformations=[receipt]), kind))

    def test_request_id_and_model_boundaries_match_the_envelope(self):
        request = dict(input='hello\n', request_id='id_1', cancel_token='a' * 64)
        for kind in ('response_create', 'agent_history_response_create'):
            self.assertFalse(errors(dict(request, model='a' * 256), kind))
            for change in (dict(model=''), dict(model='a' * 257), dict(model='alias\n'),
                           dict(request_id='id_1\n'), dict(request_id='chatcmpl-auto-a'),
                           dict(request_id='cmpl-auto-a'), dict(cancel_token='a' * 64 + '\n')):
                with self.subTest(kind=kind, change=change):
                    self.assertTrue(errors(dict(request, **change), kind))

    def test_complete_sdk_null_and_tier_vectors_match_schema(self):
        fixture = json.loads((ROOT / 'tests/fixtures/responses_fields/sdk_vectors.json').read_text())
        graph = (ROOT / 'docs/evidence/serve-input-tokens-cpu-20261110/application-types.json').read_bytes()
        self.assertEqual(hashlib.sha256(graph).hexdigest(), fixture['graph_sha256'])
        self.assertEqual(fixture['graph_sha256'], SCHEMA['x-q4t']['type_graph_sha256'])
        self.assertEqual(fixture['sources_sha256'], json.loads(graph)['sources_sha256'])
        for source, digest in fixture['sources_sha256'].items():
            self.assertEqual(SCHEMA['x-q4t']['sources_sha256'][source], digest)
        vectors = fixture['vectors']
        self.assertEqual(len(vectors), 44)
        properties = resolve(SCHEMA['$defs']['response_create'])['properties']
        later_fields = {'image', 'personality', 'seed', 'request_id', 'cancel_token',
                        'request_timeout_ms', 'q4t_audio', 'q4t_replay_only',
                        'background_options'}
        self.assertEqual({r['name'][:-5] for r in vectors
                          if r['name'].endswith('-null') and '.' not in r['name']},
                         set(properties) - later_fields)
        for row in vectors:
            with self.subTest(row=row['name']):
                expected = row.get('wire_accepted', row['accepted'])
                self.assertEqual(not errors(row['request'], 'response_create'), expected)

    def test_response_create_defaults_on_stable_and_agent_requests(self):
        expected = dict(store=True, background=False, stream=False,
                        parallel_tool_calls=True, temperature=1, top_p=1,
                        conversation=None, service_tier='auto', truncation='disabled')
        for name in ('response_create', 'agent_history_response_create'):
            properties = resolve(SCHEMA['$defs'][name])['properties']
            with self.subTest(name=name):
                actual = {key: properties[key]['default'] for key in expected}
                self.assertEqual(json.dumps(actual), json.dumps(expected))
                self.assertEqual(errors(dict(input='Hello', **actual), name), [])

    def test_background_windows_are_http_create_only(self):
        for name in ('response_create', 'agent_history_response_create'):
            options = resolve(SCHEMA['$defs'][name])['properties']['background_options']
            self.assertEqual(options['properties']['completion_window']['default'], 'soonest')
            for value in ({}, dict(continuation_id='job/甲'), dict(completion_window='soonest')):
                self.assertFalse(errors(dict(input='hi', stream=True, background_options=value), name))
            for window in ('2h', '8h'):
                request = dict(input='hi', background=True, background_options=dict(
                    continuation_id='job/乙', completion_window=window))
                self.assertFalse(errors(request, name))
                for tier in (None, 'auto', 'default'):
                    for stream in (False, None):
                        self.assertFalse(errors(dict(request, stream=stream, service_tier=tier), name))
                for change in [dict(background=None), dict(background=False), dict(stream=True),
                               *(dict(service_tier=tier) for tier in
                                 ('priority', 'flex', 'fast', 'ultrafast', 'scale'))]:
                    self.assertTrue(errors(dict(request, **change), name))
                del request['background']
                self.assertTrue(errors(request, name))
            for invalid in (None, [], True, dict(unknown='x'), dict(continuation_id=None),
                            dict(continuation_id=3), dict(completion_window=None),
                            dict(completion_window='24h')):
                self.assertTrue(errors(dict(input='hi', background=True, background_options=invalid), name))
        for name in ('response', 'response_compact', 'input_tokens_request'):
            self.assertNotIn('background_options', resolve(SCHEMA['$defs'][name])['properties'])

    def test_native_audio_is_explicit_and_create_only(self):
        for kind in ('response_create', 'agent_history_response_create'):
            for voice in ('Ryan', {'id': 'voice_owned'}):
                self.assertEqual(errors(dict(input='hi', q4t_audio=dict(
                    format='pcm16', voice=voice)), kind), [])
            for bad in (None, {}, {'format': 'mp3', 'voice': 'Ryan'},
                        {'format': 'pcm16', 'voice': ''},
                        {'format': 'pcm16', 'voice': {'id': 'x', 'extra': 0}}):
                self.assertTrue(errors(dict(input='hi', q4t_audio=bad), kind))
        for kind in ('input_tokens_request', 'response_compact'):
            self.assertTrue(errors(dict(model='base', input='hi', q4t_audio=dict(
                format='pcm16', voice='Ryan')), kind))

    def test_saved_prompt_does_not_supply_create_defaults(self):
        definition = resolve(SCHEMA['$defs']['prompt_responses_definition'])
        properties = definition['properties']['request']['properties']
        for key in ('temperature', 'top_p', 'parallel_tool_calls', 'truncation'):
            self.assertNotIn('default', properties[key])

    def test_default_stop_and_bias_on_all_completion_inputs(self):
        bundle = json.loads((ROOT / 'docs/serve-openapi-bundle-v1.json').read_bytes())
        for family in ('chat', 'vision', 'completion'):
            name = f'serve-{family}-request-v1.schema.json'
            standalone = json.loads((ROOT / 'docs' / name).read_bytes())
            for document in (standalone, bundle['components']['schemas'][name]):
                with self.subTest(schema=name):
                    for field in ('stop', 'logit_bias'):
                        self.assertIsNone(document['properties'][field]['default'])

    def test_nullable_user_on_stable_and_agent_wire(self):
        for kind in ('response_create', 'agent_history_response_create'):
            with self.subTest(kind=kind):
                self.assertTrue(resolve(SCHEMA['$defs'][kind])['properties']['user']['deprecated'])
                for user in (None, 'client'):
                    self.assertEqual(errors(dict(input='hi', user=user), kind), [])
                for user in (42, False, [], {}):
                    self.assertTrue(errors(dict(input='hi', user=user), kind))

    def test_count_compact_and_create_keep_distinct_null_contracts(self):
        count = dict(input=None, model=None, text=None, tools=None, tool_choice=None)
        self.assertEqual(errors(count, 'input_tokens_request'), [])
        self.assertTrue(errors(count, 'response_create'))
        compact = dict(model=None, input=None, prompt_cache_options=None, service_tier='fast')
        self.assertEqual(errors(compact, 'response_compact'), [])
        self.assertTrue(errors(compact, 'response_create'))
        self.assertEqual(errors(dict(instructions='Answer briefly.'), 'response_create'), [])


if __name__ == '__main__':
    unittest.main()
