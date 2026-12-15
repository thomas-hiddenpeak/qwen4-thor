"""Exercise a real Responses program answer. Modify only the final message, consistently."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / 'serve-program-record-schema-20261212'
READER = runpy.run_path(str(HERE.parent / 'serve-responses-usage-reader-20261215/replay.py'))


def cases():
    wire = json.loads(gzip.decompress((SOURCE / 'wire.json.gz').read_bytes()))
    request = json.loads((SOURCE / 'request.json').read_bytes())
    original = json.loads(wire['stored'])
    answer = original['output'][-1]['content'][0]['text']
    assert json.loads(answer) == {'revision': 766, 'primary_prefix': 'da411ad899c4'}
    frames = [part + '\r\n\r\n' for part in wire['replay'].split('\r\n\r\n') if part]
    stream = [json.loads(line[6:]) for line in wire['replay'].splitlines() if line.startswith('data: {')]
    assert len(stream) == 43 and stream[-1]['response'] == original and wire['replay'] == wire['initial']
    assert stream[15]['type'] == 'response.output_text.delta'
    versions = {'original': answer, 'equivalent': answer.replace('766', '7.66e2')}
    for label, value in [('quoted', '"766"'), ('boolean', 'true'), ('null', 'null'),
                         ('fraction', '766.5'), ('near_integer', '766.00000000000000001')]:
        versions[label] = answer.replace('766', value)
    for label, value in [('numeric_prefix','123'), ('prefix_array','[]'), ('prefix_map','{}')]:
        versions[label] = answer.replace('"da411ad899c4"', value)
    assert len(set(versions.values())) == len(versions)
    rows = {}
    for name, text in versions.items():
        events = deepcopy(stream)
        result = events[-1]['response']
        result['output'][-1]['content'][0]['text'] = text
        for i, event in enumerate(events[15:39]):
            assert event['type'] == 'response.output_text.delta'
            event['delta'] = text[i:i+1] if i < 23 else text[i:]
        events[39]['text'] = events[40]['part']['text'] = events[41]['item']['content'][0]['text'] = text
        assert ''.join(e['delta'] for e in events[15:39]) == text
        if name == 'original':
            raw, full, suffix = wire['stored'], wire['replay'], frames[42]
        else:
            raw = json.dumps(result)
            modified = ['event: ' + e['type'] + '\r\ndata: ' + json.dumps(e) + '\r\n\r\n' for e in events]
            full, suffix = ''.join(modified), modified[-1]
        for channel, mode, start, body in [('get','direct',None,''), ('sse','stream',None,full),
                                           ('suffix','stream',41,suffix),
                                           ('recover','lookup',None,''.join(frames[:15]))]:
            rows[channel + '/' + name] = dict(valid=name in ('original','equivalent'),
                request=request, raw=raw, stream=body, id=original['id'], include=request['include'],
                mode=mode, start=start, types=[v['type'] for v in result['output']], answer=text)
    return rows


if __name__ == '__main__':
    plan, source, output = map(Path, sys.argv[1:])
    observed = READER['capture'](json.loads(plan.read_bytes()), source.resolve(), cases())
    with output.open('x') as dest:
        print(json.dumps(observed, separators=(',', ':')), file=dest)
    for sdk, rows in observed['results'].items():
        print(sdk, len(rows), 'accepted', sum(ok for ok,_ in rows.values()))
