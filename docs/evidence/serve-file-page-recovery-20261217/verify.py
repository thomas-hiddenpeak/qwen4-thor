"""Verify offline file pagination against the preserved server records."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from cases import cases


def verify():
    assert (HERE/'base.txt').read_text().strip() == '24d853264a48b1f7a66fd10904920da8b2c30f98'
    receipt = json.loads((HERE/'change-validation.json').read_bytes())
    for name, digest in receipt['inputs'].items():
        assert sha256((ROOT/name).read_bytes()).hexdigest() == digest
    clients = json.loads(gzip.decompress((HERE/'clients.json.gz').read_bytes()))
    assert clients.keys() == {
        'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
        'node-6.34.0', 'node-7.47.0'}
    tests = cases(HERE.parent/'serve-file-list-memory-20261217/wire.json.gz')
    assert len(tests) == 34
    paths = scenarios = gets = interrupted = 0
    for sdk, data in clients.items():
        lang, version = sdk.split('-')
        assert version == data['version']
        assert data['reports'].keys() == ({'sync','async'} if lang == 'python' else {'async'})
        for mode, report in data['reports'].items():
            paths += 1
            assert report.keys() == tests.keys() - ({'inflight'} if mode == 'sync' else set())
            for name, result in report.items():
                spec = tests[name]
                scenarios += 1
                assert result['result'] == spec['result']
                assert result['trace'] == [[s['status'],s['query']] for s in spec['calls']]
                assert result['pages'] == [[r['id'] for r in p['data']] for p in spec['expected']]
                gets += len(result['trace'])
                if name == 'inflight':
                    assert result['result'] == 'interrupted' and result['trace'][-1][0] is None
                    interrupted += 1
            for name, limits in [('raw_sdk', [4,4,4]), ('no_more_room', [10000,16,8,4,2,1]),
                                 ('resume', [4,2]), ('middle', [5,5,2,2])]:
                assert [int(s[1]['limit']) for s in report[name]['trace']] == limits
            for name in ('resume', 'middle'):
                steps = report[name]['trace']
                i = next(i for i, (status, _) in enumerate(steps) if status == 503)
                before, after = steps[i][1], steps[i+1][1]
                assert before['after'] and before | {'limit': after['limit']} == after
            for name in ['foreign', 'body_capacity_exhausted', 'object_reply_memory_exhausted',
                         'explicit_stop', 'wrong_status']:
                assert len(report[name]['trace']) == 1 and not report[name]['pages']
    assert (paths, scenarios, gets, interrupted) == (10, 336, 432, 6)
    print('Files SDKs: 10 interfaces, 336 offline cases, 432 GET attempts including six in-flight cancellations')


if __name__ == '__main__':
    verify()
