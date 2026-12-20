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
PREVIOUS = HERE.parent / 'serve-recovery-identity-20261220'
LOSS = HERE.parent / 'serve-read-after-loss-20261220'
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
    for name, digest in json.loads((LOSS/'helpers.json').read_bytes())['current'].items():
        assert sha256((source/'tools/serve_responses'/name).read_bytes()).hexdigest() == digest
    prior = archived(PREVIOUS/'observed.json.gz')
    loss = archived(LOSS/'observed.json.gz')
    beta = archived(BETA/'results.json.gz')['new']
    controls = [(stage, runpy.run_path(str(stage/'verify.py' if stage == PREVIOUS else stage/'cases.py'))
                 ['fixtures']()) for stage in (PREVIOUS, LOSS, BETA)]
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

        paired = {v: observe(directory/v, HERE/'wire.py', HERE/'wire.mjs', CASES) for v in ('old', 'new')}
        for stage, payload in controls:
            if stage == PREVIOUS:
                assert observe(directory/'new', stage/'identity.py', stage/'identity.mjs', payload) == (
                    prior[tag]['new']), tag
            elif stage == LOSS:
                assert observe(source, stage/'read.py', stage/'read.mjs', payload) == {
                    k: value for k, value in loss[tag].items() if k not in ('current', 'previous')}, tag
            else:
                assert observe(source, stage/'python_probe.py', stage/'node_probe.mjs', payload, 'after') == (
                    beta[tag]), tag
        return tag, paired

    with ThreadPoolExecutor(max_workers=3) as pool:
        data = dict(pool.map(run, TAGS))
    print('560 readbacks after loss, 234 identity cases and 420 SDK controls unchanged')
    return data


def expected(case, target):
    action = case['action']
    method = 'GET' if action in ('retrieve', 'resume') else 'POST'
    path = '/v1/responses'
    if action in ('retrieve', 'cancel', 'resume'):
        path += '/' + case['id']
    if action == 'cancel':
        path += '/cancel'
    if action == 'conversation':
        path = '/v1/conversations'
    multi = case['beta'] and action in ('recover', 'cancel')
    marked = action in ('recover', 'conversation', 'stream')
    params = ['beta=true'] if case['beta'] else []
    if action == 'resume':
        params += ['stream=true', 'starting_after=' + str(case['position'])]
    route, sep, query = target.partition('?')
    assert route == path and bool(sep) == bool(params)
    assert (sorted(query.split('&')) if query else []) == sorted(params)
    return [method, target, '0',
            'responses_multi_agent=v1' if multi else None, 'original' if marked else None,
            dict(case['request'], q4t_replay_only=True) if marked else None]


def verify(data):
    receipts()
    assert set(data) == set(TAGS)
    rows = CASES['rows']
    assert len(rows) == len({case['name'] for case in rows}) == 167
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
                assert current[1] == case['result'], (tag, mode, name, current[1])
                if name.endswith(('/uppercase', '/space')):
                    prior = 'ok'
                    if tag.startswith('python-') and name.startswith('conversation/'):
                        prior = 'protocol'
                    if tag == 'node-6.34.0' and name.endswith('/uppercase'):
                        prior = 'protocol' if name.startswith('conversation/') else 'TypeError'
                    assert previous[1] == prior and current[1] == 'ok'
                elif current[1] != 'protocol':
                    assert previous == current
                if name.startswith('beta-retrieve/') and name.partition('/')[2] in (
                        '202', '206', 'duplicate-id', 'duplicate-object', 'duplicate-status', 'duplicate-model'):
                    assert previous[1] == 'ok' and current[1] == 'protocol'
                counts[previous[1], current[1]] += 1
    assert counts == {('ok', 'protocol'): 1062, ('UnicodeDecodeError', 'protocol'): 56,
                      ('TypeError', 'protocol'): 6, ('protocol', 'protocol'): 16,
                      ('protocol', 'ok'): 17, ('TypeError', 'ok'): 1,
                      ('ok', 'ok'): 242, ('pending', 'pending'): 60,
                      **{(s, s): 70 for s in ('401', '404', '503')}}, counts
    print('1670 pairs, 1062 false accepts and 18 MIME errors corrected, 1140 protocol errors, 512 unchanged')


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
