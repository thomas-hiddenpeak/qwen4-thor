"""Continue the recorded project lookup using an in-memory SDK transport."""
from copy import deepcopy
import gzip
import json
from pathlib import Path


def cases():
    data = json.loads(gzip.decompress(Path(__file__).with_name('source.json.gz').read_bytes()))
    out = {}
    for stage in ('first', 'later', 'registered'):
        for mode in ('get', 'key', 'resume'):
            for change in ('ok', 'name', 'arguments', 'async', 'page'):
                row = build(deepcopy(data), stage, mode, change)
                out['/'.join((stage, mode, change))] = row
    return out


def build(data, stage, mode, change):
    src = data['source']
    request, history, events = src['request'], src['history'], src['events']
    proof, = history['program_dispatches']
    before = history['inherited']
    user = before['items'][0]
    user.update(id='msg_0', status='completed', content=[dict(type='input_text', text=user['content'])])
    body = deepcopy(request)
    version = None
    if stage != 'later':
        parent, req, prior = proof['response'], proof['request'], None
        if stage == 'registered':
            req['prompt'] = dict(id='registry')
            parent['prompt'] = dict(id='registry', version='1')
            version = dict(id='registry', object='prompt.version', version='1',
                           definition=dict(variables={}, request=dict(tools=req.pop('tools'))))
    else:
        parent, req, prior = deepcopy(events[-1]['response']), request, deepcopy(history)
        before['previous_response_id'] = body['previous_response_id'] = parent['id']
        before['items'].extend([dict(request['input'][0], id='result_1', status='completed'), *parent['output']])
        body['input'] = src['submitted']['input']
        for event in events:
            if 'response' in event:
                event['response'].update(id='resp_third', previous_response_id=parent['id'])
                for item in event['response']['output']:
                    item.update(id='fc_last', call_id='call_last')
            elif 'item' in event:
                event['item'].update(id='fc_last', call_id='call_last')
            else:
                event['item_id'] = 'fc_last'
    if change in ('arguments', 'name', 'async'):
        value = dict(arguments='{"extra":1}', name='another_function', **{'async':True})[change]
        for event in events:
            if 'item' in event:
                event['item'][change] = value
            if 'response' in event:
                for item in event['response']['output']:
                    item[change] = value
            if event['type'].endswith('arguments.done'):
                event[change] = value
    final = events[-1]['response']
    receipt, = body['input']
    result = dict(receipt, id='result_final', status='completed')
    if change == 'page':
        result['output'] = '{"revision":999}'
    items = before['items'] + [result]
    pages = []
    for i in range(0, len(items), 3):
        batch = items[i:i+3]
        pages.append(dict(object='list', data=batch, first_id=batch[0]['id'], last_id=batch[-1]['id'],
                          has_more=i+3 < len(items)))
    source = dict(resource=parent, request=req, version=version, history=prior, results={receipt['call_id']:receipt['output']})
    reply = final
    if mode != 'get':
        start = 2 if mode == 'resume' else 0
        reply = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n'
                        for e in events[start:])
    return dict(source=source, before=before, body=body, proof=dict(call_ids=[receipt['call_id']]),
                mode=mode, rid=final['id'], reply=reply, prefix=events[:2], after=1, pages=pages,
                limit=3, budget=len(pages), calls=len(pages)+1, key='query-program-recovery',
                capabilities=data['capabilities'])
