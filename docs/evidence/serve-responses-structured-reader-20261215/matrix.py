"""Keep the two successful wire images untouched. Mutate consistent copies."""
from copy import deepcopy
import gzip
import json
from pathlib import Path

d = Path(__file__).resolve().parent
clips = d.parent / 'serve-matroska-selection-20261215'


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

    add('direct', 'direct', True)
    add('stored', 'lookup', True)
    add('stream', 'stream', True)
    for start in range(19):
        add(f'resume-{start}', 'stream', True, start)
    add('empty-suffix', 'lookup', True, 19)

    def replace(payload, text):
        result = deepcopy(payload)
        result['output'][0]['content'][0]['text'] = text
        return result

    for name, text in {
        'missing': '{"start":"blue"}',
        'extra': '{"start":"blue","end":"red","other":1}',
        'array': '["blue","red"]',
        'partial': '{"start":"blue","end":"red"',
        'duplicate': '{"start":"blue","end":"red","\\u0065nd":"green"}',
        'surrogate': '{"start":"blue","end":"\\ud800"}',
        'nonfinite': '{"start":"blue","end":NaN}',
    }.items():
        add(name + '-direct', 'direct', False, terminal=replace(direct, text))
        add(name + '-stored', 'lookup', False, terminal=replace(saved, text))
        # Bind all text carriers to the same bad value, even after a suffix read.
        edited = deepcopy(events)
        chunks = [text[i*len(text)//12:(i+1)*len(text)//12] for i in range(12)]
        assert ''.join(chunks) == text and all(chunks)
        for event, chunk in zip(edited[4:16], chunks):
            event['delta'] = chunk
        edited[16]['text'] = text
        edited[17]['part']['text'] = text
        edited[18]['item']['content'][0]['text'] = text
        edited[19]['response'] = replace(edited[19]['response'], text)
        for start in (None, 18):
            add(name + ('-stream' if start is None else '-terminal'), 'stream', False, start, edited)
    return rows
