"""Check the standalone package, raw metadata and recorded SDK replay decisions."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DISPATCH = HERE.parent / 'serve-structured-timeout-ops-20261216/http.json.gz'
sys.path[:0] = [str(HERE), str(ROOT)]
from scenarios import BASE, VALID, clients
from tools.serve_responses.stream_client import ResponseStreamProtocolError, response_client_calls


def result(name):
    return gzip.decompress((HERE / (name + '.gz')).read_bytes())


def verify():
    before = json.loads((BASE / 'readback.json').read_bytes())
    current = json.loads((HERE / 'readback.json').read_bytes())
    assert current['previous_archive_sha256'] == before['final_archive_sha256'] != current['final_archive_sha256']
    assert current['model_starts'] == 0 and current['sdk_transport'] == 'in-process recorded responses'
    assert current['dispatch_sha256'] == before['dispatch_sha256'] == sha256(DISPATCH.read_bytes()).hexdigest()
    assert len(current['files']) == 8 and current['files'].keys() == before['files'].keys()
    readers = {'tools/serve_responses/stream_client.' + ext for ext in ('py', 'mjs')}
    for name, digest in current['files'].items():
        assert sha256((ROOT / name).read_bytes()).hexdigest() == digest
        assert (name in readers) == (digest != before['files'][name])
    assert b'FAILED (failures=3)' in result('before-py.log') and b'fail 3' in result('before-js.log')
    assert b'Ran 127 tests' in result('after-py.log') and result('after-py.log').strip().endswith(b'OK')
    assert all(label in result('after-js.log') for label in (b'pass 120', b'fail 0', b'skipped 0'))
    old, new = [json.loads(result(name + '.json')) for name in ('old', 'archive')]
    assert old.keys() == new.keys() == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                                       'node-6.34.0', 'node-7.47.0'}
    cases = clients(DISPATCH)
    assert len(cases) == 32
    totals = Counter()
    for name, row in cases.items():
        _, label, route = name.split('/')
        allowed = label in VALID
        value = json.loads(row['saved'])
        try:
            selected = response_client_calls(value, request=row['request'])
        except ResponseStreamProtocolError as exc:
            assert not allowed and exc.response_id == row['id']
        else:
            assert allowed and selected == [value['output'][-1]]
        lookup = route == 'recover'
        methods = ['POST', 'GET'] if lookup else ['POST']
        accepted = ['completed', row['id'], methods, 0 if lookup else 5, [value['output'][-1]['call_id']]]
        rejected = ['rejected', row['id'], methods, 0]
        for sdk in old:
            modes = {'node'} if sdk.startswith('node-') else {'sync', 'asynchronous'}
            assert old[sdk].keys() == new[sdk].keys() == cases.keys()
            assert old[sdk][name].keys() == new[sdk][name].keys() == modes
            for mode in modes:
                assert old[sdk][name][mode] == accepted
                assert new[sdk][name][mode] == (accepted if allowed else rejected)
                totals['accepted' if allowed else 'rejected'] += 1
                totals['invalid_before_lookup'] += int(not allowed and not lookup)
    assert totals == dict(accepted=130, rejected=190, invalid_before_lookup=80)
    print(dict(totals))


if __name__ == '__main__':
    verify()
