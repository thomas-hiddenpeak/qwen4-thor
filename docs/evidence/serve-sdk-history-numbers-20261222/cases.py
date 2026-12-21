"""Local handoff after reading the history of a project lookup."""
from copy import deepcopy
from pathlib import Path
import json
import runpy

HERE = Path(__file__).resolve().parent
BASE = HERE.parent/'serve-mcp-prior-20261222'
MODES = ('control', 'score', 'catalog', 'receipt', 'number', 'owner', 'changed', 'get',
         'raw-get', 'raw-stream', 'legacy', 'raw-page')


def cases():
    for key, source in runpy.run_path(str(BASE/'cases.py'))['cases']():
        outcome, variant, mode, selector = key.split('/')
        if mode != 'stream' or variant != 'same':
            continue
        for route in ('item', 'page', 'input'):
            for edit in MODES:
                if edit.startswith('raw-') or edit == 'legacy':
                    if (edit == 'raw-page' and route != 'page') or (edit != 'raw-page' and route != 'input'):
                        continue
                row = deepcopy(source)
                request, reply = row['request'], row['reply']
                previous = request.pop('previous_response_id')
                if route == 'input':
                    request['previous_response_id'] = previous
                    origin = dict(previous_response_id=previous)
                else:
                    origin = dict(conversation='conv_q')
                    request['conversation'] = 'conv_q' if route == 'item' else dict(id='conv_q')
                    reply.update(previous_response_id=None, conversation=dict(id='conv_q'))
                decision, prior = row['history']['inherited']['items']
                proposal = {k: prior[k] for k in ('name', 'server_label', 'arguments')}
                proposal.update(type='mcp_approval_request', id=prior['approval_request_id'])
                history = [proposal, decision, prior]
                if edit == 'catalog':
                    schema = dict(type='object', properties=dict(score=dict(type='number', minimum=0.125)))
                    history.insert(0, dict(type='mcp_list_tools', server_label=prior['server_label'], id='list',
                                           tools=[dict(name=prior['name'], input_schema=schema)]))
                elif edit in ('receipt', 'changed', 'get', 'raw-get', 'raw-stream', 'legacy', 'raw-page'):
                    for item in (prior, reply['output'][0]):
                        code = 'busy' if outcome == 'approved' else 'mcp_approval_denied'
                        detail = dict(code=code, retry=0.25 if edit == 'changed' and item is prior else 0.5)
                        item.update(status='failed', output=None,
                                    error=dict(type='mcp_tool_execution_error', content=detail))
                    if route == 'input' and (selector == 'beta' or edit in ('raw-get', 'raw-stream', 'legacy')):
                        prior['error'] = json.dumps(prior['error'])
                        if edit == 'legacy':
                            prior['error'] = prior['error'].replace('0.5', '0.50000000000000001')
                elif edit != 'control':
                    scores = [dict(logprob=-0.25, token='x', bytes=[120], top_logprobs=[])]
                    part = dict(type='output_text', annotations=[], text='x', logprobs=scores)
                    history.insert(0, dict(type='message', id='m', role='assistant',
                                           status='completed', content=[part]))
                frames = [json.loads(f[6:]) for f in row['wire'].split('\n\n') if f]
                for event in frames:
                    if 'response' in event and route != 'input':
                        event['response'].update(previous_response_id=None, conversation=dict(id='conv_q'))
                    if event.get('item', {}).get('type') == 'mcp_call' and event['type'].endswith('.done'):
                        event['item'] = reply['output'][0]
                    if event['type'] == 'response.mcp_call.completed' and reply['output'][0]['status'] == 'failed':
                        event['type'] = 'response.mcp_call.failed'
                frames[-1]['response'] = reply
                request['stream'] = edit not in ('get', 'raw-get', 'raw-page', 'legacy')
                wire = ''.join('data: ' + json.dumps(e) + '\n\n' for e in frames[1:])
                yield '/'.join((route, outcome, edit, selector)), dict(
                    request=request, rid=reply['id'], beta=row['beta'], prefix=frames[:1] if edit == 'changed' else frames[:6], wire=wire,
                    reply=reply, origin=origin, items=history, route=route, edit=edit)


def transport(row):
    """Exact GET path, query and returned public view for each read."""
    route, items = row['route'], row['items']
    beta = dict(beta='true') if row['beta'] else {}
    for i, item in enumerate(items):
        query = {'include': 'message.output_text.logprobs'}
        path = '/v1/conversations/conv_q/items'
        if route == 'item':
            yield path + '/' + item['id'], query, item
            continue
        query.update(order='asc', limit='1')
        if i:
            query.update(after=items[i-1]['id'])
        if route == 'input':
            path = '/v1/responses/' + row['origin']['previous_response_id'] + '/input_items'
            query.update(beta)
        yield path, query, dict(object='list', data=[item], first_id=item['id'],
                                 last_id=item['id'], has_more=i+1 < len(items))
    stream = row['request']['stream']
    query = dict(beta, starting_after='0', stream='true') if stream else beta
    yield '/v1/responses/' + row['rid'], query, row['wire'] if stream else row['reply']
