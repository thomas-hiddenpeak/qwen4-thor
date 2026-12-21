"""Check selected compact observations offline. Does not launch or contact a service."""
import gzip
import hashlib
import json
from pathlib import Path
import runpy


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(path):
    return json.loads(path.read_bytes())


def verify():
    replay = runpy.run_path(str(HERE/'replay.py'))
    prior = HERE.parent / replay['BASE']
    tags = runpy.run_path(str(prior/'replay.py'))['TAGS']
    for before, name, total in [(True, 'before-both', 36), (False, 'observed', 864)]:
        rows = replay['inputs'](ROOT, before)
        data = json.loads(gzip.decompress((HERE/(name+'.json.gz')).read_bytes()))
        assert set(data) == set(tags)
        assert replay['check'](rows, data, before) == total
        for tag, record in data.items():
            modes = {'node'} if tag.startswith('node-') else {'sync','async_'}
            assert set(record) == {'version', *modes}
        if before:
            assert [v['name'] for v in rows] == ['native', 'wait']
        else:
            assert {'agent-pending', 'mismatch', 'standard', 'wait-ordinary', 'bad-ref',
                    'duplicate-args', 'parallel', 'duplicate-wire'} <= {r['name'] for r in rows}
    both = read(HERE/'standalone.json')
    assert set(both) == {tag for tag in tags if tag.startswith('node-')}
    for tag, records in both.items():
        assert set(records) == {'old','new'}
        for label, out in records.items():
            checks = {f'{row}/{selected}/{mode}': label == 'new' and selected == 'true'
                      for row in ('native','wait') for selected in ('true','false')
                      for mode in ('archive','read')}
            assert out == dict(version=tag.split('-')[1], count=4, values=checks)
    old = read(HERE.parent/'serve-history-structured-20261221/readback.json')
    proof = read(HERE/'readback.json')
    manifest = read(HERE/'change-validation.json')
    assert old['final_archive_sha256'] == proof['previous_archive_sha256']
    assert old['files'].keys() == proof['files'].keys() and len(proof['files']) == 8
    assert {p for p,h in proof['files'].items() if old['files'][p] != h} == {
        'tools/serve_responses/stream_client.'+ext for ext in ('d.mts','mjs','py')}
    for path, digest in proof['files'].items():
        assert digest == manifest['inputs'][path] == hashlib.sha256((ROOT/path).read_bytes()).hexdigest()
    cases = read(HERE.parent/replay['NATIVE']/'change-validation.json')['artifacts']
    for name in ('retained.json','wait.json'):
        p = 'docs/evidence/'+replay['NATIVE']+'/'+name
        assert hashlib.sha256((ROOT/p).read_bytes()).hexdigest() == cases[p] == manifest['inputs'][p]
    for name in ('serve-openapi-v1.json','serve-openapi-bundle-v1.json'):
        api = read(ROOT/'docs'/name)['paths']['/v1/responses/compact']['post']
        output = api['responses']['200']['content']['application/json']
        refs = output['x-q4t-selector-schemas']
        assert output['schema'] == refs['responses_multi_agent=v1']
        assert output['schema']['$ref'].endswith('/agent_compacted_response')
        assert refs['default']['$ref'].endswith('/compacted_response')
    print('Verified 36 prior refusals, 864 source observations and 32 standalone checks')


if __name__ == '__main__':
    verify()
