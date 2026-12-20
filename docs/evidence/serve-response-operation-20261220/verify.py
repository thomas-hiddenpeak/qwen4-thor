"""Replay explicit operation fields on archived tools and a structured answer."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent/'serve-response-tools-echo-20261220'
BASE = runpy.run_path(str(PREVIOUS/'verify.py'))
SAMPLES = BASE['STOCK']['BASE']
TAGS = BASE['TAGS']


def samples(stock):
    for family in ('function', 'custom'):
        row = stock[family+'/native/stream']
        yield family+'/native', row['body'], row['wire'], row['calls']
    query = json.loads(gzip.decompress(SAMPLES['QUERY'].read_bytes()))['answer']
    yield 'query/structured', query['request'], query['body'], []


def scenarios(stock):
    rows = {}
    for family, original, raw, calls in samples(stock):
        events = [json.loads(s[6:]) for s in raw.splitlines() if s.startswith('data: {')]
        assert [e['type'] for e in events if 'response' in e] == [
            'response.created', 'response.in_progress', 'response.completed']
        assert all(r['response']['metadata'] == {} and r['response']['background'] is False
                   and r['response']['store'] is True for r in events if 'response' in r)
        fields = dict(background=False, store=True, metadata={'job': 'one', 'turn': 'lookup'})
        # "direct" uses the SDK stream reader alone. "eof" omits the terminal
        # frame and supplies the same ID by GET. No real creation is sent.
        for key, conflict in [('metadata', {'job':'other', 'turn':'lookup'}),
                              ('background', True), ('store', False)]:
            for label in ('match', 'null', 'absent', 'created', 'progress', 'changed', 'missing'):
                if label in ('match', 'null', 'absent') and key != 'metadata':
                    continue
                body = deepcopy(original)
                frames = deepcopy(events)
                if label != 'absent':
                    if label == 'null':
                        body.update({k: None for k in fields})
                    else:
                        body.update(fields)
                        for event in frames:
                            if 'response' in event:
                                event['response']['metadata'] = dict(reversed(fields['metadata'].items()))
                index = {'created':0, 'progress':1}.get(label, -1)
                if label == 'missing':
                    del frames[index]['response'][key]
                elif label in ('changed', 'created', 'progress'):
                    frames[index]['response'][key] = conflict
                final = frames[-1]['response']
                valid = label in ('match', 'null', 'absent')
                for route in (('direct', 'key-stream') if index >= 0 else
                              ('direct', 'eof', 'get', 'key-json', 'key-stream')):
                    wire = SAMPLES['wire'](frames[:-1] if route == 'eof' else frames, 0)
                    for beta in (False, True):
                        name = '/'.join((family, key, label, route, 'beta' if beta else 'ordinary'))
                        mode = 'lookup' if route in ('direct', 'eof') else route
                        sent = dict(body, stream=False) if route == 'key-json' else body
                        rows[name] = dict(body=sent, mode=mode, beta=beta, after=None,
                                          rid=final['id'], calls=calls, saved=json.dumps(final), wire=wire,
                                          last=len(frames)-1, valid=valid, route=route, index=index)
    # Some SDKs retain store only as a model extra. Exercise the original
    # stream on reduced projections, including a real omission and JSON null.
    sample = stock['function/native/stream']
    for position, index in [('opening', 0), ('progress', 1), ('terminal', -1)]:
        for variant in ('absent', 'true', 'false', 'null'):
            frames = [json.loads(s[6:]) for s in sample['wire'].splitlines() if s.startswith('data: {')]
            snapshot = frames[index]['response']
            del snapshot['created_at']
            if variant == 'absent':
                del snapshot['store']
            else:
                snapshot['store'] = json.loads(variant)
            for route in (('direct', 'eof') if index < 0 else ('direct',)):
                for beta in (False, True):
                    name = '/'.join(('slim', 'native', position, variant, route, 'beta' if beta else 'ordinary'))
                    body = dict(sample['body'], store=True)
                    wire = SAMPLES['wire'](frames[:-1] if route == 'eof' else frames, 0)
                    rows[name] = dict(body=body, mode='lookup', beta=beta, after=None,
                                      rid=sample['rid'], calls=sample['calls'], wire=wire,
                                      saved=json.dumps(frames[-1]['response']), last=len(frames)-1,
                                      valid=variant in ('true', 'absent'), route=route, index=index)
    return rows


def check(results, rows, side):
    assert set(results) == set(TAGS)
    counts = dict(stopped=0, preserved=0, positive=0)
    for tag, clients in results.items():
        assert set(clients) == ({'node'} if tag.startswith('node-') else {'sync', 'asynchronous'})
        for api, observed in clients.items():
            assert observed.keys() == rows.keys()
            for name, row in rows.items():
                route = row['route']
                generic = route in ('direct', 'eof')
                failed = not row['valid'] and (side == 'new' or not generic)
                reads = [True, False] if route == 'eof' else [route not in ('get', 'key-json')]
                done = not failed and route == 'direct'
                position = None
                if done:
                    position = row['last']
                elif generic and row['index'] != 0:
                    position = 0 if row['index'] == 1 else 1
                state = 'rejected' if failed else ('plain' if row['calls'] else 'answer')
                expected = [reads, state, done, position]
                assert observed[name] == expected, (side, tag, api, name, observed[name], expected)
                counts['positive' if row['valid'] else ('stopped' if generic else 'preserved')] += 1
    return counts


def collect(work, sdk, rows, controls, pins):
    # The existing replay drivers check the SDK's response_id on errors.
    # A conflicting keyed reply must not establish a previously unknown ID.
    # Python exposes None and Node exposes undefined before that binding.
    def run(pair):
        side, tag = pair
        root = work/side
        python = tag.startswith('python-')
        data = dict(rows)
        if side == 'new':
            data.update(controls)
        for name, row in rows.items():
            if not row['valid'] and row['mode'].startswith('key-'):
                data[name] = dict(row)
                if python:
                    data[name]['rid'] = None
                else:
                    del data[name]['rid']
        driver = HERE.parent/'serve-structured-dispatch-20261220'
        command = ([sdk[tag], '-IB', driver/'read.py', root] if python else
                   ['node', driver/'read.mjs', root, sdk[tag]])
        raw = subprocess.run(command, text=True, input=json.dumps(data), stdout=subprocess.PIPE,
                             check=True, timeout=90)
        result = json.loads(raw.stdout)
        assert result.pop('tag') == tag
        return side, tag, result

    for side, receipt in pins.items():
        assert sha256((work/(side+'.tar.gz')).read_bytes()).hexdigest() == receipt['final_archive_sha256']
        for path, digest in receipt['files'].items():
            assert sha256((work/side/path).read_bytes()).hexdigest() == digest
    values = dict(old={}, new={}, previous={})
    with ThreadPoolExecutor(3) as pool:
        for side, tag, clients in pool.map(run, [(s, t) for s in pins for t in TAGS]):
            if side == 'new':
                values['previous'][tag] = {api:{k:result.pop(k) for k in controls}
                                           for api,result in clients.items()}
            values[side][tag] = clients
    path = work/'observations.json.gz'
    path.write_bytes(gzip.compress(json.dumps(values, separators=(',', ':')).encode(), mtime=0))
    return path


def main():
    assert __debug__
    load = BASE['load']
    pins = dict(old=load(PREVIOUS/'readback.json'), new=load(HERE/'readback.json'))
    assert pins['new']['previous_archive_sha256'] == pins['old']['final_archive_sha256']
    old, new = (p['files'] for p in pins.values())
    assert len(old) == 8 and old.keys() == new.keys()
    assert sorted(k for k in old if old[k] != new[k]) == pins['new']['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    for path, digest in new.items():
        assert sha256((HERE.parents[2]/path).read_bytes()).hexdigest() == digest
    stock = BASE['STOCK']['cases']()
    rows = scenarios(stock)
    controls = {k:v for family in ('custom', 'function')
                for k,v in BASE['declarations'](stock, family).items() if '/original/' in k}
    assert len(controls) == 24 and len(rows) == 374
    path = HERE/'observations.json.gz'
    if len(sys.argv) > 1:
        work, sdk = map(Path, sys.argv[1:])
        path = collect(work, load(sdk), rows, controls, pins)
    record = json.loads(gzip.decompress(path.read_bytes()))
    prior = json.loads(gzip.decompress((PREVIOUS/'observations.json.gz').read_bytes()))['new']
    assert record['previous'] == {tag: {api:{k:v[k] for k in controls}
                                       for api,v in clients.items()} for tag,clients in prior.items()}
    counts = check(record['new'], rows, 'new')
    assert check(record['old'], rows, 'old') == counts
    assert counts == dict(stopped=1240, preserved=1440, positive=1060)
    print('Responses operation replay on six SDKs:', counts, 'and 240 unchanged tool controls')


if __name__ == '__main__':
    main()
