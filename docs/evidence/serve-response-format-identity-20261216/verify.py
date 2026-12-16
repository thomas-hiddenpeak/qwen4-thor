"""Check the stored SDK comparisons, cursor decisions and standalone source identities."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from matrix import matrix


def readback(folder):
    return json.loads((folder / 'readback.json').read_bytes())


if __name__ == '__main__':
    data = json.loads(gzip.decompress((HERE / 'observations.json.gz').read_bytes()))
    before = readback(HERE.parent / 'serve-reader-history-20261216')
    now = readback(HERE)
    assert now['previous_archive_sha256'] == before['final_archive_sha256']
    assert now['files'].keys() == before['files'].keys() and len(now['files']) == 8
    changed = {p for p, digest in now['files'].items() if before['files'][p] != digest}
    assert changed == set(now['changed']) == {'tools/serve_responses/stream_client.' + ext
                                             for ext in ('py', 'mjs')}
    for p, digest in now['files'].items():
        assert sha256((ROOT / p).read_bytes()).hexdigest() == digest
    logs = data['tests']
    assert 'Ran 156 tests' in logs['py'] and logs['py'].rstrip().endswith('OK')
    assert logs['py'].count(' ... ok\n') == 156
    for row in ('# pass 147', '# fail 0', '# skipped 0', '# cancelled 0'):
        assert row in logs['mjs'].splitlines()
    samples = matrix()
    assert len(samples) == 50 and sum(r['valid'] for r in samples.values()) == 8
    expected = {k: [r['valid'], r['checkpoint']] for k, r in samples.items()}
    unchecked = {k: [True, 19 if r['mode'] == 'stream' else r['checkpoint']] for k, r in samples.items()}
    for group, meta, decisions in [('before', before, unchecked), ('current', now, expected)]:
        report = data[group]
        assert report['readers'] == {Path(p).name: h for p, h in meta['files'].items()
                                     if p.startswith('tools/serve_responses/')}
        assert set(report['results']) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                                          'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
        for sdk, observed in report['results'].items():
            assert observed == decisions, sdk
    print('303 reader tests, 48 accepted and 252 rejected SDK projections with expected cursors.')
