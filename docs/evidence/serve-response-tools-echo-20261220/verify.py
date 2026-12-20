"""Compare public function echoes on the same stored resource and stream."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent/'serve-response-action-refusal-20261220'
OLD = runpy.run_path(str(PRIOR/'verify.py'))
STOCK = OLD['STOCK']
TAGS = OLD['TAGS']


def load(path):
    return json.loads(path.read_bytes())


def declarations(stock, family):
    source = stock[family+'/native/stream']
    original = [json.loads(s[6:]) for s in source['wire'].splitlines() if s.startswith('data: {')]
    assert len(original) == (43 if family == 'function' else 41)
    rows = {}
    valid_labels = ['original', 'unbound-prompt', 'null-callers']
    invalid = ['missing', 'empty', 'namespace', 'name', 'callers', 'async', 'defer', 'description',
               'duplicate', 'group-description', 'group-missing', 'null-defer', 'created', 'progress']
    if family == 'function':
        valid_labels += ['null-default', 'omit-default', 'reloaded']
        invalid += ['strict', 'parameters', 'output_schema', 'missing-strict', 'null-strict',
                    'required-duplicate', 'required-short', 'required-extra']
    else:
        invalid += ['format', 'syntax', 'definition']
    for label in valid_labels+invalid:
        body = deepcopy(source['body'])
        frames = deepcopy(original)
        request = body['tools'][0]['tools'][0]
        resource = frames[-1]['response']
        assert resource['tools'] == body['tools']
        group = resource['tools'][0]
        tool = group['tools'][0]
        valid = label in valid_labels
        if label in ('omit-default', 'null-default', 'reloaded'):
            del request['parameters']['additionalProperties'], request['parameters']['required']
            if label == 'null-default':
                request['strict'] = None
            else:
                del request['strict']
            if label == 'reloaded':
                body = json.loads(json.dumps(body, sort_keys=True))
        elif label == 'null-callers':
            tool['allowed_callers'] = None
        elif label == 'group-description':
            group['description'] = 'Other instructions'
        elif label == 'group-missing':
            del group['description']
        elif label == 'null-defer':
            tool['defer_loading'] = None
        elif label in ('missing-strict', 'null-strict'):
            del request['strict'], tool['strict']
            if label == 'null-strict':
                request['strict'] = tool['strict'] = None
        elif label.startswith('required-'):
            del request['strict']
            names = tool['parameters']['required']
            if label == 'required-duplicate':
                names[1] = names[0]
            elif label == 'required-extra':
                names.append('other')
            else:
                names.pop()
        elif label == 'format':
            tool['format'] = dict(type='text')
        elif label == 'syntax':
            tool['format']['syntax'] = 'lark'
        elif label == 'definition':
            tool['format']['definition'] = 'other'
        elif label == 'unbound-prompt':
            del body['tools']
            # Simulate a local caller that knows only the prompt and its
            # version. Do not substitute an empty local tool inventory.
            body['prompt'] = dict(id='pmpt_1', version='1')
            for frame in frames:
                if 'response' in frame:
                    frame['response']['prompt'] = body['prompt']
        elif label == 'missing':
            del resource['tools']
        elif label == 'empty':
            resource['tools'] = []
        elif label == 'namespace':
            group['name'] = 'different'
        elif label == 'name':
            tool['name'] = 'different'
        elif label == 'strict':
            tool['strict'] = False
        elif label == 'parameters':
            tool['parameters']['properties']['path']['const'] = 'docs/STATUS.md'
        elif label == 'output_schema':
            tool['output_schema']['properties']['ok']['const'] = False
        elif label == 'callers':
            tool['allowed_callers'] = ['programmatic']
        elif label == 'async':
            tool['async'] = False
        elif label == 'defer':
            tool['defer_loading'] = True
        elif label == 'description':
            tool['description'] = 'different'
        elif label == 'duplicate':
            group['tools'].append(deepcopy(tool))
        elif label in ('created', 'progress'):
            early = frames[int(label == 'progress')]['response']['tools'][0]['tools'][0]
            if family == 'function':
                early['output_schema'] = {'type': 'string'}
            else:
                early['format']['definition'] = 'other'
        modes = ('stream', 'lookup', 'key-stream') if label in ('created', 'progress') else (
            'get', 'stream', 'numeric', 'lookup', 'key-json', 'key-stream')
        for mode in modes:
            cut = len(frames)-2 if mode == 'numeric' else 0
            wire = STOCK['BASE']['wire'](frames[cut:-1] if mode == 'lookup' else frames[cut:], cut)
            for beta in (False, True):
                key = family+'/native/'+label+'/'+mode+('-beta' if beta else '')
                rows[key] = dict(body=dict(body, stream=False) if mode == 'key-json' else body,
                                 rid=resource['id'], saved=json.dumps(resource), mode=mode,
                                 beta=beta, after=cut-1 if cut else None, wire=wire,
                                 last=len(frames)-1, calls=source['calls'], valid=valid)
    return rows


def main():
    assert __debug__
    pins = dict(old=load(PRIOR/'readback.json'), new=load(HERE/'readback.json'))
    assert pins['old']['final_archive_sha256'] == pins['new']['previous_archive_sha256']
    old, new = (v['files'] for v in pins.values())
    assert set(old) == set(new) and len(old) == 8
    assert sorted(p for p in old if old[p] != new[p]) == pins['new']['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    for path, digest in new.items():
        assert sha256((HERE.parents[2]/path).read_bytes()).hexdigest() == digest
    stock = STOCK['cases']()
    previous = OLD['cases'](stock)
    rows = {**declarations(stock, 'function'), **declarations(stock, 'custom')}
    assert len(rows) == 552 and len(previous) == 444
    path = HERE/'observations.json.gz'
    if len(sys.argv) > 1:
        work, sdk = map(Path, sys.argv[1:])
        path = OLD['collect'](work, load(sdk), rows, previous, pins)
    observations = json.loads(gzip.decompress(path.read_bytes()))
    original = json.loads(gzip.decompress((PRIOR/'observations.json.gz').read_bytes()))
    assert observations['previous'] == original['new']
    changes = 0
    for side in ('old', 'new'):
        assert set(observations[side]) == set(TAGS)
        for tag, clients in observations[side].items():
            assert set(clients) == ({'node'} if tag.startswith('node-') else {'sync', 'asynchronous'})
            for api, results in clients.items():
                assert results.keys() == rows.keys()
                for name, row in rows.items():
                    mode = row['mode']
                    bad = side == 'new' and not row['valid']
                    early = '/created/' in name or '/progress/' in name
                    reads = [True, False] if mode == 'lookup' and not (bad and early) else [
                        mode not in ('get', 'key-json')]
                    done = not bad and mode in ('stream', 'numeric')
                    position = row['after']
                    if done:
                        position = row['last']
                    elif mode in ('stream', 'lookup'):
                        position = (0 if '/progress/' in name else None) if bad and early else 1
                    expected = [reads, 'rejected' if bad else 'plain', done, position]
                    assert results[name] == expected, (side, tag, api, name, results[name], expected)
                    changes += int(bad)
    assert changes == 4440
    print('Client tool declarations verified on 6 SDK versions, 4440 conflicts stopped, '
          '1080 positive checks and 4440 previous observations preserved')


if __name__ == '__main__':
    main()
