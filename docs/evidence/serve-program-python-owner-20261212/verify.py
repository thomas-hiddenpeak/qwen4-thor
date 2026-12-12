"""Check the original HTTPS invocation, real PID exits and the persisted handoff boundary."""
import gzip
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / 'serve-program-python-progress-20261212'


def read(path):
    return json.loads(path.read_bytes())


def main():
    original = json.loads(gzip.decompress((BASE / 'wire.json.gz').read_bytes()))
    resource = json.loads(original['original'])
    child, = (item for item in resource['output'] if item['type'] == 'code_interpreter_call')
    parent, = (item for item in resource['output'] if item['type'] == 'program')
    intent = read(HERE / 'intent.json')
    assert all(child[k] == intent[k] for k in ('id', 'container_id', 'code'))
    assert intent['program_id'] == parent['id'] and intent['parent_call_id'] == parent['call_id']
    assert json.loads(intent['invocation']['arguments'])['code'] == intent['code']
    result = read(HERE / 'result.json')
    assert result['arch'] == 'aarch64' and 'Thor' in result['model']
    assert result['model_starts'] == result['gpu_leases'] == 0
    assert result['writer_pid'] > 1 and result['python_worker_pid'] > 1
    assert result['writer_pid'] != result['python_worker_pid']
    assert result['writer_exit'] == result['python_worker_exit'] == -9 and result['all_children_reaped']
    initial, busy, retry = (result[k] for k in ('original', 'busy', 'retry'))
    assert initial['child'] == retry['child'] == intent['id']
    assert initial['container'] == retry['container'] == intent['container_id']
    assert busy == dict(status=409, code='program_python_in_progress', files=0, independent_logs='42\n',
                        foreign_status=404, claim_until=initial['claim_until'])
    assert 0 < result['remaining_at_conflict_s'] <= 60
    assert initial['claim_until'] <= result['retry_at_unix_s']
    assert retry['revision'] > initial['revision'] > 0 and retry['path'] == '/mnt/data/runs.txt'
    assert retry['logs'] == retry['replayed_logs'] == 'X\n' and retry['read_bytes_repr'] == "b'X'\n"
    source = read(HERE / 'source.json')
    assert source['baseline'] == result['source_commit'] and source['native_manifest'] == read(BASE / 'source.json')['native_manifest']
    assert source['intent_sha256'] == hashlib.sha256((HERE / 'intent.json').read_bytes()).hexdigest()
    print('Verified real Thor writer/worker death, isolated work during the claim, expiry and one durable file.')


if __name__ == '__main__':
    main()
