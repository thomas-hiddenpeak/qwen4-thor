"""Keep the two successful wire images untouched. Mutate consistent copies."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

d = Path(__file__).resolve().parent
clips = next(p for p in d.parents if (p / 'docs/evidence').is_dir()) / 'docs/evidence' / 'serve-matroska-selection-20261215'


def matrix():
    wire, bodies = (json.loads(gzip.decompress((clips / (name + '.json.gz')).read_bytes()))
                    for name in ('http', 'requests'))
    direct = json.loads(wire['h264_response'])
    saved = json.loads(wire['stored'])
    events = [json.loads(line[6:]) for line in wire['vp9_stream'].splitlines() if line.startswith('data: {')]
    assert [e['sequence_number'] for e in events] == list(range(20))
    assert events[-1]['response']['id'] == saved['id'] != direct['id']
    assert events[-1]['response']['output'] == saved['output']
    records = wire['vp9_stream'].split('\r\n\r\n')
    assert len(records) == 21 and not records[-1]
    rows = {}

    def add(name, mode, valid, start=None, data=None, terminal=None):
        request = bodies['h264_response' if mode == 'direct' else 'vp9_stream']
        resource = terminal or (direct if mode == 'direct' else saved)
        raw = wire['h264_response' if mode == 'direct' else 'stored']
        if terminal:
            raw = json.dumps(terminal)
        first = 0 if start is None else start + 1
        stream = ''.join(r + '\r\n\r\n' for r in records[first:-1])
        if data:
            stream = ''.join('event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n'
                             for e in data[first:])
        if mode == 'lookup':
            stream = ''.join(r + '\r\n\r\n' for r in records[first:2])
        rows[name] = dict(request=request, id=resource['id'], mode=mode, valid=valid, start=start,
                          checkpoint=None if mode == 'direct' else
                          19 if mode == 'stream' and valid else max(1, start or 0),
                          stream=stream if mode != 'direct' else '', raw=raw,
                          text=resource['output'][0]['content'][0]['text'])

    for base, mode, resource, pos in [('direct', 'direct', direct, None), ('stored', 'lookup', saved, None),
                                      ('stream', 'stream', events[-1]['response'], None),
                                      ('resume', 'stream', events[-1]['response'], 18)]:
        add(base, mode, True, pos)
        assert {'format': resource['text']['format']} == rows[base]['request']['text']
        for case in ('ordered', 'name', 'strict', 'absent-strict', 'added-description', 'nested',
                     'boolean', 'schema', 'format', 'text', 'verbosity'):
            changed = deepcopy(resource)
            text = changed['text']
            fmt = text['format']
            if case == 'ordered':
                text['format'] = dict(reversed(list(fmt.items())))
                fmt['schema']['properties'] = dict(reversed(list(fmt['schema']['properties'].items())))
            elif case == 'name':
                fmt['name'] = 'other'
            elif case == 'strict':
                fmt['strict'] = False
            elif case == 'absent-strict':
                del fmt['strict']
            elif case == 'added-description':
                fmt['description'] = 'unrequested'
            elif case == 'nested':
                fmt['schema']['properties']['end']['enum'].reverse()
            elif case == 'boolean':
                fmt['schema']['additionalProperties'] = 0
            elif case == 'schema':
                del fmt['schema']
            elif case == 'format':
                del text['format']
            elif case == 'text':
                del changed['text']
            elif case == 'verbosity':
                text['verbosity'] = 'low'
            assert resource['output'] == changed['output']
            name = base + '-' + case
            if mode == 'stream':
                data = events[:-1] + [dict(events[-1], response=changed)]
                add(name, mode, case == 'ordered', pos, data=data)
            else:
                add(name, mode, case == 'ordered', terminal=changed)
            if case == 'verbosity':
                req = rows[name]['request']
                rows[name]['request'] = dict(req, text=dict(req['text'], verbosity='medium'))
    for i in (0, 1):
        data = deepcopy(events)
        data[i]['response']['text']['format']['name'] = 'other'
        name = 'snapshot-' + str(i)
        add(name, 'stream', False, data=data)
        rows[name]['checkpoint'] = None if i == 0 else 0
    return rows
