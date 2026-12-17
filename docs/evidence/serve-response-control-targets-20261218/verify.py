"""Check the extracted client delivery against the paired, network-free observations."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here))
from cases import fixtures
METADATA = "serve-client-control-receipts-20261218"

root = here.parents[2]


def identity():
    current = json.loads((here/'readback.json').read_bytes())
    previous = json.loads((here.parent/METADATA/'readback.json').read_bytes())
    assert previous['final_archive_sha256'] == current['previous_archive_sha256'] != current['final_archive_sha256']
    assert current['files'].keys() == previous['files'].keys() and len(current['files']) == 8
    changed = {p for p, sha in current['files'].items() if sha != previous['files'][p]}
    assert changed == set(current['changed']) == {
        'tools/serve_responses/stream_client.py',
        'tools/serve_responses/stream_client.mjs'}
    assert all(hashlib.sha256((root/p).read_bytes()).hexdigest() == sha for p, sha in current['files'].items())


def tests(data):
    assert len(data['commands']) == len(data['logs']) == 3
    total = 0
    for command in data['commands']:
        test = Path(command[-1])
        log = data['logs'][f'check-{test.parent.name}-{test.name}.log']
        if test.suffix == '.py':
            assert log.rstrip().endswith('OK')
            total += int(re.search(r'^Ran (\d+) tests ', log, re.M)[1])
        elif test.suffix == '.mjs':
            assert all('# '+k+' 0' in log for k in ('fail', 'cancelled', 'skipped', 'todo'))
            total += int(re.search(r'^# pass (\d+)', log, re.M)[1])
        else:
            assert test.name == '--check-semantics' and not log
    assert total == 464


def target_checks(data):
    sdk_versions = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                    'node-6.34.0', 'node-7.47.0'}
    assert data['before'].keys() == data['after'].keys() == sdk_versions
    rows = fixtures()['rows']
    names = [row['name'] for row in rows]
    assert names == ['recover', 'stream', 'retrieve', 'project', 'cancel']
    rid = rows[0]['response_id']
    path = '/gateway/v1/responses'
    detail = path+'/'+rid
    fields = '?include%5B%5D=file_search_call.results&include%5B%5D=web_search_call.results'
    calls = dict(recover=['POST', path, ''], stream=['POST', path, ''],
                 retrieve=['GET', detail, ''], project=['GET', detail+fields, ''],
                 cancel=['POST', detail+'/cancel', ''])
    counts = Counter()
    for sdk in sdk_versions:
        modes = ['sync', 'async'] if sdk.startswith('python-') else ['async']
        configurations = ['clean', 'defaults', 'base_query', 'fragment']
        if sdk.startswith('python-'):
            configurations.append('transport')
        expected = [[m, cfg, name] for cfg in configurations for m in modes for name in names]
        for key, before, after in zip(expected, data['before'][sdk], data['after'][sdk], strict=True):
            assert before[:3] == key == after[:3]
            _, cfg, name = key
            assert before[3] == 'completed'
            original, = before[4]
            assert original[0] == calls[name][0]
            counts[cfg] += 1
            if cfg == 'clean':
                assert before == after and original == calls[name]
                continue
            assert original != calls[name] and after[3:] == ['rejected', []]
            if cfg == 'fragment':
                assert original[2]
            elif cfg == 'defaults':
                assert 'reasoning.encrypted_content' in original[1]
            elif (sdk, cfg, name) == ('python-2.8.1', 'base_query', 'project'):
                # In this version the explicit selectors replace the base
                # query after it has already swallowed the resource path.
                assert original == ['GET', '/gateway/v1'+fields, '']
            else:
                assert 'extra=1' in original[1]
    assert counts == dict(clean=50, defaults=50, base_query=50, fragment=50, transport=40)


def transport_checks(data):
    previous = json.loads(gzip.decompress((here.parent/METADATA/'results.json.gz').read_bytes()))
    sdk_versions = {k for k in data['before'] if k.startswith('python-')}
    assert data['old-writes'].keys()==data['new-writes'].keys()==data['clean-writes'].keys()==sdk_versions
    for sdk in sdk_versions:
        plain = [r for r in previous['after'][sdk] if r[1]=='plain']
        assert len(plain)==8 and plain==data['clean-writes'][sdk]
        for good, old, new in zip(plain, data['old-writes'][sdk], data['new-writes'][sdk], strict=True):
            mode, _, operation, status, paths = good
            path, = paths
            assert status=='accepted' and '?' not in path
            key = [mode, 'transport', operation]
            assert old == key+['accepted', [path+'?extra=1']]
            assert new == key+['rejected', []]


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Verification requires the normal Python interpreter')
    identity()
    data = json.loads(gzip.decompress((here/'results.json.gz').read_bytes()))
    tests(data)
    target_checks(data)
    transport_checks(data)
    print('464 tests and 304 SDK comparisons verified. 82 intended targets retained, 222 blocked before transport.')
