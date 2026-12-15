"""Replay file, URL and container citations. All mutations use copies."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import runpy
import sys
import tarfile

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
REPLAY = runpy.run_path(str(HERE / 'replay.py'))
FILES = BASE / 'serve-file-search-business-20261112/hidden'
WEB = BASE / 'serve-web-search-business-20261117/records.tar.gz'
PROGRAM = BASE / 'serve-program-file-citation-20261213/http.json.gz'


def originals():
    yield 'file', *REPLAY['load'](FILES)[:2]
    with tarfile.open(WEB) as archive:
        request = json.load(archive.extractfile('business-03/offline.request.json'))['request']
        yield 'web', request, archive.extractfile('business-03/offline.wire').read().decode()
    # This recording contains HTTP responses only. Use the original stream selectors.
    program = json.loads(gzip.decompress(PROGRAM.read_bytes()))
    assert program['live'] == program['replay']
    yield 'container', dict(stream=True, include=['code_interpreter_call.outputs']), program['live']


def cases():
    rows = {}
    for label, request, wire in originals():
        events = [json.loads(l[6:]) for l in wire.splitlines() if l.startswith('data: {')]
        resource = events[-1]['response']
        assert events[-1]['type'] == 'response.completed' and request['stream'] is True
        pos, = [i for i, e in enumerate(events) if e['type'] == 'response.output_text.annotation.added']
        entry = events[pos]
        assert pos == len(events) - 5 and entry['annotation_index'] == 0
        oi, ci = entry['output_index'], entry['content_index']
        annotation = entry['annotation']
        assert annotation == resource['output'][oi]['content'][ci]['annotations'][0]
        field = {'file': 'file_id', 'web': 'url', 'container': 'container_id'}[label]
        other = dict(annotation, **{field: annotation[field] + '-other'})
        args = dict(request=request, id=resource['id'], raw=json.dumps(resource), start=None,
                    mode='stream', valid=True, stream=wire, include=request.get('include', []),
                    answer=None, types=[v['type'] for v in resource['output']])
        rows[label] = args

        def add(name, frames, start=None, stop=None):
            stream = REPLAY['render'](frames[0 if start is None else start + 1:stop])
            rows[label + name] = dict(args, valid='/' not in name, stream=stream, start=start,
                                      mode='stream' if stop is None else 'lookup')

        add('_suffix', events, start=pos - 1)
        add('_after', events, start=pos)
        add('_lookup', events, stop=pos + 1)
        add('_interval', events, start=pos - 1, stop=pos + 1)
        frames = deepcopy(events)
        frames[pos]['annotation'] = other
        add('/changed', frames)
        add('/suffix', frames, start=pos - 1)
        add('/lookup', frames, stop=pos + 1)
        add('/interval', frames, start=pos - 1, stop=pos + 1)
        for key, value in (('annotation_index', 1), ('item_id', 'msg_wrong'),
                           ('content_index', ci + 1), ('output_index', oi + 1)):
            frames = deepcopy(events)
            frames[pos][key] = value
            add('/' + key, frames)
        for where in ('end', 'item', 'terminal'):
            frames = deepcopy(events)
            part = {'end': frames[-3]['part'], 'item': frames[-2]['item']['content'][ci],
                    'terminal': frames[-1]['response']['output'][oi]['content'][ci]}[where]
            part['annotations'][0] = other
            add('/' + where, frames)
        for mode in ('drop', 'extra', 'late'):
            frames = deepcopy(events)
            if mode == 'drop':
                del frames[pos]
            elif mode == 'extra':
                frames.insert(pos, deepcopy(frames[pos]))
            else:
                frames[pos], frames[pos+1] = frames[pos+1], frames[pos]
            for seq, event in enumerate(frames):
                event['sequence_number'] = seq
            add('/' + mode, frames)
    return rows


if __name__ == '__main__':
    plan, source, output = map(Path, sys.argv[1:])
    inputs = cases()
    data = runpy.run_path(str(REPLAY['DRIVER']))['capture'](json.loads(plan.read_bytes()), source, inputs)
    with output.open('x') as f:
        json.dump(data, f, indent=2)
        f.write('\n')
    for sdk, results in data['results'].items():
        print(sdk, 'accepted', sum(v[0] for v in results.values()), 'of', len(inputs),
              'valid rejected', [k for k, v in results.items() if inputs[k]['valid'] and not v[0]])
