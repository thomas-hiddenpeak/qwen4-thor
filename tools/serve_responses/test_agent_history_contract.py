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
