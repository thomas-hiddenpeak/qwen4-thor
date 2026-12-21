"""Compare uncoerced pages and one-shot GET traces, offline by default."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[2]/'tools/serve_responses'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
CASES = runpy.run_path(str(HERE/'cases.py'))['cases']
FOLDERS = dict(inputs=HERE.parent/'serve-input-item-recovery-20261220',
               conversation=HERE.parent/'serve-conversation-pages-20261220')


def hashes(source):
    return {name: sha256((source/name).read_bytes()).hexdigest()
            for name in ('write_client.py', 'write_client.mjs')}


def collect(sdk, source, *, legacy=False):
    def probe(key, tag):
        folder = FOLDERS[key]
        rows = (runpy.run_path(str(folder/'cases.py'))['cases']() if legacy else CASES(key == 'conversation'))
        cmd = ([sdk[tag], '-IB', folder/'probe.py', source] if tag.startswith('python-')
               else ['node', folder/'probe.mjs', source, sdk[tag]])
        return json.loads(subprocess.check_output(cmd, input=json.dumps(rows).encode(), timeout=90))
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = {(k, tag): pool.submit(probe, k, tag) for k in FOLDERS for tag in TAGS}
        return {k: {tag: tasks[k, tag].result() for tag in TAGS} for k in FOLDERS}


def check(data, phase):
    kept = refused = 0
    for key in FOLDERS:
        convo = key == 'conversation'
        cases = CASES(convo)
        assert set(data[key]) == set(TAGS)
        for tag, logs in data[key].items():
            assert logs['version'] == tag.split('-')[1]
            modes = ['key'] if tag == 'python-2.8.1' else ['key', 'workload']
            clients = ['node'] if tag.startswith('node-') else ['sync', 'async_']
            assert logs.keys() == {'version', *clients}
            for client in clients:
                actual = logs[client]
                assert len(actual) == len(cases) * len(modes)
                for row in cases:
                    path = ('conversations/conv_page/items' if convo else 'responses/resp_page/input_items')
                    query = [['limit','10'], ['order','asc'], ['include[]', row['query']['include'][0]]]
                    if row['beta']:
                        query.append(['beta','true'])
                    if row['after']:
                        query.append(['after','cursor'])
                    header = 'responses_multi_agent=v1' if row['multi'] else None
                    expected = [['GET', '/gateway/v1/'+path, sorted(query), '0', header]]
                    for mode in modes:
                        got = actual[mode+'/'+row['name']]
                        assert got['trace'] == expected, (key, tag, client, mode, row['name'], got['trace'])
                        ok = (phase == 'before' or row['ok'] and
                              not (phase == 'initial' and row['name'].split('/')[-1].startswith('native-')))
                        assert got['outcome'] == (json.loads(row['raw']) if ok else 'reject'), (
                            key, tag, client, mode, row['name'])
                        kept += ok
                        refused += not ok
    assert (kept, refused) == dict(before=(4374, 0), initial=(756, 3618), after=(1080, 3294))[phase]
    print(phase, kept, 'returned unchanged,', refused, 'rejected')


def compare_legacy(data):
    count = 0
    for key, folder in FOLDERS.items():
        assert data[key] == json.load(gzip.open(folder/'observed.json.gz')), key
        count += sum(len(rows) for logs in data[key].values() for mode, rows in logs.items() if mode != 'version')
    assert count == 810
    print(count, 'earlier page results and traces reproduced')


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
        out = dict(helpers=dict(before=hashes(args.before), initial=hashes(args.initial), after=hashes(args.after)),
                   before=collect(sdk, args.before), initial=collect(sdk, args.initial), after=collect(sdk, args.after),
                   legacy=collect(sdk, args.after, legacy=True))
        with args.save.open('xb') as stream:
            stream.write(gzip.compress(json.dumps(out, separators=(',', ':')).encode(), mtime=0))
    else:
        out = json.load(gzip.open(HERE/'observed.json.gz'))
        if args.sdk:
            sdk = json.loads(args.sdk.read_bytes())
            if args.before:
                assert hashes(args.before) == out['helpers']['before']
                assert collect(sdk, args.before) == out['before']
            if args.initial:
                assert hashes(args.initial) == out['helpers']['initial']
                assert collect(sdk, args.initial) == out['initial']
            assert collect(sdk, args.after) == out['after']
            assert collect(sdk, args.after, legacy=True) == out['legacy']
    if args.sdk:
        assert out['helpers']['after'] == hashes(args.after)
    pins = json.loads((HERE/'helpers.json').read_bytes())
    assert pins['before'] == json.loads((HERE.parent/'serve-response-sdk-error-index-20261221'/
                                         'helpers.json').read_bytes())['after']
    runpy.run_path(str(HERE/'native.py'))['verify'](json.loads((HERE/'native.json').read_bytes()))
    for phase in ('before', 'initial', 'after'):
        assert out['helpers'][phase] == {Path(k).name: h for k, h in pins[phase].items() if not k.endswith('.mts')}
        types = 'tools/serve_responses/write_client.d.mts'
        assert pins['before'][types] == pins[phase][types]
        check(out[phase], phase)
    compare_legacy(out['legacy'])
