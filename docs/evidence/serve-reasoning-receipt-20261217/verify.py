"""Check both reader versions, original wire inputs and commit decisions offline."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from matrix import matrix, handoffs, generation_options


def readback(folder):
    return json.loads((folder / 'readback.json').read_bytes())


def verify_reports(data, previous, current):
    samples = matrix()
    programs = handoffs()
    assert len(samples) == 56 and len(programs) == 8
    assert not set(samples).intersection(programs)
    options = generation_options()
    assert len(options) == 24
    rows = {**samples, **programs, **options}
    assert len(rows) == 88
    assert sum(row['valid'] for row in rows.values()) == 20
    sdks = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
            'node-6.34.0', 'node-7.47.0'}
    for which, meta in [('before', previous), ('priortools', previous),
                        ('prior-settings', previous), ('packaged', current)]:
        report = data[which]
        assert set(report['results']) == sdks
        assert report['readers'] == {Path(p).name: h for p, h in meta['files'].items()
                                     if p.startswith('tools/serve_responses/')}
    expected = {name: [row['valid'], row['checkpoint']] for name, row in rows.items()}
    old = {name: [True, {'stream': 17 if name.startswith(('primary-', 'fallback-')) else 19,
                         'direct': None, 'lookup': 1}[row['mode']]] for name, row in rows.items()}
    for sdk in sdks:
        before, prior = (data[part]['results'][sdk] for part in ('before', 'priortools'))
        assert before.keys() == samples.keys() and prior.keys() == programs.keys()
        settings = data['prior-settings']['results'][sdk]
        assert settings.keys() == options.keys()
        assert {**before, **prior, **settings} == old, sdk
        assert data['packaged']['results'][sdk] == expected, sdk
    posts = sum(row['mode'] == 'direct' for row in rows.values())
    lookups = sum(row['mode'] == 'lookup' and row['checkpoint'] == 1 for row in rows.values())
    assert posts * len(sdks) == 150 and (len(rows) - posts + lookups) * len(sdks) == 474


def main():
    data = json.loads(gzip.decompress((HERE / 'observations.json.gz').read_bytes()))
    before = readback(HERE.parent / 'serve-recovered-item-identity-20261217')
    now = readback(HERE)
    assert now['previous_archive_sha256'] == before['final_archive_sha256']
    assert now['files'].keys() == before['files'].keys() and len(now['files']) == 8
    changed = {p for p, digest in now['files'].items() if before['files'][p] != digest}
    assert changed == set(now['changed']) == {'tools/serve_responses/stream_client.' + ext
                                             for ext in ('py', 'mjs')}
    assert set(data['tested']) == changed | {p.replace('/stream_', '/test_stream_') for p in changed}
    for paths in (now['files'], data['tested']):
        for p, digest in paths.items():
            assert sha256((ROOT / p).read_bytes()).hexdigest() == digest
    logs = data['tests']
    assert 'Ran 216 tests' in logs['py'] and logs['py'].rstrip().endswith('OK')
    assert logs['py'].count(' ... ok\n') == 216
    for row in ('# tests 207', '# pass 207', '# fail 0', '# skipped 0', '# cancelled 0', '# todo 0'):
        assert row in logs['mjs'].splitlines()
    verify_reports(data, before, now)
    print('423 reader tests, 120 accepted and 408 rejected projections with expected cursors.')


if __name__ == '__main__':
    main()
