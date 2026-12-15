"""Check client identities, exact SDK call selection and no recovery after a bad prefix."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SIGNED = HERE.parent / 'serve-responses-group-20261215'
DISPATCH = HERE.parent / 'serve-structured-timeout-ops-20261216/http.json.gz'
sys.path[:0] = [str(HERE), str(ROOT)]
from scenarios import clients
from tools.serve_responses.stream_client import ResponseStreamProtocolError, response_client_calls


def read(p):
    return json.loads(p.read_bytes())


def decompress(name):
    return gzip.decompress((HERE / name).read_bytes())


def sha(p):
    return sha256(p.read_bytes()).hexdigest()


def inputs():
    receipt = read(HERE / 'readback.json')
    assert sha(DISPATCH) == receipt['dispatch_sha256'] and receipt['model_starts'] == 0
    for key, digest in receipt['files'].items():
        assert sha(ROOT / key) == digest, key
    assert len(receipt['files']) == 8 and len(receipt['old']) == 2
    assert receipt['final_archive_sha256'] != receipt['first_archive_sha256']
    for role, row in read(SIGNED / 'registration/packages.json').items():
        observation = receipt['packages'][role]
        assert observation['manifest_sha256'] == row['manifest_sha256']
        assert observation['client_files'] == receipt['old']
        for name, old in receipt['old'].items():
            assert row['client_files'][name] == old != receipt['files'][name]
    assert receipt['first_changed'] == 'tools/serve_responses/stream_client.py'
    assert receipt['first_python_sha256'] != receipt['files'][receipt['first_changed']]
    assert b'FAILED (failures=23)' in decompress('before-py.log.gz')
    assert b'fail 2' in decompress('before-js.log.gz')
    assert b'Ran 124 tests' in decompress('after-py.log.gz')
    assert b'pass 117' in decompress('after-js.log.gz')
    assert b'Ran 19 tests' in decompress('alias-py.log.gz')
    assert all(decompress(n + '.log.gz').strip().endswith(b'OK') for n in ('after-py', 'alias-py'))


def verify():
    inputs()
    scenarios = clients(DISPATCH)
    versions = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                'node-6.34.0', 'node-7.47.0'}
    baseline, first, second = [json.loads(decompress(name + '.json.gz'))
                               for name in ('old', 'first-archive', 'archive-python')]
    assert first.keys() == baseline.keys() == versions and len(scenarios) == 42
    assert second.keys() == {v for v in versions if v.startswith('python-')}
    totals = Counter()
    for variant, case in scenarios.items():
        family, kind, route = variant.split('/')
        value = json.loads(case['saved'])
        expected = kind in ('ok', 'async', 'boundary')
        try:
            selected = response_client_calls(value, request=case['request'])
        except ResponseStreamProtocolError:
            assert not expected
        else:
            assert expected and selected == [value['output'][-1]]
        methods = ['POST', 'GET'] if route == 'recover' else ['POST']
        success = ['completed', case['id'], methods, 0 if route == 'recover' else 5,
                   [value['output'][-1]['call_id']]]
        rejected = ['rejected', case['id'], methods, 0]
        for version in versions:
            modes = {'node'} if version.startswith('node-') else {'sync', 'asynchronous'}
            fixed = second.get(version, first[version])
            for report in (baseline[version], first[version], fixed):
                assert report.keys() == scenarios.keys() and report[variant].keys() == modes
            leaked = kind == 'alias-conflict' and version.startswith('python-3.')
            for mode in modes:
                assert baseline[version][variant][mode] == success
                assert first[version][variant][mode] == (success if expected or leaked else rejected)
                assert fixed[variant][mode] == (success if expected else rejected)
                totals['accepted' if expected else 'rejected'] += 1
                totals['first_alias_leaks'] += int(leaked)
                totals['bad_prefix_no_lookup'] += int(not expected and route == 'stream')
    assert totals == dict(accepted=130, rejected=290, first_alias_leaks=16, bad_prefix_no_lookup=140)
    print(dict(totals))


if __name__ == '__main__':
    verify()
