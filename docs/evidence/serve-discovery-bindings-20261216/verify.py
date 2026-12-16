"""Check the recorded offline SDK comparisons and both package identities."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from replay import samples

SDK = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}


def read(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def decision(name, row, accept):
    kind, variant = name.split('-', 1) if '-' in name else (name, '')
    position = None
    if row['wire'] is not None:
        position = 15 if accept and kind != 'stored' else 5 if kind == 'suffix' else 1
    result = ['accept' if accept else 'reject', position, 2 if kind == 'stored' else 1]
    if not accept:
        if kind == 'inferred':
            result.append('Function arguments differ from declaration')
        elif (kind in ('resume', 'sse') and variant in ('added', 'done', 'terminal')
              or kind == 'stored' and variant in ('added', 'terminal')):
            result.append('Tool snapshot differs from terminal')
        else:
            result.append('Discovery differs from deferred declarations')
    return result


def verify():
    checks = read(HERE/'checks.json.gz')
    assert checks['check-02.py.log'].count(' ... ok\n') == 171 and checks['check-02.py.log'].rstrip().endswith('OK')
    assert {'# pass 162', '# fail 0', '# skipped 0', '# cancelled 0'} <= set(checks['check-02.mjs.log'].splitlines())
    assert checks['tsc_exit'] == 0 and checks['unchanged_types'] and '--strict' in checks['tsc']
    assert checks['implicit.log'].endswith('accepted True\n')
    assert "AssertionError: ('matched-client', False)" in checks['prior-regression.log']
    historical = read(HERE.parent/'serve-response-tool-discovery-20261214/after.json')
    assert historical['matched-client'] and len(historical) == 76
    revised = read(HERE/'history.json')
    assert revised == historical | {'matched-client': False, 'matching-context': True}
    assert sum(revised.values()) == 18
    current = read(HERE/'readback.json')
    prior = read(HERE.parent/'serve-response-checkpoint-20261216/readback.json')
    assert current['previous_archive_sha256'] == prior['final_archive_sha256'] != current['final_archive_sha256']
    assert current['files'].keys() == prior['files'].keys() and len(current['files']) == 8
    paths = {'tools/serve_responses/stream_client.' + ext for ext in ('py', 'mjs')}
    assert {p for p, h in current['files'].items() if prior['files'][p] != h} == paths == set(current['changed'])
    rows = samples()
    assert hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest() == checks['matrix_sha256']
    assert len(rows) == 42 and sum(v['valid'] for v in rows.values()) == 13
    assert sum(k.startswith('stored-') for k in rows) == 6
    for stage, proof, recorded in [('before', prior, read(HERE/'before.json.gz')),
                                   ('first', checks['first_package'], checks['first']),
                                   ('after', current, read(HERE/'after.json.gz'))]:
        assert recorded['readers'] == {Path(p).name: proof['files'][p] for p in paths}
        assert set(recorded['results']) == SDK
        expected = {k: decision(k, v, v['valid'] or stage == 'before') for k,v in rows.items()
                    if stage != 'first' or not k.startswith('inferred-')}
        assert all(decisions == expected for decisions in recorded['results'].values())
        if stage != 'first':
            assert sum(row[2] for row in expected.values()) == 48
    print('PASS 333 unit tests, 77 history cases, six SDKs, 78 retained and 174 rejected. Offline only.')


if __name__ == '__main__':
    verify()
