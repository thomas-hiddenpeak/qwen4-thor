"""Inspect recorded page traces. Optional SDK calls use in-memory transports."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent/'serve-history-media-pages-20261221'
SOURCE = HERE.parents[2]/'tools/serve_responses'
MEDIA = runpy.run_path(str(PREVIOUS/'verify.py'))
CASES = runpy.run_path(str(HERE/'cases.py'))
TAGS = MEDIA['TAGS']
FOLDERS = MEDIA['FOLDERS']


def collect(sdk, source):
    def probe(key, tag):
        folder = FOLDERS[key]
        cmd = ([sdk[tag], '-IB', folder/'probe.py', source] if tag.startswith('python-')
               else ['node', folder/'probe.mjs', source, sdk[tag]])
        rows = CASES['cases'](key == 'conversation')
        return json.loads(subprocess.check_output(cmd, input=json.dumps(rows).encode(), timeout=90))
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = {(k, tag): pool.submit(probe, k, tag) for k in FOLDERS for tag in TAGS}
        return {k: {tag: tasks[k, tag].result() for tag in TAGS} for k in FOLDERS}


def check(data, phase):
    total = rejected = 0
    for kind in FOLDERS:
        convo = kind == 'conversation'
        rows = CASES['cases'](convo)
        assert set(data[kind]) == set(TAGS)
        path = '/gateway/v1/' + ('conversations/conv_view/items' if convo else 'responses/resp_view/input_items')
        for tag, logs in data[kind].items():
            assert logs['version'] == tag.split('-')[1]
            modes = ['key'] if tag == 'python-2.8.1' else ['key', 'workload']
            clients = ['node'] if tag.startswith('node-') else ['sync', 'async_']
            assert logs.keys() == {'version', *clients}
            for client in clients:
                events = logs[client]
                assert len(events) == len(rows)*len(modes)
                for row in rows:
                    query = [['limit','10'], ['order','asc']]
                    query += [['include[]', name] for name in row['query']['include']]
                    if row['beta']:
                        query.append(['beta','true'])
                    if not row['start']:
                        query.append(['after','cursor'])
                    multi = 'responses_multi_agent=v1' if row['multi'] else None
                    for mode in modes:
                        got = events[mode+'/'+row['name']]
                        error = kind, tag, mode, client, row['name']
                        assert got['trace'] == [['GET', path, sorted(query), '0', multi]], (error, got['trace'])
                        ok = phase == 'before' or row['ok']
                        if phase == 'initial':
                            name = row['name'].split('/')[-1]
                            if name.startswith('absent-'):
                                ok = False
                            if name in ('unknown-action', 'empty-action'):
                                ok = True
                        assert got['outcome'] == (json.loads(row['raw']) if ok else 'reject'), error
                        total += 1
                        rejected += not ok
    assert total == 3888 and rejected == dict(before=0, initial=1998, after=1944)[phase]
    print(phase, total-rejected, 'unchanged,', rejected, 'rejected')


def regress(sdk, source):
    return dict(after=MEDIA['collect'](sdk, source), legacy=MEDIA['collect'](sdk, source, legacy=True))


def verify(data):
    pins = json.loads((HERE/'helpers.json').read_bytes())
    assert pins['before'] == json.loads((PREVIOUS/'helpers.json').read_bytes())['after']
    link = json.loads((HERE/'native-link.json').read_bytes())
    prior = json.loads((PREVIOUS/'native-link.json').read_bytes())
    assert all(link[k] == prior[k] for k in ('manifest','engine','linked'))
    assert link['inputs'] == {'probe.cpp':sha256((HERE/'probe.cpp').read_bytes()).hexdigest()}
    CASES['check'](json.load(gzip.open(HERE/'native.json.gz')))
    print('512 native pages checked')
    for phase in ('before','initial','after'):
        assert data['helpers'][phase] == {Path(k).name:h for k,h in pins[phase].items() if not k.endswith('.mts')}
        assert pins['before']['tools/serve_responses/write_client.d.mts'] == pins[phase]['tools/serve_responses/write_client.d.mts']
        check(data[phase], phase)
    previous = json.load(gzip.open(PREVIOUS/'observed.json.gz'))
    for k in ('after','legacy'):
        assert data['regression'][k] == previous[k]
    print('4374 media and 810 prior page results and traces reproduced')


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--sdk', type=Path)
    p.add_argument('--before', type=Path)
    p.add_argument('--initial', type=Path)
    p.add_argument('--after', type=Path, default=SOURCE)
    p.add_argument('--save', type=Path)
    args = p.parse_args()
    if args.save:
        assert args.sdk and args.before and args.initial
        sdk = json.loads(args.sdk.read_bytes())
        out = dict(helpers=dict(before=MEDIA['hashes'](args.before), initial=MEDIA['hashes'](args.initial),
                                after=MEDIA['hashes'](args.after)), before=collect(sdk, args.before),
                   initial=collect(sdk, args.initial), after=collect(sdk, args.after), regression=regress(sdk, args.after))
        with args.save.open('xb') as stream:
            stream.write(gzip.compress(json.dumps(out, separators=(',', ':')).encode(), mtime=0))
    else:
        out = json.load(gzip.open(HERE/'observed.json.gz'))
        if args.sdk:
            sdk = json.loads(args.sdk.read_bytes())
            if args.before:
                assert MEDIA['hashes'](args.before) == out['helpers']['before']
                assert collect(sdk, args.before) == out['before']
            if args.initial:
                assert MEDIA['hashes'](args.initial) == out['helpers']['initial']
                assert collect(sdk, args.initial) == out['initial']
            assert collect(sdk, args.after) == out['after']
            assert regress(sdk, args.after) == out['regression']
    if args.sdk:
        assert MEDIA['hashes'](args.after) == out['helpers']['after']
    verify(out)
