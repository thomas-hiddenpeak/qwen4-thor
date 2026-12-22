"""Verify the recorded CPU package and SDK runs without contacting any endpoint."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = 'e2e9f8a754fc9fe74aec522243d2b805fa4d70c2c5cf39c75f244e0f62f99278'
VERSIONS = ('node-6.34.0', 'node-7.47.0', 'python-2.8.1', 'python-2.33.0',
            'python-3.42.1', 'python-3.55.1')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check_requests(rows, original):
    assert [row[0] for row in rows] == [name + suffix for name in ('recover', 'stream')
                                      for suffix in ('-regular', '-beta')]
    for key, rid, requests in rows:
        mode, selector = key.split('-')
        case = original[mode]
        assert rid == case['response_id']
        path = '/v1/responses' + ('?beta=true' if selector == 'beta' else '')
        body = case['body']
        assert body['stream'] is (mode == 'stream') and 'q4t_replay_only' not in body
        expected = [['POST', path, key, '0', payload]
                    for payload in (body, dict(body, q4t_replay_only=True))]
        # JSON distinguishes booleans from integers even where Python does not.
        assert json.dumps(requests, sort_keys=True) == json.dumps(expected, sort_keys=True)


def verify():
    fixture = runpy.run_path(str(HERE.parent/'serve-response-control-targets-20261218/cases.py'))
    original = {r['name']: r for r in fixture['fixtures']()['rows']}
    host = json.loads((HERE/'device.json').read_bytes())
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    assert host['packager'] == digest(ROOT/'tools/serve_service/package.py') != BASE
    lease = host['lease']
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and re.fullmatch('[a-f0-9]{64}', lease['exit_sha256'])
    for name in ('old', 'new'):
        data = json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))
        assert all(data[k] == host[k] for k in ('arch', 'model', 'node'))
        new = name == 'new'
        assert data['packager'] == (host['packager'] if new else BASE)
        stems = ['stream_client', 'write_client'] if new else ['stream_client']
        files = {'tools/serve_responses/'+stem+suffix: digest(ROOT/'tools/serve_responses'/(stem+suffix))
                 for stem in stems for suffix in ('.py', '.mjs', '.d.mts')}
        assert data['first'] == data['repack']
        for step in ('first', 'repack'):
            row = data[step]
            assert row['layout'] == dict(files=files, terminal=2 if new else None, compute=None)
            assert set(row['results']) == set(VERSIONS)
            for tag, sdk in row['results'].items():
                if not new:
                    assert sdk == 'missing write_client'
                    continue
                kind, version = tag.split('-')
                assert sdk['version'] == version
                keys = {'sync', 'async_'} if kind == 'python' else {'async_'}
                assert set(sdk) == keys | {'version'}
                for key in keys:
                    check_requests(sdk[key], original)
    tests = (HERE/'units.txt').read_text()
    assert tests.count(' ... ok') == 25 and tests.endswith('\nOK\n')
    initial = json.loads((HERE/'inventory-first.txt').read_bytes())
    assert initial['errors'] == ["sources_sha256 requires renewed review: ['tools/serve_service/package.py']"]
    current = json.loads((HERE/'inventory.json').read_bytes())
    assert current['inventory_current'] is True and current['errors'] == []
    assert current['mutation_checks'] == 41
    print('12 missing imports, 80 successful recoveries with one write and one lookup each')


if __name__ == '__main__':
    verify()
