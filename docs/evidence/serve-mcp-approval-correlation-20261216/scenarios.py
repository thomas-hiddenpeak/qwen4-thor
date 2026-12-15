"""Rebuild fixtures from project MCP records. Never replay the original endpoint or credentials."""
from copy import deepcopy
import json
from pathlib import Path
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2] if HERE.parent.name == 'evidence' else HERE.parents[1]
WIRE = ROOT / 'docs/evidence/serve-mcp-business-20261116/business.tar.gz'


def rows():
    cases = {}
    with tarfile.open(WIRE) as data:
        def load(name):
            def read(suffix):
                return data.extractfile('business-02/' + name + '.' + suffix).read().decode()
            body = json.loads(read('request.json'))['request']
            for tool in body['tools']:
                for key in ('authorization', 'headers', 'server_url', 'tunnel_id'):
                    tool.pop(key, None)
            return body, read('wire')

        for result, origin in [('approved', 'approval'), ('denied', 'approval-for-denial')]:
            req, wire = load(result)
            initial, prior = load(origin)
            saved, previous = json.loads(wire), json.loads(prior)
            proposal = previous['output'][-1]
            call = saved['output'][0]
            assert req['previous_response_id'] == saved['previous_response_id'] == previous['id']
            assert req['input'][0]['approval_request_id'] == proposal['id'] == call['approval_request_id']
            assert all(call[k] == proposal[k] for k in ('server_label', 'name', 'arguments'))
            assert req['input'][0]['approve'] == (result == 'approved')
            for mode in ('json', 'sse', 'suffix', 'lookup', 'prefix'):
                labels = ['ok', 'arguments', 'tool', 'server', 'inline', 'inline_bad']
                if mode == 'json':
                    labels.extend(['alias', 'wrong_alias', 'repeat_decision', 'missing', 'repeat', 'wrong_proposal'])
                    if result == 'denied':
                        labels.extend(['transport_failure', 'unknown', 'legacy'])
                    else:
                        labels.extend(['unexpected_denial', 'failed', 'in_progress', 'changed_choice'])
                for label in labels:
                    body = deepcopy(req)
                    current = deepcopy(saved)
                    receipt = current['output'][0]
                    decision = body['input'][0]
                    inline = label.startswith('inline')
                    if inline:
                        # Carry complete visible history once, without a second stored reference.
                        del body['previous_response_id']
                        current['previous_response_id'] = None
                        body['input'] = [dict(role='user', content=initial['input']), *previous['output'], decision]
                    if label in ('arguments', 'inline_bad'):
                        receipt['arguments'] = call['arguments'].replace('"line_count":3', '"line_count":4')
                        assert receipt['arguments'] != call['arguments']
                    elif label == 'tool':
                        body['tools'][0].pop('allowed_tools', None)
                        receipt['name'] = 'other_read'
                    elif label == 'server':
                        receipt['server_label'] = 'other'
                    elif label in ('alias', 'wrong_alias'):
                        decision['request_id'] = proposal['id'] if label == 'alias' else 'other'
                    elif label == 'repeat_decision':
                        body['input'].append(deepcopy(decision))
                    elif label == 'missing':
                        current['output'].pop(0)
                    elif label == 'repeat':
                        current['output'].insert(1, dict(receipt, id='mcp_duplicate'))
                        body['max_tool_calls'] = current['max_tool_calls'] = 2
                    elif label == 'wrong_proposal':
                        decision['approval_request_id'] = receipt['approval_request_id'] = 'mcpr_unrelated'
                    elif label == 'transport_failure':
                        receipt['error'] = dict(type='http_error', code=503, message='offline')
                    elif label == 'legacy':
                        receipt['error'] = json.dumps(receipt['error'])
                    elif label in ('unknown', 'failed', 'unexpected_denial'):
                        code = 'mcp_approval_denied' if label == 'unexpected_denial' else 'mcp_result_unknown'
                        err = dict(type='mcp_tool_execution_error', content=dict(code=code, message='error'))
                        receipt.update(status='failed', error=err, output=None)
                    elif label == 'in_progress':
                        receipt.update(status='in_progress', error=None, output=None)
                    elif label == 'changed_choice':
                        decision['approve'] = 'true'
                    if mode != 'json':
                        body['stream'] = True
                    valid = label in ('ok', 'inline', 'alias', 'legacy', 'failed')
                    case = dict(id=saved['id'], prior=prior, initial=initial, request=body, inline=inline,
                                saved=wire if current == saved else json.dumps(current), mode=mode, valid=valid)
                    if mode != 'json':
                        events = stream(current)
                        frames = {'sse': events, 'suffix': events[6:], 'lookup': events[:1], 'prefix': events[:2]}
                        case['stream'] = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n'
                                                 for e in frames[mode])
                    cases['/'.join((result, mode, label))] = case
    return cases


def stream(resource):
    # Synthesize only the envelope and fragmentation around the recorded JSON.
    call, message = resource['output']
    part, = message['content']
    key = 'text' if part['type'] == 'output_text' else 'refusal'
    extra = dict(logprobs=[]) if key == 'text' else {}
    field = dict(item_id=message['id'], output_index=1, content_index=0)
    entry = dict(item_id=call['id'], output_index=0)
    start = dict(call, output=None, error=None, status='in_progress')
    events = [
        dict(type='response.created', response=dict(id=resource['id'])),
        dict(type='response.output_item.added', output_index=0, item=start),
        dict(type='response.mcp_call.in_progress', **entry),
        dict(type='response.mcp_call_arguments.done', arguments=call['arguments'], **entry),
        dict(type='response.mcp_call.' + call['status'], **entry),
        dict(type='response.output_item.done', output_index=0, item=call),
        dict(type='response.output_item.added', output_index=1, item=dict(message, status='in_progress', content=[])),
        dict(type='response.content_part.added', part=dict(part, **{key: ''}), **field),
        dict(type='response.' + part['type'] + '.delta', delta=part[key], **field, **extra),
        dict(type='response.' + part['type'] + '.done', **{key: part[key]}, **field, **extra),
        dict(type='response.content_part.done', part=part, **field),
        dict(type='response.output_item.done', output_index=1, item=message),
        dict(type='response.completed', response=resource)]
    for n, event in enumerate(events):
        event['sequence_number'] = n
    return events
