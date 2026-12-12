"""Check the original project file against all three copies of the structured tool result."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / 'serve-audio-shell-release-20261212/issued.json'


def read(name):
    return json.loads((HERE / name).read_bytes())


def main():
    physical = json.loads(SOURCE.read_bytes())['publication']
    expected = dict(revision=physical['publication_revision'], primary_prefix=physical['primary'][:12])
    run = read('execution.json')
    assert run['status'] == 'PASSED' and run['starts'] == 1 and run['ports_free'] and run['exit_code'] == 0
    assert run['before'] == run['after'] and run['before']['desired'] == 'STOPPED'
    lease = read('lease.json')
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['nvml_session']['worker_reaped'] and lease['lease_inherited_by_child']
    source = read('source.json')
    assert source['engine_sha256'] == run['engine'] and source['protocol'] == run['protocol']
    assert source['native_inputs'] == run['protocol_sources'] == 1148
    window = source['lease_window']
    assert 0 < window['seconds'] < 480 and window['acquired'] < window['released']
    biz = run['business']
    assert biz['proof'] == expected and biz['source_sha256'] == hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    assert biz['generated_responses'] == 1
    recorded = json.loads(gzip.decompress((HERE / 'wire.json.gz').read_bytes()))
    request = read('request.json')
    assert str(expected['revision']) not in request['input'] and expected['primary_prefix'] not in json.dumps(request)
    assert request['text']['format']['strict'] and not request['text']['format']['schema']['additionalProperties']
    assert set(request['text']['format']['schema']['required']) == set(expected)
    assert [r['name'] for r in biz['requests']] == ['file', 'initial', 'stored', 'replay', 'foreign']
    for item in biz['requests']:
        assert (item['status'] == (404 if item['name'] == 'foreign' else 200) and
                hashlib.sha256(recorded[item['name']].encode()).hexdigest() == item['sha256'])
    assert request['tools'][1]['container']['file_ids'] == [json.loads(recorded['file'])['id']]
    def events_in(name):
        return [json.loads(line[6:]) for line in recorded[name].splitlines() if line.startswith('data: {')]
    events = events_in('initial')
    assert events == events_in('replay')
    assert [e['sequence_number'] for e in events] == list(range(biz['frames']))
    resource = json.loads(recorded['stored'])
    assert events[-1]['type'] == 'response.completed' and events[-1]['response'] == resource
    assert all(resource['text']['format'].get(k) == v for k, v in request['text']['format'].items())
    output = {v['type']: v for v in resource['output']}
    assert output['program']['call_id'] == output['program_output']['call_id'] == biz['parent']
    child = output['code_interpreter_call']
    assert child['id'] == biz['child'] and child['container_id'] == biz['container'] and child['status'] == 'completed'
    assert not {'call_id', 'caller'}.intersection(child)
    for value in (child['outputs'][0]['logs'], output['program_output']['result'], output['message']['content'][0]['text']):
        parsed = json.loads(value)
        assert parsed == expected and type(parsed['revision']) is int and type(parsed['primary_prefix']) is str
    print('Verified the real project release, strict final schema, one Python child and same-ID JSON/SSE.')


if __name__ == '__main__':
    main()
