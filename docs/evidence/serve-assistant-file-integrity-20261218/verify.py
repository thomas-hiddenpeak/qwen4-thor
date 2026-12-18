"""Verify paired Assistants SDK observations, old stream decisions and package inputs."""
from pathlib import Path
import gzip
import hashlib
import json
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from citation_cases import cases, VALID, GUARDS


def read(name):
    raw = (HERE / name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def verify():
    prior = read('../serve-file-search-identity-20261218/readback.json')
    client = read('readback.json')
    assert client['previous_archive_sha256'] == prior['final_archive_sha256']
    assert client['final_archive_sha256'] == 'c27d2eaf93edba644ba60458fe2c2fd072e9aa4493dc6ca39077ae0ebcb3aed0'
    assert len(client['files']) == 8 and client['files'].keys() == prior['files'].keys()
    changed = {name for name, h in client['files'].items() if prior['files'][name] != h}
    assert changed == set(client['changed']) == {
        'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs'}
    for path, digest in client['files'].items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest

    rows = cases()
    observed = read('observations.json.gz')
    assert hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest() == observed['inputs']
    assert len(rows) == 21 and len(VALID) == 6 and len(GUARDS) == 2 and VALID.isdisjoint(GUARDS)
    assert (VALID | GUARDS) <= rows.keys()
    assert set(observed['sdks']) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                                    'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    total = fixed = 0
    for name, record in observed['sdks'].items():
        language, version = name.split('-')
        count = 2 if language == 'python' else 1
        for leg in ('before', 'after'):
            assert record[leg]['version'] == version
            assert record[leg]['cases'].keys() == rows.keys()
            for key, result in record[leg]['cases'].items():
                reject = key in GUARDS if leg == 'before' else key not in VALID
                assert result == dict(requests=count, messages='rejected' if reject else 1,
                                      status=rows[key]['run']['status'])
        total += count * len(rows)
        fixed += count * sum(record['before']['cases'][k] != record['after']['cases'][k] for k in rows)
    assert (total, fixed) == (210, 130)
    assert observed['independent_status'] == {'unit': 0, 'history': 0}
    history = observed['previous_cases']
    previous = read('../serve-assistant-content-20261215/after.json')
    assert history['sdks'] == previous['sdks'] and history['sdks'].keys() == observed['sdks'].keys()
    for key in ('python', 'node'):
        assert history['source'][key] == previous['source'][key]
    for name in changed:
        assert history['source']['readers'][Path(name).name] == client['files'][name]
    assert sum((len(v['result']['cases']) + len(v['sdk_errors'])) * (2 if k.startswith('python') else 1)
               for k, v in history['sdks'].items()) == 590
    logs = read('reports.json.gz')
    js = logs.pop('tools/serve_responses/test_stream_client.mjs')
    assert '# pass 217\n# fail 0\n# cancelled 0\n# skipped 0' in js
    assert 'Assistant citations bind matching deltas' in js
    assert 'test_native_citations_bind_matching_deltas' in logs['tools/serve_responses/test_stream_client.py']
    assert len(logs) == 2 and all(v.endswith('\nOK\n') for v in logs.values())
    assert 217 + sum(int(re.search(r'Ran (\d+) tests', v)[1]) for v in logs.values()) == 484


if __name__ == '__main__':
    verify()
    print('PASS 210 paired native Assistants SDK replays, 130 corrected, 590 historical, 484 targeted tests')
