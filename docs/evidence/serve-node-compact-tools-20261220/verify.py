"""Recompute the expected wire observations from retained SDK and Thor records."""
import gzip
import hashlib
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CASES = runpy.run_path(str(HERE/'cases.py'))['cases']


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def windows(tag):
    expected = {}
    native = 0
    for row in CASES(tag):
        key = row['key']
        assert key not in expected
        path = '/v1/responses/compact' + ('?beta=true' if key.startswith('beta/') else '')
        calls = [[path, digest(row['request'])]]
        entry = dict(status='rejected', sent=calls)
        if row['valid']:
            window = row['window']
            resume = row.get('resume', dict(model=row['request']['model'], input=window['output'], store=False))
            if '/native-' in key:
                assert row['reply']['object'] == 'response'
                assert resume['input'][:len(window['output'])] == window['output']
                native += 1
            calls.append(['/v1/responses', digest(resume)])
            entry.update(status='sent', window=digest(window))
        expected[key] = entry
    assert len(expected) == 223 and native == 5
    assert sum(v['status'] == 'sent' for v in expected.values()) == 51
    return expected


def faults():
    errors = dict.fromkeys('range length mime duplicate utf8 truncated empty usage invalid precision policy phase orphan'.split(), 200)
    errors.update(partial=206)
    errors.update({'http-'+str(n): n for n in (400, 401, 429, 502)})
    return {tag+'/'+name: dict(path='/v1/responses/compact'+suffix, status=status, count=1)
            for tag, suffix in [('standard', ''), ('beta', '?beta=true')]
            for name, status in errors.items()}


def main():
    assert __debug__
    bundle = json.loads((HERE/'readback.json').read_bytes())
    previous = json.loads((HERE.parent/'serve-sse-wire-20261220/readback.json').read_bytes())
    assert bundle['previous_archive_sha256'] == previous['final_archive_sha256']
    assert bundle['files'].keys() == previous['files'].keys() and len(bundle['files']) == 8
    changed = {k: v for k, v in bundle['files'].items() if previous['files'][k] != v}
    assert sorted(changed) == bundle['changed'] == [
        'tools/serve_responses/stream_client.d.mts', 'tools/serve_responses/stream_client.mjs']
    for name, sha in bundle['files'].items():
        assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == sha, name
    data = json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes()))
    assert data['node'] == 'v24.18.0' and data['compiler'] == 'Version 5.9.3'
    baseline = (HERE/'first-review.tap').read_text()
    assert '# fail 2' in baseline and all(token in baseline for token in (
        '9007199254740993', 'user phase', 'orphan local', 'skipped search', 'image empty'))
    assert '# pass 6\n# fail 0' in data['tests']
    assert set(data['runs']) == {'node-6.34.0', 'node-7.47.0'}
    for tag, run in data['runs'].items():
        assert 'error TS2367' in run['baseline']
        if tag == 'node-7.47.0':
            assert 'error TS2339' in run['baseline']
        assert 'ids.push(item.id)' in run['compiled'] and 'readCompactWindow(pending)' in run['compiled']
        assert run['modules'] == changed
        assert run['examples']['negative'] == faults()
        actual = run['examples']['results']
        expected = windows(tag)
        assert actual.keys() == expected.keys()
        for key, value in expected.items():
            assert actual[key] == value, (tag, key)
    example = (HERE/'client.mts').read_text().split('import type {CompactWindowItem}')[0].rstrip()
    assert example in (ROOT/'docs/SERVE_ACCESS.md').read_text()
    print('Compact Node: 2 SDKs, 102 continuations (10 retained Thor cases), 344 rejected windows, 72 faults.')


if __name__ == '__main__':
    main()
