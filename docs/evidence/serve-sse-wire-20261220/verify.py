"""Pair complete and malformed wire replies on the two versioned SDK readers."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import subprocess

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / 'serve-response-wire-20261220'
HELPERS = HERE.parent / 'serve-batch-wire-20261220'
BETA = HERE.parent / 'serve-sdk-beta-recovery-20261219'
TAGS = ('python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0')
CASES = runpy.run_path(str(HERE/'cases.py'))['fixtures'](HERE.parent)


def archived(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def receipts():
    old, new = [json.loads((p/'readback.json').read_bytes()) for p in (PREVIOUS, HERE)]
    assert new['previous_archive_sha256'] == old['final_archive_sha256'] != new['final_archive_sha256']
    assert old['files'].keys() == new['files'].keys() and len(new['files']) == 8
    assert sorted(k for k, v in old['files'].items() if new['files'][k] != v) == new['changed'] == [
        'tools/serve_responses/stream_client.' + ext for ext in ('mjs', 'py')]
    return dict(old=old, new=new)


def collect(sdk, directory, source):
    for version, receipt in receipts().items():
        for name, digest in receipt['files'].items():
            assert sha256((directory/version/name).read_bytes()).hexdigest() == digest
            if version == 'new':
                assert sha256((source/name).read_bytes()).hexdigest() == digest
    for name, digest in json.loads((HELPERS/'helpers.json').read_bytes())['current'].items():
        assert sha256((source/'tools/serve_responses'/name).read_bytes()).hexdigest() == digest
    prior = archived(PREVIOUS/'observed.json.gz')
    beta = archived(BETA/'results.json.gz')['new']
    controls = runpy.run_path(str(PREVIOUS/'cases.py'))['fixtures'](HERE.parent)
    legacy = runpy.run_path(str(BETA/'cases.py'))['fixtures']()
    env = {k: v for k, v in os.environ.items() if not k.startswith('OPENAI_')}

    def run(tag):
        def observe(root, py, js, payload, *args):
            cmd = ([sdk[tag], '-IB', py, root, *args] if tag.startswith('python-')
                   else ['node', js, root, *args, sdk[tag]])
            result = subprocess.run(cmd, input=json.dumps(payload).encode(), env=env,
                                    capture_output=True, timeout=60)
            if result.returncode:
                raise RuntimeError(tag, str(py), result.stderr[-1000:])
            return json.loads(result.stdout)

        paired = {v: observe(directory/v, HERE/'read.py', HERE/'read.mjs', CASES) for v in ('old', 'new')}

        assert observe(directory/'new', PREVIOUS/'wire.py', PREVIOUS/'wire.mjs', controls) == prior[tag]['new']
        assert observe(source, BETA/'python_probe.py', BETA/'node_probe.mjs', legacy, 'after') == beta[tag]
        return tag, paired

    with ThreadPoolExecutor(max_workers=3) as pool:
        data = dict(pool.map(run, TAGS))
    print('1670 wire and 420 prior SDK observations unchanged')
    return data


def expected(case, target):
    path, sep, query = target.partition('?')
    params = ['beta=true'] if case['beta'] else []
    method, route, key, body = 'POST', '/v1/responses', 'original', dict(case['request'], q4t_replay_only=True)
    if case['action'] == 'resume':
        method, route, key, body = 'GET', route+'/'+case['id'], None, None
        params += ['stream=true', 'starting_after=' + str(case['position'])]
    assert route == path and bool(sep) == bool(params)
    assert (sorted(query.split('&')) if query else []) == sorted(params)
    return [method, target, '0', None, key, body]


def verify(data):
    receipts()
    assert set(data) == set(TAGS)
    rows = CASES['rows']
    assert len(rows) == len({case['name'] for case in rows}) == 116
    counts = Counter()
    for tag, pair in data.items():
        modes = ('sync', 'async_') if tag.startswith('python-') else ('async_',)
        old, new = pair['old'], pair['new']
        assert old.keys() == new.keys() == {'version', *modes}
        assert old['version'] == new['version'] == tag.split('-')[1]
        for mode in modes:
            assert old[mode].keys() == new[mode].keys() == {c['name'] for c in rows}
            for case in rows:
                name = case['name']
                previous, current = old[mode][name], new[mode][name]
                assert previous[0] == current[0] == expected(case, current[0][1]), (tag, mode, name)
                verdict = case['result']
                if verdict == 'disconnect':
                    assert previous == current
                    verdict = ('lost' if tag.startswith('node-') else
                               'ReadError' if tag.startswith('python-2') else 'APIConnectionError')
                if verdict == 'ok':
                    assert previous == current
                assert current[1] == verdict, (tag, mode, name, current[1])
                if name.endswith('/duplicate-sequence'):
                    assert previous[1] == 'ok' and current[1] == 'protocol'
                terminal = verdict == 'ok' if case['action'] == 'resume' else None
                assert current[2:4] == [case['seq'], terminal], (tag, name, current[2:4])
                if verdict == 'protocol' and not name.endswith('/partial'):
                    state = ['closed']
                elif name.endswith('/done') and (
                        mode == 'sync' or tag.startswith('python-2') or tag == 'node-7.47.0'):
                    state = ['closed']
                else:
                    state = ['lost' if case['result'] == 'disconnect' else 'eof']
                    if tag.startswith('python-'):
                        state.append('closed')
                assert current[4] == state, (tag, name, current[4])
                counts[previous[1], current[1]] += 1
    assert counts == {('ok', 'protocol'): 508, ('ok', 'ok'): 360, ('protocol', 'protocol'): 180,
                      ('UnicodeDecodeError', 'protocol'): 32, ('JSONDecodeError', 'protocol'): 32,
                      ('SyntaxError', 'protocol'): 8, ('ReadError', 'ReadError'): 16,
                      ('APIConnectionError', 'APIConnectionError'): 16, ('lost', 'lost'): 8}, counts
    print('1160 pairs, 508 false accepts corrected, 760 protocol errors, 360 valid and 40 interrupted')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--sdk', type=Path)
    parser.add_argument('--directory', type=Path)
    parser.add_argument('--source', type=Path, default=HERE.parents[2])
    parser.add_argument('--save', action='store_true')
    args = parser.parse_args()
    if bool(args.sdk) != bool(args.directory) or (args.save and not args.sdk):
        parser.error('Provide --sdk and --directory together to run or save SDK observations')
    target = HERE/'observed.json.gz'
    results = (collect(json.loads(args.sdk.read_bytes()), args.directory.resolve(), args.source.resolve())
               if args.sdk else archived(target))
    verify(results)
    if args.save:
        with target.open('xb') as output:
            output.write(gzip.compress(json.dumps(results, separators=(',', ':')).encode(), mtime=0))
    else:
        assert results == archived(target)
