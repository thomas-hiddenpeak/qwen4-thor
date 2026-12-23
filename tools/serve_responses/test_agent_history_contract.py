"""Check named Responses history independently of the stable SDK schema."""
import json
import unittest

from tools.serve_responses.test_contract import ROOT, errors


class AgentHistoryContract(unittest.TestCase):
    def test_named_history_and_stable_requests(self):
        call = dict(type='multi_agent_call', action='list_agents',
                    call_id='call_1', arguments='{}')
        result = dict(type='multi_agent_call_output', action='list_agents',
                      call_id='call_1', output=[dict(type='output_text',
                      annotations=[], text='37')])
        for name in ('response_create', 'input_tokens_request', 'response_compact'):
            with self.subTest(name=name):
                body = dict(model='qwen3.8-flash-next', input=[call, result])
                self.assertFalse(errors(body, 'agent_history_'+name))
                self.assertTrue(errors(body, name))
                body['input'] = [dict(call, action='other'), result]
                self.assertTrue(errors(body, 'agent_history_'+name))

    def test_compact_output_preserves_identified_submitted_items(self):
        call = dict(id='a', type='multi_agent_call', action='list_agents',
                    call_id='c', arguments='{}')
        result = dict(id='r', type='multi_agent_call_output', action='list_agents',
                      call_id='c', output=[dict(type='output_text', text='37')])
        message = dict(id='m', type='message', role='assistant', status='completed',
                       agent={'agent_name':'root/reader'},
                       content=[dict(type='output_text', text='37', annotations=[])])
        seal = dict(type='compaction', id='s', encrypted_content='q4tc1:s:q4t1:value')
        body = dict(id='resp_c', object='response.compaction', created_at=1,
                    output=[call, message, result, seal], usage=dict(
                        input_tokens=2, output_tokens=1, total_tokens=3,
                        input_tokens_details={'cached_tokens':0, 'cache_write_tokens':0},
                        output_tokens_details={'reasoning_tokens':0}))
        self.assertFalse(errors(body, 'agent_compacted_response'))
        self.assertTrue(errors(body, 'compacted_response'))
        self.assertFalse(errors(dict(body, output=[seal]), 'agent_compacted_response'))
        for bad in (dict(call, id=None), dict(result, id=''), dict(result, status='completed'),
                    {k:v for k,v in call.items() if k != 'id'}, dict(message, role='user'),
                    dict(result, output=[dict(result['output'][0], logprobs=[])])):
            with self.subTest(bad=bad):
                self.assertTrue(errors(dict(body, output=[bad, seal]), 'agent_compacted_response'))
        for file in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'):
            spec = json.loads((ROOT/'docs'/file).read_text())
            op = spec['paths']['/v1/responses/compact']['post']
            media = op['responses']['200']['content']['application/json']
            choices = media['x-q4t-selector-schemas']
            self.assertEqual(media['schema'], choices['responses_multi_agent=v1'])
            self.assertEqual(choices['default']['$ref'].split('/')[-1], 'compacted_response')
            self.assertEqual(media['schema']['$ref'].split('/')[-1], 'agent_compacted_response')

    def test_multi_agent_selector_only_on_responses(self):
        responses = {
            ('/v1/responses', 'post'), ('/v1/responses/compact', 'post'),
            ('/v1/responses/input_tokens', 'post'),
            ('/v1/responses/{response_id}', 'get'),
            ('/v1/responses/{response_id}', 'delete'),
            ('/v1/responses/{response_id}/cancel', 'post'),
            ('/v1/responses/{response_id}/input_items', 'get')}
        # Other products require distinct selectors on the same header.
        for file in ('serve-openapi-v1.json', 'serve-openapi-bundle-v1.json'):
            spec = json.loads((ROOT/'docs'/file).read_text())
            advertised = set()
            for path, methods in spec['paths'].items():
                for method, op in methods.items():
                    if not isinstance(op, dict):
                        continue
                    params = op.get('parameters', [])
                    headers = [p for p in params if p.get('name') == 'OpenAI-Beta']
                    if not headers:
                        continue
                    with self.subTest(file=file, path=path, method=method):
                        self.assertEqual(len(headers), 1)
                        field = headers[0]
                        self.assertEqual(field['in'], 'header')
                        if (path, method) in responses:
                            self.assertIs(field['required'], False)
                            self.assertEqual(field['example'], 'responses_multi_agent=v1')
                            self.assertEqual(field['schema'], {'type': 'string'})
                            beta, = (p for p in params if p.get('name') == 'beta')
                            self.assertEqual(beta['in'], 'query')
                            self.assertIs(beta['required'], False)
                            self.assertEqual(beta['schema'], {'type': 'string', 'enum': ['true']})
                            advertised.add((path, method))
                        else:
                            self.assertIs(field['required'], True)
                            if path.startswith('/v1/chatkit/'):
                                self.assertEqual(field['schema']['const'], 'chatkit_beta=v1')
                            else:
                                family = path.split('/')[2]
                                token = {'threads':'assistants=v2', 'assistants':'assistants=v2',
                                         'agents':'agents=v1', 'vaults':'agents=v1'}[family]
                                self.assertEqual(field['example'], token)
                                self.assertRegex(token, field['schema']['pattern'])
                                self.assertNotRegex('responses_multi_agent=v1', field['schema']['pattern'])
            self.assertEqual(advertised, responses)
