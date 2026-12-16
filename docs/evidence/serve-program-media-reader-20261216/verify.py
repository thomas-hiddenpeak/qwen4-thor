"""Verify real Responses result projections and the independently installable client."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from cases_media import cases, SOURCE
import replay


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


if __name__ == '__main__':
    package = read(HERE/'readback.json')
    previous = read(HERE.parent/'serve-response-format-identity-20261216/readback.json')
    assert package['previous_archive_sha256'] == previous['final_archive_sha256']
    assert len(package['files']) == 8 and set(package['files']) == set(previous['files'])
    assert set(package['changed']) == {'tools/serve_responses/stream_client.' + ext for ext in ('py','mjs')}
    for name, value in package['files'].items():
        assert value == sha256((ROOT/name).read_bytes()).hexdigest()
        assert (value != previous['files'][name]) == (name in package['changed'])
    data = read(HERE/'observations.json.gz')
    logs = data['tests']
    assert logs['py'].count(' ... ok\n') == 158 and logs['py'].rstrip().endswith('OK')
    for row in ('# pass 149', '# fail 0', '# skipped 0', '# cancelled 0'):
        assert row in logs['mjs'].splitlines()
    expected = {k:row['valid'] for k,row in cases().items()}
    original = {k:row['valid'] for k,row in replay.cases(read(SOURCE/'http.json.gz')).items()}
    assert len(original) == 26 and sum(original.values()) == 22
    assert len(expected) == 104 and sum(expected.values()) == 20
    assert data['original'] == read(SOURCE/'sdk.json')
    sdks = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    assert all(set(data[name]) == sdks for name in ('before','current','original'))
    for sdk in sdks:
        assert data['before'][sdk] == dict.fromkeys(expected, True)
        assert data['current'][sdk] == expected
        assert data['original'][sdk] == original
    print('PASS: 307 reader tests, 120 media controls, 504 rejections and 156 original SDK decisions.')
