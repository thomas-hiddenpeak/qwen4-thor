"""Cross-check the archived native projections using six SDKs and memory transports."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
STORED = runpy.run_path(str(HERE / 'native.py'))
PREVIOUS = runpy.run_path(str(HERE.parent / 'serve-history-structured-20261221' / 'verify.py'))
FOLDERS, TAGS = PREVIOUS['FOLDERS'], PREVIOUS['TAGS']
SELECT = STORED['SELECT']


def read(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def variants(native):
    for label in STORED['GOOD']:
        for view in ('default', 'selected'):
            key = label + '/' + view
            row = native['current'][key + '/single']['value']
            yield key, [row], view == 'selected', True, True
    for view in ('default', 'selected'):
        row = native['legacy']['both/' + view + '/single']['value']
        yield 'legacy/' + view, [row], view == 'selected', True, view == 'default'
    for key, source in STORED['BAD'].items():
        row = dict(STORED['item'](source), id='bad')
        # The previous reader already checked types and unknown fields.
        shape = key not in ('null_url', 'null_file', 'extra')
        yield 'bad/' + key, [row], True, shape, False
        if 'file_id' in source and 'image_url' not in source:
            yield 'visible/' + key, [row], False, shape, False
    row = native['current']['url/selected/single']['value']
    yield 'wrong-view', [row], False, False, False
    raw = json.dumps(STORED['item'](STORED['BAD']['both']))
    yield 'opaque', [dict(type='function_call_output', status='completed', call_id='c',
                          id='opaque', output=raw)], True, True, True
    thor = read(HERE.parent / 'serve-native-computer-20261221' / 'thor.json.gz')
    assert thor['status'] == 'PASS'
    records = {r['name']:r for r in thor['requests']}
    for tool in ('modern', 'preview'):
        for view in ('page', 'selected'):
            key = tool + '-' + view
            request = records[key]
            assert request['status'] == 200 and (SELECT in request['path']) == (view == 'selected')
            rows = request['response']['data']
            assert rows[-1]['type'] == 'computer_call_output'
            yield key, rows, view == 'selected', True, True


def cases(group, native):
    single = group == 'single'
    for row in PREVIOUS['cases'](group):
        row['old'] = row['ok']
        if row['name'].split('/')[-1] in ('redacted', 'screenshot'):
            assert row['ok'] and row['include'] == [SELECT]
            row['ok'] = False
        if row['name'].endswith('continue'):
            for multi in ([False, True] if row['beta'] else [False]):
                for name, items, selected, old, ok in variants(native):
                    if not single:
                        items = [dict(id='earlier', type='compaction', encrypted_content='kept'), *items]
                    value = items[-1] if single else dict(object='list', data=items, first_id=items[0]['id'],
                                                         last_id=items[-1]['id'], has_more=True)
                    options = [SELECT] if selected else []
                    prefix = ('beta/' if row['beta'] else '') + ('multi/' if multi else '')
                    yield dict(row, name=prefix + 'source/' + name, raw=json.dumps(value), multi=multi,
                               item=items[-1]['id'], include=options, query=dict(row['query'], include=options),
                               old=old, ok=ok)
        yield row


def collect(paths, source, matrix):
    sdk = json.loads(paths.read_bytes())

    def probe(group, tag):
        folder = HERE.parent / FOLDERS[group]
        command = ([sdk[tag], '-IB', folder / 'probe.py', source] if tag.startswith('python-')
                   else ['node', folder / 'probe.mjs', source, sdk[tag]])
        payload = json.dumps(matrix[group]).encode()
        return json.loads(subprocess.check_output(command, input=payload, timeout=90))

    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {(g, t):pool.submit(probe, g, t) for g in FOLDERS for t in TAGS}
        return {g:{t:jobs[g,t].result() for t in TAGS} for g in FOLDERS}


def check(record, matrix, phase):
    results = Counter()
    assert record.keys() == FOLDERS.keys()
    for group, runs in record.items():
        assert runs.keys() == set(TAGS)
        for tag, obs in runs.items():
            modes = ['node'] if tag.startswith('node-') else ['sync', 'async_']
            auth = ['key'] if tag == 'python-2.8.1' else ['key', 'workload']
            assert obs['version'] == tag.split('-')[1] and set(obs) == {'version', *modes}
            for mode in modes:
                assert len(obs[mode]) == len(matrix[group]) * len(auth)
                for row in matrix[group]:
                    path = '/gateway/v1/' + ('responses/' + row['id'] + '/input_items' if group == 'inputs'
                                             else 'conversations/' + row['id'] + '/items')
                    query = [['include[]', v] for v in row['include']]
                    if group == 'single':
                        path += '/' + row['item']
                    else:
                        query += [['order', 'asc'], ['limit', '10']]
                    if row['after']:
                        query.append(['after', 'cursor'])
                    if row['beta']:
                        query.append(['beta', 'true'])
                    header = 'responses_multi_agent=v1' if row['multi'] else None
                    accept = row['old' if phase == 'before' else 'ok']
                    for identity in auth:
                        label = identity + '/' + row['name']
                        got = obs[mode][label]
                        assert got == dict(trace=[['GET', path, sorted(query), '0', header]],
                                           outcome=json.loads(row['raw']) if accept else 'reject'), (
                                               group, tag, mode, label, accept, str(got)[:200])
                        results['valid' if row['ok'] else 'changed' if row['old'] else 'refused'] += 1
    print(phase, dict(results), sum(results.values()), 'GETs')
    return results


def pins(folder):
    return {n:sha256((folder / n).read_bytes()).hexdigest() for n in ('write_client.py', 'write_client.mjs')}


if __name__ == '__main__':
    native = read(HERE / 'native.json.gz')
    STORED['verify'](native)
    matrix = {group:list(cases(group, native)) for group in FOLDERS}
    if len(sys.argv) > 1:
        sdk, old, new = map(Path, sys.argv[1:])
        hashes = {}
        for phase, source in [('before', old), ('after', new)]:
            hashes[phase] = pins(source)
            value = collect(sdk, source, matrix)
            (HERE / (phase + '.json.gz')).write_bytes(gzip.compress(json.dumps(value).encode(), mtime=0))
        (HERE / 'helpers.json').write_text(json.dumps(hashes, indent=2) + '\n')
    helpers = json.loads((HERE / 'helpers.json').read_bytes())
    assert pins(ROOT / 'tools/serve_responses') == helpers['after']
    for phase in ('before', 'after'):
        counts = check(read(HERE / (phase + '.json.gz')), matrix, phase)
        assert counts == dict(valid=4302, refused=5004, changed=1980)
