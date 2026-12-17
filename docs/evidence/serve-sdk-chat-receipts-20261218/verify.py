"""Check the extracted client delivery against the paired, network-free observations."""
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path

here = Path(__file__).resolve().parent
METADATA = "serve-sdk-reference-receipts-20261218"

root = here.parents[2]


def identity():
    current = json.loads((here/'readback.json').read_bytes())
    previous = json.loads((here.parent/METADATA/'readback.json').read_bytes())
    assert previous['final_archive_sha256'] == current['previous_archive_sha256'] != current['final_archive_sha256']
    assert current['files'].keys() == previous['files'].keys() and len(current['files']) == 8
    changed = {p for p, sha in current['files'].items() if sha != previous['files'][p]}
    assert changed == set(current['changed']) == {
        'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs',
        'tools/serve_responses/stream_client.py',
        'tools/serve_responses/stream_client.mjs'}
    assert all(hashlib.sha256((root/p).read_bytes()).hexdigest()==v for p,v in current['files'].items())


def check():
    identity()
    result = json.loads(gzip.decompress((here/'results.json.gz').read_bytes()))
    logs = result['logs']
    assert len(logs) == len(result['commands']) == 11
    assert logs['--check-semantics'] == ''
    suites = {'examples/test_chat_client': 134, 'serve_responses/test_stream_client': 225,
              'serve_protocol/test_bridge': 16, 'serve_protocol/test_client_receipts': 23,
              'serve_protocol/test_file_inputs': 4, 'serve_protocol/test_chat_audio': 9,
              'serve_protocol/test_stored_history': 24, 'serve_protocol/test_generation_schema': 38}
    for key, n in suites.items():
        text = logs['tools/'+key+'.py']
        assert text.rstrip().endswith('OK') and f'Ran {n} tests' in text
    for key, n in [('examples/js/test_chat_client', 137), ('serve_responses/test_stream_client', 213)]:
        js = logs['tools/'+key+'.mjs']
        assert all('# '+line+'\n' in js for line in (f'tests {n}', f'pass {n}', 'fail 0', 'skipped 0'))
    assert sum(suites.values())+137+213 == 823
    sdk = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    assert result['before'].keys() == result['after'].keys() == sdk
    rows = result['fixtures']['rows']
    cases = {row['name']: row for row in rows}
    assert len(cases) == len(rows) == 57 and sum(row['expected'] for row in rows) == 14
    capture = here.parent/'serve-chat-history-guard-20261217'
    wire = json.loads(gzip.decompress((capture/'wire.json.gz').read_bytes()))
    req = json.loads(gzip.decompress((capture/'requests.json.gz').read_bytes()))
    assert cases['thor']['target'] == next(r['path'] for r in req if r['name']=='lookup-a')
    assert cases['thor']['reply'] == json.loads(wire['lookup-a.wire'])
    assert dict(cases['thor']['body'], q4t_replay_only=True) == json.loads(wire['lookup-a.request'])
    assert cases['empty-choice']['reply']['choices'] == [{}]
    assert [v['index'] for v in cases['unordered']['reply']['choices']] == [1,0]
    counts = Counter()
    for name in sdk:
        modes = ('sync','async') if name.startswith('python-') else ('async',)
        pending = {(mode,key) for mode in modes for key in cases}
        for old,new in zip(result['before'][name],result['after'][name],strict=True):
            assert old[:2]==new[:2] and old[3]==new[3]==1
            mode,key = new[:2]
            pending.remove((mode,key))
            assert old[2] is (key not in ('wrong-id','bad-metadata','no-choices','wrong-object','bool-time'))
            assert new[2] is cases[key]['expected']
            counts[old[2],new[2]] += 1
        assert not pending
    assert counts=={(True,False):380,(False,False):50,(True,True):140}
    print('Verified both archive identities, 570 SDK pairs, 823 client and contract tests')


if __name__ == '__main__':
    check()
