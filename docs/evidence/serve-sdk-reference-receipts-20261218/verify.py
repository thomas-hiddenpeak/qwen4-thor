"""Check the extracted client delivery against the paired, network-free observations."""
import ast
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path

here = Path(__file__).resolve().parent
METADATA = "serve-sdk-replay-redirects-20261218"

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
    assert all(hashlib.sha256((root/p).read_bytes()).hexdigest()==v for p,v in current['files'].items())


def required_fields():
    defs = json.loads((root/'docs/serve-application-v1.schema.json').read_bytes())['$defs']
    def resolve(ref):
        return defs[ref['$ref'].split('/')[-1]]
    required = {}
    for item in resolve(defs['conversation_item']['allOf'][0])['anyOf']:
        shape = resolve(item)
        kind = resolve(shape['properties']['type'])['const']
        required[kind] = [k for k in shape['required'] if k not in ('id','type')]
    source = root/'tools/serve_responses'
    py = (source/'stream_client.py').read_text()
    node = (source/'stream_client.mjs').read_text()
    table = ast.literal_eval(py.split('_REFERENCE_FIELDS = ',1)[1].split('_REFERENCE_BASE64 =',1)[0].strip())
    rows = ast.literal_eval(node.split('const referenceFields = new Map(',1)[1].split(');',1)[0])
    assert len(required)==len(rows)==29
    assert {k:list(v) for k,v in table.items()}==required==dict(rows)


def check():
    identity()
    required_fields()
    result = json.loads(gzip.decompress((here/'results.json.gz').read_bytes()))
    logs = result['logs']
    assert len(logs)==len(result['commands'])==3
    for key,n in [('serve_protocol/test_generation_schema',38),('serve_responses/test_stream_client',224)]:
        text = logs['tools/'+key+'.py']
        assert text.rstrip().endswith('OK') and f'Ran {n} tests' in text
    js = logs['tools/serve_responses/test_stream_client.mjs']
    assert all('# '+line+'\n' in js for line in ('tests 212','pass 212','fail 0','skipped 0'))
    sdk = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    assert result['before'].keys()==result['after'].keys()==sdk
    rows = result['fixtures']['rows']
    cases = {row['name']:row for row in rows}
    assert len(cases)==len(rows)==53 and sum(row['expected'] for row in rows)==20
    capture = here.parent/'serve-response-media-sources-20261218/wire.json.gz'
    wire = json.loads(gzip.decompress(capture.read_bytes()))
    for key,record in [('original-hidden','masked'),('original-included','include')]:
        assert cases[key]['reply']['data']==[json.loads(wire[record+'.wire'])]
    assert cases['original-file']['reply']==json.loads(wire['append-file.wire'])
    assert cases['old-truncated-message']['reply']['data'][0].keys()=={'id','type'}
    counts = Counter()
    for name in sdk:
        modes = ('sync','async') if name.startswith('python-') else ('async',)
        pending = {(mode,key) for mode in modes for key in cases}
        for old,new in zip(result['before'][name],result['after'][name],strict=True):
            assert old[:2]==new[:2] and old[3]==new[3]==1
            mode,key = new[:2]
            pending.remove((mode,key))
            assert old[2] is (key not in ('false-key','unrequested-url'))
            assert new[2] is cases[key]['expected']
            counts[(old[2],new[2])]+=1
        assert not pending
    assert counts=={(True,False):310,(False,False):20,(True,True):200}
    print('PASS 29 shapes, 530 SDK pairs, 310 false accepts fixed, 474 targeted contracts')


if __name__=='__main__':
    check()
