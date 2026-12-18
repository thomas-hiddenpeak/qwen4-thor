"""Verify the original native requests and all SDK decisions without replaying writes."""
import ast
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
root = here.parents[2]
previous = here.parent/'serve-audio-source-routing-20261218'
sys.path.insert(0, str(here))
from cases import fixtures, load


def identity():
    prior = json.loads((previous/'readback.json').read_bytes())
    meta = json.loads((here/'readback.json').read_bytes())
    assert prior['final_archive_sha256'] == meta['previous_archive_sha256'] != meta['final_archive_sha256']
    assert len(meta['files']) == 8 and meta['files'].keys() == prior['files'].keys()
    changed = {k for k, v in meta['files'].items() if v != prior['files'][k]}
    assert changed == set(meta['changed']) == {
        'tools/serve_responses/stream_client.py', 'tools/serve_responses/stream_client.mjs'}
    assert all(sha256((root/k).read_bytes()).hexdigest() == v for k, v in meta['files'].items())
    probe = json.loads((here/'probe.json').read_bytes())
    linked = json.loads((previous/'after-link.json').read_bytes())
    assert probe['libraries'] == linked['linked']
    assert probe['source'] == sha256((here/'probe.cpp').read_bytes()).hexdigest()
    manifest = gzip.decompress((previous/'sources.json.gz').read_bytes())
    assert probe['manifest'] == linked['manifest'] == sha256(manifest).hexdigest()
    sources = json.loads(manifest)
    for name in ('conversation_api', 'conversation_state', 'responses_state',
                 'responses_item_shape', 'tool_result_contracts'):
        path = 'src/server/'+name+'.cpp'
        assert sha256((root/path).read_bytes()).hexdigest() == sources[path]


def shape():
    defs = json.loads((root/'docs/serve-application-v1.schema.json').read_bytes())['$defs']

    def resolve(ref):
        return defs[ref['$ref'].split('/')[-1]]

    source = root/'tools/serve_responses'
    js = (source/'stream_client.mjs').read_text()
    py = (source/'stream_client.py').read_text()
    variants = resolve(defs['conversation_item']['allOf'][0])['anyOf']
    fields = {}
    for ref in variants:
        item = resolve(ref)
        fields[resolve(item['properties']['type'])['const']] = item
    for node_name, py_name, optional in (
        ('referenceFields', '_REFERENCE_FIELDS', False),
        ('writeToolOptional', '_WRITE_TOOL_OPTIONAL', True),
    ):
        rows = ast.literal_eval(js.split('const '+node_name+' = new Map(', 1)[1].split(');', 1)[0])
        table = ast.literal_eval(py.split(py_name+' = ', 1)[1].split('\n}', 1)[0]+'}')
        assert len(rows) == (6 if optional else 29)
        assert dict(rows) == {k:list(v) for k,v in table.items()}
        for key, names in rows:
            required = set(fields[key]['required'])
            target = set(fields[key]['properties'])-required if optional else required
            assert set(names) == target-{'id', 'type'}


def native():
    observations = load(here/'native.json.gz')
    records = {r['label']:r for r in observations}
    assert len(records) == len(observations) == 171
    assert Counter(r['status'] for r in observations) == {200:155,400:15,404:1}
    assert all(r['method'] == 'POST' for r in observations)
    foreign = records['paired-refs/foreign']
    assert foreign['status'] == 404 and foreign['code'] == 'object_not_found' and foreign['reply'] is None
    assert foreign['scope'] != records['paired-refs/replay']['scope']
    assert all(foreign[k] == records['paired-refs/replay'][k] for k in ('target','key','body'))
    errors = {r['label'].split('/')[0]:r['reply']['param'] for r in observations if r['status'] == 400}
    assert errors == {
        'wrong-name':'items[1].name', 'wrong-space':'items[1].namespace', 'wrong-owner':'items[1].caller',
        'wrong-kind':'items[1].call_id', 'wrong-custom':'items[1].call_id', 'ambiguous':'items[2].call_id',
        'double-result':'items[2].call_id', 'mcp-label':'items[0].id', 'mcp-bad-id':'items[0].request_id',
        'mcp-bad-approve':'items[0].approve', 'bad-caller':'items[0].caller.caller_id',
        'bad-flag':'items[0].async', 'wrong-payload':'items[0].arguments', 'name-null':'items[0].name',
        'bad-result-id':'items[0].call_id',
    }


def decisions():
    result = load(here/'results.json.gz')
    assert len(result['logs']) == len(result['commands']) == 3
    for path, count in [('serve_protocol/test_generation_schema',38), ('serve_responses/test_stream_client',231)]:
        log = result['logs']['tools/'+path+'.py']
        assert log.rstrip().endswith('OK') and f'Ran {count} tests' in log
    log = result['logs']['tools/serve_responses/test_stream_client.mjs']
    assert all('# '+line+'\n' in log for line in ('tests 219','pass 219','fail 0','skipped 0'))
    sdk = {'python-2.8.1','python-2.33.0','python-3.42.1','python-3.55.1','node-6.34.0','node-7.47.0'}
    assert result['before'].keys() == result['after'].keys() == sdk
    rows = fixtures()['rows']
    expected = {r['name']:r['expected'] for r in rows}
    assert len(expected) == 152 and sum(expected.values()) == 66
    already_rejected = {'invalid/field-1-output','invalid/field-2-status','invalid/field-2-created_by',
                        'invalid/field-3-status','invalid/field-3-output'}
    counts = Counter()
    for name in sdk:
        modes = ('sync','async') if name.startswith('python-') else ('async',)
        pending = {(mode,key) for mode in modes for key in expected}
        for old, new in zip(result['before'][name], result['after'][name], strict=True):
            assert old[:2] == new[:2] and old[3] == new[3] == 1
            mode, key = new[:2]
            pending.remove((mode,key))
            assert old[2] is (key not in already_rejected if key.startswith('invalid/') else expected[key])
            assert new[2] is expected[key]
            counts[(old[2],new[2])] += 1
        assert not pending
    assert counts == {(True,False):480,(True,True):660,(False,False):380}


if __name__ == '__main__':
    identity()
    shape()
    native()
    decisions()
    print('PASS 171 native observations, 1520 SDK pairs, 480 false accepts fixed, 488 targeted tests')
