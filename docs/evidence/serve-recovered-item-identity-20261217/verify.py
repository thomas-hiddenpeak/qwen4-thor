"""Rebuild the lookup matrix and compare native, old and final results offline."""
import ast
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path[:0] = [str(here), str(root)]
from matrix import matrix
from native import examples, PIN
from tools.ci.client_handoff import FILES


def digest(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def load(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def check(data):
    prev = load(here.parent/'serve-inline-output-values-20261217/readback.json')
    meta = load(here/'readback.json')
    assert meta['previous_archive_sha256'] == prev['final_archive_sha256'] != meta['final_archive_sha256']
    assert [f for f in FILES if prev['files'][f] != meta['files'][f]] == meta['changed'] == list(FILES[-2:])
    assert meta['files'] == {k: sha256((root/k).read_bytes()).hexdigest() for k in FILES}
    source = (root/FILES[-1]).read_text()
    assert data['shared'] == {fn.name: digest(ast.get_source_segment(source, fn)) for fn in ast.parse(source).body
                              if isinstance(fn, ast.FunctionDef) and fn.name in ('_check_schema_value', '_receipt_json')}
    assert len(data['shared']) == 2
    for key, count in [('py', 211), ('contract', 32)]:
        assert f'Ran {count} tests' in data['tests'][key] and data['tests'][key].strip().endswith('OK')
    for line in ('# pass 202', '# fail 0', '# skipped 0', '# cancelled 0'):
        assert line in data['tests']['mjs'].splitlines()

    native = data['native']
    assert native['disk_sha256'] == load(PIN)['link']['disk_sha256']
    assert len(data['revised']) == 7
    assert Counter(row['write']['status'] for _, row in data['revised']) == {400: 6, 409: 1}
    records = native['records']
    assert len(records) == 49 and set(records) == {n for n, _, _ in examples()}
    for name, items, query in examples():
        r = records[name]
        assert r['body'] == dict(items=items) and r['key'] == 'write-' + name
        assert r['path'].startswith('/v1/conversations/conv_') and r['path'].endswith('/items'+query)
        if name in ('audio', 'nulls', 'prior_custom'):
            assert r['write']['status'] == 400 and r['replay'] is None
        else:
            assert r['write']['status'] == 200 and r['replay'] == r['write']
    source = matrix(native)
    assert data['wire'] == digest(source)
    rows = source['rows']
    assert len(rows) == len({r['name'] for r in rows}) == 192
    assert Counter(r['status'] for r in rows) == {200: 182, 409: 6, 503: 3, 0: 1}
    assert sum(r['name'].startswith('native-') for r in rows) == 46
    assert sum(r['name'].startswith('change-') for r in rows) == 106
    first = set(data['first_cases'])
    assert len(first) == 116
    total = 0
    sdks = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    assert all(set(b) == sdks for b in [*data['before'], data['first'], data['final']])
    for sdk in sdks:
        modes = {'node'} if sdk.startswith('node') else {'sync', 'async'}
        assert set(data['final'][sdk]) == modes
        for mode in modes:
            expected = [[r['name'], r['expect'], 1] for r in rows]
            assert data['final'][sdk][mode] == expected
            total += len(expected)
            assert data['first'][sdk][mode] == [r for r in expected if r[0] in first]
            for i, reported in enumerate(data['before']):
                batch = [r for r in expected if (r[0] in first) == (i == 0)]
                original = reported[sdk][mode]
                assert [r[0] for r in original] == [r[0] for r in batch]
                bad = [r for r, ref in zip(original, batch) if r != ref]
                assert len(bad) == (51 if i == 0 else 52)
                assert all(r[0].startswith('change-') and r[1:] == ['ok', 1] for r in bad)
    assert total == 1920


if __name__ == '__main__':
    check(load(here/'results.json.gz'))
    print('PASS 46 native receipts, 106 altered, 40 regressions, 1920 final POSTs, 445 tests')
