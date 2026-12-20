"""Compare both immutable Evals bundles. No live credentials, network or device."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PREVIOUS = HERE.parent/'serve-eval-model-usage-20261218'
PINS = json.loads((HERE/'readback.json').read_bytes())
BASE = json.loads((PREVIOUS/'reader.json').read_bytes())
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
CAPTURE = HERE/'observed.json.gz'


def files(directory, pins):
    for name, digest in pins.items():
        assert hashlib.sha256((directory/name).read_bytes()).hexdigest() == digest, name


def fixture():
    cases = runpy.run_path(str(HERE/'cases.py'))
    post, auth = cases['fixtures'](HERE.parent)
    legacy = runpy.run_path(str(PREVIOUS/'cases.py'))
    return dict(wire=post, identity=auth, get=cases['reads'](auth),
                usage=legacy['fixture'](), verdicts=legacy['verdicts']())


def exercise(sdk, directory, inputs):
    env = {k:v for k,v in os.environ.items() if not k.startswith(('OPENAI_', 'AZURE_OPENAI_'))}
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    files(directory/'old', BASE['files'])
    files(directory/'new', PINS['files'])

    def run(tag):
        results = {}
        node = tag.startswith('node-')
        for name, data in inputs.items():
            legacy = name in ('usage', 'verdicts')
            for side in (['new'] if legacy else ['old', 'new']):
                root = directory/side
                if legacy:
                    root = root/'tools/serve_responses'
                    path = PREVIOUS/('node_probe.mjs' if node else 'python_probe.py')
                else:
                    path = HERE/(name+('.mjs' if node else '.py'))
                command = (['node', path, root, sdk[tag], tag.split('-')[1]] if node
                           else [sdk[tag], '-IB', path, root])
                output = subprocess.check_output(command, input=json.dumps(data).encode(), env=env, timeout=60)
                results.setdefault(name, {})[side] = json.loads(output)
        return tag, results

    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(run, TAGS))


def verify(observed, inputs):
    assert set(observed) == set(TAGS)
    legacy = json.loads(gzip.decompress((PREVIOUS/'results.json.gz').read_bytes()))
    counts = Counter()
    for tag, item in observed.items():
        node = tag.startswith('node-')
        modes = ['async_'] if node else ['sync', 'async_']
        for group in ('usage', 'verdicts'):
            assert item[group]['new'] == legacy[group]['after'][tag], (group, tag)
            counts[group] += sum(len(item[group]['new'][mode]) for mode in modes)
        for mode in modes:
            for name in ('wire', 'get'):
                old, new = [item[name][s] for s in ('old', 'new')]
                assert old['version'] == new['version'] == tag.split('-')[1]
                old, new = old[mode], new[mode]
                rows = inputs['wire']['rows'] if name == 'wire' else inputs['get']
                assert old.keys() == new.keys() == {r['name'] for r in rows}
                for row in rows:
                    key = row['name']
                    if name == 'wire':
                        sent = ['POST', row['target'], '0', row['key'], dict(row['request'], q4t_replay_only=True)]
                    else:
                        path = '/v1/evals/'+row['parent']+'/runs'
                        if row['route'] == 'detail':
                            path += '/'+row['key']
                        sent = [['GET', path, '0']]
                        if row['route'] == 'continuation':
                            sent.append(['GET', path+'?after='+row['first']['last_id'], '0'])
                    expected = row['result']
                    if node and expected in ('307','308'):
                        expected = 'lost'
                    assert old[key][0] == sent and new[key] == [sent, expected], (tag, mode, key, new[key][1])
                    counts[name+' pairs'] += 1
                    counts[name+' '+expected] += 1
                    if old[key][1] == 'ok' and expected == 'reject':
                        counts[name+' false accept'] += 1
                    elif old[key][1] != 'ok' and expected == 'ok':
                        assert key.endswith('/case')
                        counts[name+' false reject'] += 1
                    elif old[key][1] != expected:
                        assert old[key][1] == 'syntax' and key.endswith('/incomplete')
                        counts[name+' syntax'] += 1
            old, new = [item['identity'][s][mode] for s in ('old', 'new')]
            identities = ['key'] if tag == 'python-2.8.1' else ['key', 'workload']
            rows = inputs['identity']['rows']
            assert old.keys() == new.keys() == {i+'/'+r['name'] for i in identities for r in rows}
            for identity in identities:
                for row in rows:
                    key = identity+'/'+row['name']
                    call = ['POST', row['target'], '0', None, row['key'], dict(row['body'], q4t_replay_only=True)]
                    assert old[key] == [call]*(2 if identity == 'workload' else 1)
                    assert new[key] == [call]
                    counts[identity] += 1
    assert counts['key'] == 40 and counts['workload'] == 32
    assert counts['wire pairs'] == 1170 and counts['get pairs'] == 350
    assert counts['usage'] == 1920 and counts['verdicts'] == 390
    return dict(sorted(counts.items()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--save', action='store_true')
    args = parser.parse_args()
    if bool(args.sdk) != bool(args.directory) or (args.save and not args.sdk):
        parser.error('Use both --sdk and --directory for a fresh comparison')
    assert BASE['sha256'] == PINS['previous_archive_sha256']
    assert PINS['files'].keys() == BASE['files'].keys() and len(PINS['files']) == 5
    assert sorted(k for k,v in BASE['files'].items() if PINS['files'][k] != v) == PINS['changed']
    files(ROOT, PINS['files'])
    data = fixture()
    if args.sdk:
        assert hashlib.sha256((args.directory/'new.tar.gz').read_bytes()).hexdigest() == PINS['final_archive_sha256']
        observed = exercise(json.loads(args.sdk.read_bytes()), args.directory.resolve(), data)
        if not args.save:
            assert observed == json.loads(gzip.decompress(CAPTURE.read_bytes()))
    else:
        observed = json.loads(gzip.decompress(CAPTURE.read_bytes()))
    print(json.dumps(verify(observed, data)))
    if args.save:
        CAPTURE.write_bytes(gzip.compress(json.dumps(observed, separators=(',', ':'), sort_keys=True).encode(),
                                          mtime=0))


if __name__ == '__main__':
    main()
