"""Verify successful-body bounds and cursor safety in ten SDK interfaces."""
import gzip
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent/'serve-file-page-recovery-20261217'


def verify():
    receipt = json.loads((HERE/'change-validation.json').read_bytes())
    for path, digest in receipt['inputs'].items():
        assert sha256((ROOT/path).read_bytes()).hexdigest() == digest, path
    data = json.loads(gzip.decompress((HERE/'results.json.gz').read_bytes()))
    assert data['controls'] == json.loads(gzip.decompress((PRIOR/'clients.json.gz').read_bytes()))
    assert data['controls'].keys() == {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1',
                                       'node-6.34.0','node-7.47.0'}
    assert all(data[k].keys() == data['controls'].keys() for k in ('before', 'first', 'after'))
    controls = active = tested = 0
    success = {'single', 'full', 'exact', 'split', 'special'}
    headers = {'partial', 'range', 'media'}
    failures = headers | {'over_by_one', 'too_large', 'encoding', 'duplicate', 'other',
                          'nested', 'malformed', 'tail'}
    for name, client in data['controls'].items():
        lang, version = name.split('-')
        assert client['reports'].keys() == ({'sync','async'} if lang == 'python' else {'async'})
        for mode, prior in client['reports'].items():
            controls += len(prior)
            active += 1
            initial, first, final = (data[phase][name]['reports'][mode] for phase in ('before','first','after'))
            assert all(data[k][name]['version'] == version for k in ('before','first','after'))
            assert initial.keys() == final.keys() - {'over_by_one','tail','special','nested'}
            assert first.keys() == final.keys() == success | failures
            for label, record in final.items():
                tested += 1
                accepted = (10000 if label == 'full' else 1) if label in success else 'rejected'
                reads = 0 if label in headers else (2 if label == 'split' else 1)
                assert record == dict(result=accepted, reads=reads, gets=1, closed=1)
                assert first[label] == (dict(record, reads=2) if lang=='python' and label=='too_large' else record)
            for label in ('range','media','duplicate','other','too_large'):
                assert initial[label]['result'] == 1
            assert initial['encoding']['result'] == (1 if lang=='node' else 'rejected')
            assert initial['full']['result'] == 10000
            assert all(s['gets']==s['closed']==1 for s in initial.values())
    assert (active, tested, controls) == (10, 160, 336)
    print('Files transport: 160 checks on 10 SDK interfaces, 336 recovery controls unchanged')


if __name__ == '__main__':
    verify()
