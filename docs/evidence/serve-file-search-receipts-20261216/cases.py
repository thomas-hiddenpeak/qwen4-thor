"""Use unmodified native file-search results as controls, then alter one fact."""
from copy import deepcopy
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
CPU = HERE.parent / 'serve-responses-file-search-cpu-20261112/native-file-search-sdk'
DEVICE = HERE.parent / 'serve-file-search-business-20261112'
SELECT = ['file_search_call.results']


def cases():
    rows = {}

    def add(name, body, response, events=None, *, get=None, fallback=False, valid=True, resume=False):
        assert name not in rows
        rows[name] = deepcopy(dict(request=dict(body, stream=events is not None),
                                   response=response, events=events, get=get,
                                   fallback=fallback, resume=resume, valid=valid))

    def read(p):
        return json.loads(p.read_bytes())

    def stream(p):
        return [json.loads(line[5:]) for line in p.read_bytes().splitlines() if line.startswith(b'data: {')]

    for key in ['hidden', 'included']:
        q = read(CPU / (key + '.request.json'))
        resource = read(CPU / (key + '.json'))
        events = stream(CPU / (key + '.wire'))
        assert events[-1]['response'] == resource
        q.setdefault('model', resource['model'])
        add(key + '-json', q, resource)
        add(key + '-sse', q, resource, events)
    # The final iteration selected full results.
    assert events[6]['type'] == 'response.output_item.done'
    assert events[6]['item'] == resource['output'][0]
    hidden = dict(q, include=[])
    redacted = deepcopy(resource)
    redacted['output'][0]['results'] = None
    add('get-select', hidden, resource, get=SELECT)
    add('get-hide', q, redacted, get=[])
    add('get-stream-select', hidden, resource, events, get=SELECT)
    add('get-suffix', q, resource, events[2:], get=SELECT, resume=True)
    add('lost-terminal', q, resource, events[:7], get=SELECT, fallback=True)
    add('get-leaked', q, resource, get=[], valid=False)
    add('get-lost', hidden, redacted, get=SELECT, valid=False)
    add('create-leaked', hidden, resource, valid=False)
    add('create-lost', q, redacted, valid=False)
    add('unannounced', dict(q, tools=[], tool_choice='auto'), resource, valid=False)
    add('undeclared', dict(q, tools=[], tool_choice='auto'),
        dict(resource, tools=[], tool_choice='auto'), valid=False)
    original = read(DEVICE / 'included.wire')
    body = read(DEVICE / 'included.request.json')['request']
    add('thor-json', body, original)
    add('thor-get', dict(body, include=[]), original, get=SELECT)
    real = stream(DEVICE / 'hidden.wire')
    add('thor-stream', read(DEVICE / 'hidden.request.json')['request'], real[-1]['response'], real)
    assert len(original['output'][0]['results']) == 2
    for key, value in [('file_id', 'file_other'), ('filename', 'different.md'), ('index', 1)]:
        changed = deepcopy(original)
        changed['output'][1]['content'][0]['annotations'][0][key] = value
        add('thor-citation-' + key, body, changed, valid=False)
    for tag, field, value in [('file', 'file_id', 'wrong'), ('name', 'filename', ''),
                              ('text', 'text', ''), ('score', 'score', 1.01),
                              ('attributes', 'attributes', {'rank': []})]:
        changed = deepcopy(original)
        changed['output'][0]['results'][0][field] = value
        add('thor-bad-' + tag, body, changed, valid=False)
    for tag, field, value in [('empty-query', 'queries', []), ('oversized-query', 'queries', ['界' * 21846]),
                              ('too-many-queries', 'queries', ['x'] * 17), ('missing-hits', 'results', None)]:
        changed = deepcopy(original)
        changed['output'][0][field] = value
        add('thor-bad-' + tag, body, changed, valid=False)
    for tag, limits in [('count', dict(max_num_results=1)),
                        ('threshold', dict(ranking_options=dict(score_threshold=0.999)))]:
        narrowed = dict(body, tools=[dict(body['tools'][0], **limits)])
        add('thor-limit-' + tag, narrowed, original, valid=False)
    for tag in ('queries', 'text', 'score', 'file_id', 'filename', 'attributes'):
        changed = deepcopy(events)
        item = changed[6]['item']
        if tag == 'queries':
            item['queries'] = ['different query']
        else:
            item['results'][0][tag] = {'text': 'unrelated passage', 'score': 0.75,
                'file_id': 'file_other', 'filename': 'unrelated.md', 'attributes': {'key': 'other'}}[tag]
        add('sse-' + tag, q, resource, changed, valid=False)
        add('lookup-' + tag, q, resource, changed[:7], get=SELECT, fallback=True, valid=False)
        add('resume-' + tag, q, resource, changed[2:], get=SELECT, resume=True, valid=False)
    return rows
