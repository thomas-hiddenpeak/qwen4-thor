"""Native project record streams, transformed custom input and conflicting events."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
WIRE = HERE.parent/'serve-responses-stored-terminal-20261211/packaged-lookup-http.json.gz'


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(',', ':'))


def custom(request, events, saved):
    """Keep the payload text and replace the declaration and event family together."""
    tool = dict(type='custom', name=request['tools'][0]['name'])

    def replace(item):
        item['type'] = 'custom_tool_call'
        item['input'] = item.pop('arguments')
        item.pop('status', None)

    def convert(resource):
        resource.update(tools=[tool], tool_choice=tool)
        for item in resource.get('output', []):
            replace(item)

    request.update(tools=[tool], tool_choice=tool)
    convert(saved)
    for event in events:
        event['type'] = event['type'].replace('function_call_arguments', 'custom_tool_call_input')
        if 'response' in event:
            convert(event['response'])
        if 'item' in event:
            replace(event['item'])
        if 'arguments' in event:
            event['input'] = event.pop('arguments')


def cases():
    cases = {}
    for role, rows in json.loads(gzip.decompress(WIRE.read_bytes())).items():
        source = rows[0]
        assert source['label'] == 'tool-create' and rows[2]['label'] == 'stored-get'
        for family in ('function', 'custom'):
            request = deepcopy(source['request'])
            base = [json.loads(s[6:]) for s in source['body'].splitlines() if s.startswith('data: {')]
            saved = json.loads(rows[2]['body'])
            if family == 'custom':
                custom(request, base, saved)
            assert len(base) == 9 and [e['sequence_number'] for e in base] == list(range(9))
            call, = saved['output']
            assert base[7]['item'] == call and [base[i]['delta'] for i in (4, 5)] == ['{', '}']
            name = call['name']
            assert ('name' in base[6]) == (role == 'fallback')
            result = [call['type'], name, call['call_id'], '{}']

            def add(label, events, expected, *, lookup=False, partial=False, original=False):
                paths = ('lookup', 'lookup-suffix') if lookup else ('stream', 'suffix')
                for route in paths:
                    after = 3 if route.endswith('suffix') else None
                    mode = 'lookup' if lookup else route
                    frames = events[after+1:] if after is not None else events
                    wire = ''.join('event: '+e['type']+'\r\ndata: '+encode(e)+'\r\n\r\n' for e in frames)
                    if original and family == 'function' and mode == 'stream':
                        wire = source['body']
                    for beta in ([False] if lookup else [False, True]):
                        key = '/'.join((role, family, label, route + ('-beta' if beta else '')))
                        assert key not in cases
                        ok = 'incomplete' if partial else result
                        cases[key] = dict(mode=mode, body=request, rid=saved['id'], beta=beta,
                                          wire=wire, saved=encode(saved), after=after,
                                          last=events[-1]['sequence_number'],
                                          old='rejected' if expected == 'keep' else ok,
                                          new=ok if expected == 'pass' else 'rejected')

            add('original', base, 'pass', original=True)
            for label, patch, expected in [
                ('agree', {4:name, 5:name, 6:name}, 'pass'),
                ('late', {5:name}, 'pass'),
                ('first-conflict', {4:'other'}, 'fix'),
                ('second-conflict', {4:name, 5:'other', 6:name}, 'fix'),
                ('wrong-then-correct', {4:'other', 5:name}, 'fix'),
                ('null-delta', {5:None}, 'fix'),
                ('null-done', {6:None}, 'fix'),
                ('empty-name', {4:''}, 'fix'),
                ('wrong-done', {6:'other'}, 'keep'),
            ]:
                events = deepcopy(base)
                for idx, value in patch.items():
                    events[idx]['name'] = value
                add(label, events, expected)
            events = deepcopy(base)
            events[4]['delta'] = '['
            add('wrong-arguments', events, 'keep')
            for label, value, expected in [('agree', name, 'pass'), ('conflict', 'other', 'fix'),
                                           ('null', None, 'fix')]:
                prefix = deepcopy(base[:5])
                prefix[4]['name'] = value
                add('readback-'+label, prefix, expected, lookup=True)
                item = deepcopy(call)
                if family == 'function':
                    item.update(status='incomplete', arguments='{')
                else:
                    item.update(input='{')
                end = dict(saved, status='incomplete', completed_at=None, output=[item],
                           incomplete_details={'reason':'max_output_tokens'})
                more = [dict(base[7], sequence_number=5, item=item),
                        dict(type='response.incomplete', sequence_number=6, response=end)]
                add('partial-'+label, prefix+more, expected, partial=True)
    return cases
