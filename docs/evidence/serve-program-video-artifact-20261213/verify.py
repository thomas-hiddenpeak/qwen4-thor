"""Verify a returned MP4, its tool citation, both downloads and the isolated GPU lease."""
import base64
import gzip
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples


def check_first_attempt():
    with tarfile.open(HERE/'first-attempt.tar.gz', 'r:gz') as archive:
        def raw(name):
            return archive.extractfile(name).read()

        receipt = json.loads(raw('lease.json'))
        result = json.loads(raw('result.json'))
        record = json.loads(raw('response-record.json'))['record']['data']
        original = raw('client.py')
        assert original.count(b'context=context,timeout=120') == 1
        adjusted = original.replace(b'context=context,timeout=120',
                                    b"context=context,timeout=(360 if name == 'live' else 120)")
        assert adjusted == (HERE/'business.py').read_bytes()
        assert b'TimeoutError: The read operation timed out' in raw('client.log')
        assert receipt['status'] == 'COMMAND_FAILED' and receipt['child_returncode'] != 0
        assert receipt['nvml_session']['worker_reaped'] and result['model_exit'] == 0
        assert result['status'] == 'INCOMPLETE' and result['starts'] == 1
        assert result['ports_free'] and result['protected_unchanged']
        response = record['response']
        assert response['status'] == 'failed' and response['error']['code'] == 'client_disconnected'
        assert response['output'] == [] and response['usage']['output_tokens'] == 127
        assert record['events'][-1]['type'] == 'response.failed'
        assert json.loads(gzip.decompress(raw('upload.wire.gz')))['bytes'] == 1865
        return result, record


def check():
    result = json.loads((HERE/'result.json').read_bytes())
    interrupted, first = check_first_attempt()
    assert interrupted['protected'] == result['protected']
    assert interrupted['manifest'] == result['manifest'] and interrupted['engine'] == result['engine']
    receipt = json.loads((HERE.parent/'serve-integrated-recovery-release-20261213/issued.json').read_bytes())['publication']
    assert result['registered_revision'] == receipt['publication_revision'] == 776
    assert result['manifest'] == receipt['primary'] and result['engine'] == receipt['engine']
    assert result['status'] == 'PASS' and result['starts'] == 1 and result['model_exit'] == 0
    assert result['ports_free'] and result['protected_unchanged'] and len(result['protected']) == 13
    lease = json.loads((HERE/'lease.json').read_bytes())
    samples = [json.loads(row) for row in gzip.decompress((HERE/'nvml.jsonl.gz').read_bytes()).splitlines()]
    verify_lease_samples(lease, samples)
    assert lease['status']=='COMPLETED' and lease['child_returncode']==0 and lease['nvml_session']['worker_reaped']
    assert {p for sample in samples for p in sample['pids']} == {result['pid']} and samples[-1]['pids'] == []

    raw = json.loads(gzip.decompress((HERE/'http.json.gz').read_bytes()))
    case = result['business']
    assert case['model_requests'] == 1 and list(raw) == [r['name'] for r in case['requests']]
    assert [r['status'] for r in case['requests']] == [200]*7 + [404,404]
    for r in case['requests']:
        value = raw[r['name']]
        data = base64.b64decode(value, validate=True) if r['name'].startswith('download') else value.encode()
        assert sha256(data).hexdigest() == r['sha256']
    source = (ROOT/'tests/fixtures/file_video/transition.mp4').read_bytes()
    prepared = json.loads((HERE/'prepared.json').read_bytes())
    assert prepared['source_sha256']==case['source_sha256']==sha256(source).hexdigest()
    output = base64.b64decode(raw['download'],validate=True)
    assert output == base64.b64decode(raw['download_again'],validate=True)
    assert output[:len(source)] == source and struct.unpack_from('>I4s', output, len(source)) == (23, b'free')
    assert output[len(source)+8:] == b'q4t-tool-output' and len(output) == case['bytes'] == len(source)+23
    assert sha256(output).hexdigest() == prepared['output_sha256'] == case['output_sha256']
    def events(name):
        return [json.loads(line[6:]) for line in raw[name].splitlines() if line.startswith('data: {')]
    live=events('live')
    assert live==events('replay') and [e['sequence_number'] for e in live]==list(range(case['events']))
    saved=json.loads(raw['saved'])
    assert live[-1]['type']=='response.completed' and live[-1]['response']==saved and saved['id']==case['response']
    assert first['response']['id'] != saved['id'] and first['response']['text'] == saved['text']
    def item(kind):
        found, = [v for v in saved['output'] if v['type']==kind]
        return found
    child,parent,program_out = [item(t) for t in ('code_interpreter_call','program','program_output')]
    assert child['id']==case['child'] and parent['call_id']==program_out['call_id']==case['parent']
    assert program_out['status']==child['status']=='completed'
    part,=item('message')['content']
    target='sandbox:/mnt/data/result.mp4'
    expected={'bytes':len(output),'artifact':target}
    assert all(json.loads(v)==expected for v in (part['text'],program_out['result'],child['outputs'][0]['logs']))
    a,=part['annotations']
    added,=[e for e in live if e['type']=='response.output_text.annotation.added']
    assert a==added['annotation']==case['annotation'] and a['type']=='container_file_citation'
    assert part['text'][a['start_index']:a['end_index']]==target
    meta=json.loads(raw['metadata'])
    assert meta['id']==a['file_id'] and meta['container_id']==a['container_id']==child['container_id']
    assert meta['path']==target.removeprefix('sandbox:') and meta['bytes']==len(output) and a['filename']=='result.mp4'
    rows={r['name']:r for r in case['requests']}
    path='/containers/'+a['container_id']+'/files/'+a['file_id']+'/content'
    assert all(rows[name]['method']=='GET' and rows[name]['path']==path for name in ('download','download_again','foreign'))
    assert rows['absent']['path']!=path and json.loads(raw['absent'])['error']['code']==json.loads(raw['foreign'])['error']['code']
    return len(case['requests']),len(live)


if __name__ == '__main__':
    requests,frames=check()
    print(f'Verified {requests} HTTPS exchanges, {frames} original events and both binary downloads.')
