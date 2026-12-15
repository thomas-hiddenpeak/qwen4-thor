"""Reconstruct both sets of SDK inputs and validate every recorded read."""
from hashlib import sha256
import json
import gzip
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from sdk_matrix import cases, speakers


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def verify():
    previous = json.loads((HERE.parent/'serve-managed-stream-pairs-20261215/manifest.json').read_bytes())
    meta = json.loads((HERE/'manifest.json').read_bytes())
    assert meta['mock_transport'] and not any(meta[k] for k in ('models_started','external_requests','device_changes'))
    assert meta['standalone'].keys() == previous['standalone'].keys()
    assert all(sha(ROOT/k) == v for k,v in meta['standalone'].items())
    assert set(meta['changed']) == {k for k,v in previous['standalone'].items() if sha(ROOT/k) != v}
    assert set(meta['changed']) == {'tools/serve_responses/stream_client.'+ext for ext in ('py','mjs')}
    assert meta['archive_sha256'] == 'b7c319e923101fb3c4a3713fe7acf8e70d5626d41e110192a70518c9c6ba0eb6'
    assert meta['unit_python'][-1] == 'OK' and meta['unit_python'][-3].startswith('Ran 113 tests')
    assert {'ℹ tests 108', 'ℹ pass 108', 'ℹ fail 0', 'ℹ skipped 0'} <= set(meta['unit_node'])
    for k in ('libraries','compiler','inputs','changed','sources','protocol','production'):
        assert meta['writer'][k] == previous['writer'][k]
    assert meta['writer']['tests'] == {'writer.cpp': sha(HERE/'writer.cpp')}
    corpus, agents = cases(), speakers()
    assert len(corpus) == 16 and len(agents) == 11
    results = json.loads(gzip.decompress((HERE/'outcomes.json.gz').read_bytes()))
    sdks = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
            'node-6.34.0', 'node-7.47.0'}
    allowed = {'original', 'visible', 'visible-lookup', 'visible-annotation', 'visible-tail',
               'text-prefix', 'after-text', 'tail-lookup', 'agents', 'agents-tail',
               'agents-span', 'agents-lookup'}
    lookups = {'visible-lookup','text-prefix','tail-lookup','skipped','early-lookup',
               'agents-span','agents-lookup','agent-stored'}
    totals = {}
    for variant, group in [('old',corpus), ('old-agent',agents), ('archive',corpus|agents)]:
        data = results[variant]
        assert set(data) == sdks
        passed = failed = 0
        for sdk, runs in data.items():
            assert set(runs) == set(group)
            for name, row in group.items():
                assert set(runs[name]) == ({'node'} if sdk.startswith('node-') else {'sync','asynchronous'})
                want = name in allowed
                if variant == 'old':
                    want = name in ('original','text-prefix','tail-lookup')
                if variant == 'old-agent':
                    want = True
                lookup = name in lookups
                sequence = row['after'] if row['after'] >= 0 else 1
                if want and not lookup:
                    sequence = 20 if name in agents else 80
                for outcome in runs[name].values():
                    expected = ['completed' if want else 'rejected', row['id'],
                                ['POST', 'GET'] if lookup else ['POST'], sequence]
                    if want:
                        expected.append([])
                    assert expected == outcome, (variant, sdk, name, outcome)
                    passed += want
                    failed += not want
        totals[variant] = (passed, failed)
    assert totals == {'old':(30,130), 'old-agent':(110,0), 'archive':(120,150)}
    print('221 unit tests, 6 SDKs with 10 entry points, 120 valid reads and 150 rejected conflicts')


if __name__ == '__main__':
    verify()
