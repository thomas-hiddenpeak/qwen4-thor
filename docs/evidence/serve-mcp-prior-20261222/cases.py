"""Build read-only SDK cases from approved and denied project records."""
from copy import deepcopy
from pathlib import Path
import json
import runpy

ROOT = Path(__file__).resolve().parents[1]
source = runpy.run_path(str(ROOT / 'serve-mcp-approval-correlation-20261216/scenarios.py'))


def tool_failure(call, text):
    content = [dict(type='text', text=text)]
    call.update(status='failed', output=json.dumps(dict(isError=True, content=content)),
                error=dict(type='mcp_tool_execution_error', content=content))


def cases(review=False):
    base = source['rows']()
    for outcome in (('approved',) if review else ('approved', 'denied')):
        approval = outcome == 'approved'
        variants = ('same', 'projection', 'prior-partial', 'unrelated', 'id', 'arguments',
                     'target', 'receipt', 'failed-turn', 'incomplete-turn',
                     'status' if approval else 'legacy')
        if review:
            variants = ('output', 'error', 'legacy-error', 'output-changed', 'error-changed', 'null-output')
        for name in variants:
            sample = base[outcome + '/json/ok']
            body, response = deepcopy(sample['request']), json.loads(sample['saved'])
            for record in (body, response):
                server, = record['tools']
                assert not set(server).intersection(('authorization', 'headers', 'tunnel_id'))
                server['server_url'] = 'https://q4t.invalid/mcp'
            call = response['output'][0]
            prior = deepcopy(call)
            decision, = body['input']
            first = dict(decision, id='decision', request_id=prior['approval_request_id'], reason='original')
            decision['reason'] = 'readback'
            if review:
                tool_failure(prior, 'A')
                tool_failure(call, 'B' if name.endswith('-changed') else 'A')
                if name == 'null-output':
                    prior['output'] = None
                else:
                    del prior['error' if name.startswith('output') else 'output']
                    if name == 'legacy-error':
                        prior['error'] = json.dumps(prior['error'])
            elif name == 'projection':
                del prior['output' if approval else 'error']
            elif name == 'legacy':
                prior['error'] = json.dumps(prior['error'])
            elif name == 'prior-partial':
                prior.update(status='incomplete', output=None, error=None)
            elif name == 'unrelated':
                prior.update(id='unrelated', approval_request_id='other')
            elif name == 'id':
                call['id'] = 'mcp_changed'
            elif name == 'arguments':
                prior['arguments'] += ' '
            elif name == 'target':
                prior['name'] = 'other_tool'
            elif name == 'status':
                call.update(status='failed', output=None, error=dict(type='http_error', code=503, message='busy'))
            elif name in ('receipt', 'failed-turn', 'incomplete-turn'):
                if approval:
                    call['output'] = 'different result'
                else:
                    call['error']['content']['message'] = 'different denial'
            if name in ('failed-turn', 'incomplete-turn'):
                response.update(status=name.split('-')[0], completed_at=None)
                if name == 'failed-turn':
                    response['error'] = dict(code='server_error', message='busy')
                else:
                    response['incomplete_details'] = dict(reason='max_output_tokens')
            history = dict(inherited=dict(previous_response_id=body['previous_response_id'], items=[first, prior]))
            frames = source['stream'](response)
            frames[0]['response'] = dict(response, status='in_progress', output=[], usage=None,
                                         completed_at=None, error=None, incomplete_details=None)
            frames[-1]['type'] = 'response.' + response['status']
            for mode in ('get', 'stream', 'suffix'):
                offset = 6 if mode == 'suffix' else 0
                wire = ''.join('data: ' + json.dumps(e) + '\n\n' for e in frames[offset:])
                for beta in (False, True):
                    label = '/'.join((outcome, name, mode, 'beta' if beta else 'ordinary'))
                    yield label, dict(request=dict(body, stream=mode != 'get'), rid=response['id'],
                                      beta=beta, mode=mode, history=history, reply=response, wire=wire)
