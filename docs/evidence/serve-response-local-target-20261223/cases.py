"""Reuse the bounded program lookup. Do not change a saved application request."""
from copy import deepcopy
import gzip
import json
from pathlib import Path


def cases():
    source = json.loads(gzip.decompress(Path(__file__).with_name('source.json.gz').read_bytes()))
    result = {}
    for method in ('get','get_stream','key','unknown','key_stream','unknown_stream','resume','cancel'):
        for change in ('valid','template','override','previous','origin','proof','version','value','missing'):
            result[method+'/'+change] = make(deepcopy(source), method, change)
    return result


def make(source, method, change):
    src = source['source']
    body, history, events = src['request'], src['history'], src['events']
    user = history['inherited']['items'][0]
    user.update(id='msg_0', status='completed', content=[dict(type='input_text', text=user['content'])])
    proof, = history['program_dispatches']
    proof['response_id'] = proof['response']['id'] = 'resp_initial'
    body['stream'] = method.endswith('_stream') or method == 'resume'
    body.pop('tool_choice')
    if not body['stream']:
        body.pop('stream_options')
    version = None
    if change in ('template', 'override', 'version'):
        proof['request']['prompt'] = dict(id='p')
        proof['response']['prompt'] = dict(id='p',version='1')
        tools = proof['request'].pop('tools')
        proof['prompt_version'] = dict(id='p', version='2' if change == 'version' else '1',
            object='prompt.version', definition=dict(variables={}, request=dict(tools=tools)))
    if change == 'override':
        body['prompt'] = dict(id='live')
        version = dict(id='live', version='2', object='prompt.version',
                       definition=dict(variables={}, request=dict(tools=[])))
    if change == 'proof':
        proof['response_id'] = 'resp_other'
    if change == 'value':
        body['input'][0]['output'] = '{"revision":"792"}'
    if change == 'missing':
        body['input'] = [dict(type='item_reference', id='unavailable')]
    if method == 'cancel':
        body['background'] = True
    for event in events:
        if 'response' not in event:
            continue
        response = event['response']
        response['tool_choice'] = 'auto'
        if version:
            response['prompt'] = dict(id='live',version='2')
        if method == 'cancel':
            response['background'] = True
        if change == 'previous':
            response['id'] = body['previous_response_id']
        if change == 'origin':
            response['id'] = 'resp_initial'
    terminal = events[-1]['response']
    rid = None if method.startswith('unknown') else terminal['id']
    reply = terminal
    if method in ('key_stream','unknown_stream','resume'):
        frames = events[2:] if method == 'resume' else events
        reply = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n'
                        for e in frames)
    return dict(method=method, body=body, history=history, rid=rid, reply=reply, template=version,
                capabilities=source['capabilities'])
