"""Build controlled variants directly from three recorded project lookups."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import tarfile

ARCHIVE = Path(__file__).resolve().parents[1]


def samples():
    with tarfile.open(ARCHIVE/'serve-async-business-20261113/business.tar.gz') as source:
        for kind in ('function', 'custom'):
            prefix = 'business-02/'+kind+'-call'
            body = json.load(source.extractfile(prefix+'.request.json'))['request']
            yield kind+'/native', body, source.extractfile(prefix+'.wire').read().decode()
    path = ARCHIVE/'serve-program-choice-20261216/http.json.gz'
    answer = json.loads(gzip.decompress(path.read_bytes()))['answer']
    yield 'query/structured', answer['request'], answer['body']


def wire(events):
    return ''.join('event: '+e['type']+'\r\ndata: '+json.dumps(e)+'\r\n\r\n' for e in events)


def fixtures():
    rows = {}
    for family, body, raw in samples():
        events = [json.loads(s[6:]) for s in raw.splitlines() if s.startswith('data: {')]
        assert [e['sequence_number'] for e in events] == list(range(len(events)))
        assert [e['type'] for e in events if 'response' in e] == [
            'response.created', 'response.in_progress', 'response.completed']
        output = events[-1]['response']['output']
        calls = [x['call_id'] for x in output if x['type'] in ('function_call','custom_tool_call')]
        assert len(calls) == int('/native' in family)

        def add(label, request, flow, routes, *, invalid=False, index=-1):
            final = flow[-1]['response']
            for route in routes:
                mode = dict(suffix='stream', eof='lookup', live='lookup').get(route, route)
                data = raw if label == 'original' else wire(
                    flow[2:] if route == 'suffix' else flow[:-1] if route == 'eof' else flow)
                sent = dict(request, stream=False) if mode == 'key-json' else request
                for beta in (False, True):
                    name = '/'.join((family, label, route, 'beta' if beta else 'ordinary'))
                    assert name not in rows
                    rows[name] = dict(body=sent, beta=beta, rid=final['id'], calls=calls,
                                      after=1 if route == 'suffix' else None, wire=data,
                                      saved=json.dumps(final), last=len(flow)-1, mode=mode,
                                      invalid=invalid, index=index, route=route)

        add('original', body, events, ('stream', 'get'))
        for key, default, wrong in [('tool_choice','auto','none'), ('parallel_tool_calls',True,False),
                                    ('max_tool_calls',None,2)]:
            for explicit in ((False,) if key == 'tool_choice' else (False, True)):
                label = key+('/null/' if explicit else '/omitted/')
                request = dict(body)
                request.pop(key, None)
                if explicit:
                    request[key] = None
                base = deepcopy(events)
                for event in base:
                    if 'response' in event:
                        event['response'][key] = default
                routes = ('get', 'stream', 'suffix', 'key-json', 'key-stream')
                add(label+'match', request, base, routes)
                for variant, i in [('created',0), ('progress',1), ('changed',-1), ('missing',-1)]:
                    flow = deepcopy(base)
                    target = flow[i]['response']
                    if variant == 'missing':
                        del target[key]
                    else:
                        target[key] = wrong
                    add(label+variant, request, flow, routes if i < 0 else ('stream','key-stream'),
                        invalid=True, index=i)
                # Only a background stream may use the same-ID GET after a clean cut.
                for valid in (True, False):
                    flow = deepcopy(base)
                    for event in flow:
                        if 'response' in event:
                            event['response']['background'] = True
                    if not valid:
                        flow[-1]['response'][key] = wrong
                    add(label+('match' if valid else 'changed'), dict(request,background=True),
                        flow, ('eof',), invalid=not valid)
                for variant,i in [('created',0), ('progress',1), ('changed',-1)]:
                    flow = deepcopy(base)
                    for event in flow:
                        if 'response' in event:
                            event['response']['background'] = True
                    flow[i]['response'][key] = wrong
                    add(label+variant, dict(request,background=True), flow, ('live',), invalid=True, index=i)
            # A versioned prompt may supply a different initial value. It
            # cannot change the same tool setting halfway through this ID.
            prompt = dict(id='pmpt_a',version='1')
            original = dict(body,prompt=prompt,background=True)
            original.pop(key,None)
            inherited = deepcopy(events)
            for event in inherited:
                if 'response' in event:
                    event['response'].update(prompt=prompt,background=True)
            start = inherited[0]['response'][key]
            for variant in ('match','changed','missing'):
                flow = deepcopy(inherited)
                if variant == 'changed':
                    flow[-1]['response'][key] = default if default != start else wrong
                elif variant == 'missing':
                    del flow[-1]['response'][key]
                add(key+'/inherited/'+variant, original, flow,
                    ('get',) if variant == 'missing' else ('stream','live','eof'), invalid=variant!='match')
    return rows
