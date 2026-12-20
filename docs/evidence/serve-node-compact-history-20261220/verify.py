"""Verify archived SDK lookups, compact continuations and standalone reader identities."""
import gzip
import hashlib
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
NODE = HERE.parent/'serve-node-compact-tools-20261220'
PYTHON = HERE.parent/'serve-python-compact-wire-20261220'
WINDOWS = runpy.run_path(str(HERE/'cases.py'))['cases']
ROWS = runpy.run_path(str(HERE/'receipts.py'))['rows']


def archived(folder):
    return json.loads(gzip.decompress((folder/'observations.json.gz').read_bytes()))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    # In these fixtures JS writes integral scores as -1, not -1.0. The old
    # implementation also forwarded an isolated escaped surrogate.
    def number(s):
        n = float(s)
        assert n.is_integer() and abs(n) < 2**53
        return int(n)
    body = json.loads(json.dumps(value), parse_float=number)
    text = json.dumps(body, ensure_ascii=False, separators=(',', ':'))
    return sha(text.encode('utf-8', 'backslashreplace'))


def windows(tag, old):
    accepted = {'review-bad-utf8-text', 'review-citation', 'input-marker', 'input-function',
                'input-reasoning', 'input-command'}
    rejected = {'review-local-alias', 'input-web-no-action', 'input-web-empty-results',
                'input-web-null-results', 'input-web-observed', 'input-web-search',
                'web-completed', 'web-in_progress', 'web-searching', 'web-failed', 'web-incomplete'}
    results = {}
    for row in WINDOWS(tag):
        key = row['key']
        route, name = key.split('/', 1)
        assert key not in results
        ok = row['valid']
        if old and name in accepted | rejected:
            assert ok == (name in rejected)
            ok = not ok
        calls = [['/v1/responses/compact'+('?beta=true' if route == 'beta' else ''), digest(row['request'])]]
        if ok:
            items = json.loads(row['raw'])['output']
            body = dict(row.get('resume', dict(model=row['request']['model'], input=items, store=False)))
            assert body['input'][:len(items)] == items
            body['input'] = items + body['input'][len(items):]
            calls.append(['/v1/responses', digest(body)])
        results[key] = dict(accepted=ok, sent=calls)
    assert len(results) == 165 and sum(v['accepted'] for v in results.values()) == (47 if old else 57)
    return results


def lookups(tag, version):
    python = tag.startswith('python-')
    modes = ('sync', 'async') if python else ('async',)
    assert len(ROWS) == 47
    def accepted(row):
        name = row['name']
        ok = row['valid'] if python else row.get('node', row['valid'])
        if version == 'old':
            if name in {'reference/visible', 'reference/hidden', 'reference/missing', 'both',
                        'large', 'exact', 'unicode/astral'} or name.startswith('ref/exponent/'):
                return False
            if name in {'restore/no-source', 'restore/bad-width', 'restore/extra', 'query/unpaired'}:
                return True
            if name.startswith('match/rounded/'):
                return True
        if version == 'review' and ('/rounded/' in name or name.endswith('/unpaired') or name == 'large'):
            return True
        return ok
    return [[row['name'], mode, accepted(row), ['0']] for mode in modes for row in ROWS]


def check_public_delta():
    # Reconstruct both previous documents in memory. Index churn in the
    # standalone readers must not conceal changes to any other schema.
    for filename, previous in [
        ('serve-application-v1.schema.json', '3e4c2684f193fe11ae4fb09c94662c37cd20fe41ab699408082c79462d0da612'),
        ('serve-openapi-bundle-v1.json', '005934f9bd3368068405ea1a3c2ae5b39cf94d0ebcc531cd511d16338ef53454'),
    ]:
        doc = json.loads((ROOT/'docs'/filename).read_bytes())
        app = doc if '$defs' in doc else doc['components']['schemas']['serve-application-v1.schema.json']
        defs = app['$defs']
        web = defs['142']
        assert web['required'] == ['id', 'status', 'type']
        assert web['properties'].pop('results')['$ref'].endswith('/$defs/web_history_images')
        web['required'].insert(0, 'action')
        added = [key for key in defs if key.startswith('web_history_')]
        assert len(added) == 10
        for key in added:
            del defs[key]
        assert sha((json.dumps(doc, ensure_ascii=False, indent=2)+'\n').encode()) == previous


def main():
    assert __debug__
    check_public_delta()
    new = json.loads((HERE/'readback.json').read_bytes())
    old = json.loads((NODE/'readback.json').read_bytes())
    assert new['previous_archive_sha256'] == old['final_archive_sha256']
    assert new['files'].keys() == old['files'].keys() and len(new['files']) == 8
    assert sorted(k for k,v in new['files'].items() if v != old['files'][k]) == new['changed'] == [
        'tools/serve_responses/stream_client.'+suffix for suffix in ('d.mts', 'mjs', 'py')]
    for name, identity in new['files'].items():
        assert sha((ROOT/name).read_bytes()) == identity
    data = archived(HERE)
    assert data['node'] == 'v24.18.0' and data['compiler'] == 'Version 5.9.3'
    tests = data['tests']
    assert 'broken key' in tests['first'] and '# fail 1' in tests['first']
    assert '# pass 8\n# fail 0' in tests['unit']
    assert 'FAILED (failures=1, errors=1)' in tests['web-before']
    assert 'Ran 2 tests' in tests['web-after'] and tests['web-after'].strip().endswith('OK')
    assert '# fail 1' in tests['web-before.mjs'] and '# pass 1' in tests['web-after.mjs']
    node, python = archived(NODE)['runs'], archived(PYTHON)
    assert len(node) == 2 and len(python) == 4
    assert data['windows'].keys() == node.keys()
    assert data['lookups'].keys() == data['replays'].keys() == node.keys() | python.keys()
    for tag, runs in data['lookups'].items():
        assert runs == {key: lookups(tag, key) for key in ('old', 'review', 'new')}
    assert data['review']['final_archive_sha256'] == '4a00f3906bb1b0bd67245c45810ebfdaf187b384dad044dd0086e207c00daf87'
    pairs = [runs for runs in data['lookups'].values()]
    assert sum(r[2] for runs in pairs for r in runs['new']) == 218
    for key, expected in [('old', (80,108)), ('review', (102,0))]:
        results = [(a[2],b[2]) for runs in pairs for a,b in zip(runs[key],runs['new'])]
        assert (results.count((True,False)),results.count((False,True))) == expected
    for tag, runs in data['windows'].items():
        for key, bundle in [('old', old), ('new', new)]:
            expected = windows(tag, key == 'old')
            assert runs[key]['results'].keys() == expected.keys()
            for name, row in expected.items():
                assert runs[key]['results'][name] == row, (tag, key, name)
            assert runs[key]['files'] == {k: bundle['files'][k] for k in new['changed'][:2]}
        assert 'error TS2322' in runs['old']['tsc'] and 'error TS2339' in runs['old']['tsc']
        assert not runs['new']['tsc'] and 'source(find)' in data['replays'][tag]['compiled']
        raw = json.dumps(node[tag]['examples'], separators=(',', ':'), ensure_ascii=False)
        assert data['replays'][tag]['examples'] == sha((raw+'\n').encode())
    for tag, baseline in python.items():
        run = data['replays'][tag]
        for key in ('examples','new'):
            assert run[key] == sha((json.dumps(baseline[key])+'\n').encode())
        assert 'Ran 20 tests' in run['unit'] and run['unit'].strip().endswith('OK')
    print('History: 330 Node windows (114 sent), 470 lookups per archive, 6 SDKs, prior wire replays matched.')


if __name__ == '__main__':
    main()
