"""Replay the registered control, the candidate stream and the changed HTTP contracts."""
import base64
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / 'serve-program-video-artifact-20261213'
RELEASE = HERE.parent / 'serve-integrated-recovery-release-20261213'
sys.path.insert(0, str(ROOT))
from tools.evalscope.nvml_process_query import verify_lease_samples


def read(path):
    return json.loads(path.read_bytes())


def raw_http(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def events(wire):
    return [json.loads(line[6:]) for line in wire.splitlines() if line.startswith('data: {')]


def comments(wire):
    return [line for line in wire.splitlines() if line.startswith(':')]


def check():
    native = read(HERE / 'native.json')
    publication = read(RELEASE / 'issued.json')['publication']
    result = read(HERE / 'result.json')
    baseline = read(BASE / 'result.json')
    assert publication['publication_revision'] == result['registered_revision'] == 776
    assert result['manifest'] == native['registered_manifest'] == publication['primary']
    assert result['registered_engine'] == native['registered_engine'] == publication['engine']
    assert result['engine'] == native['candidate_engine'] != result['registered_engine']
    assert result['protocol'] == native['candidate_protocol'] != native['registered_protocol']
    assert result['status'] == 'PASS' and result['starts'] == 1 and result['model_exit'] == 0
    assert result['protected_unchanged'] and result['protected'] == baseline['protected'] and result['ports_free']
    assert native['protocol_sources'] == 1151 and list(native['delta']) == ['src/server/http_response.cpp']
    source = ROOT / 'src/server/http_response.cpp'
    path = str(source.relative_to(ROOT))
    change = native['delta'][path]
    manifest = gzip.decompress((HERE/'candidate-sources.json.gz').read_bytes())
    sources = json.loads(manifest)
    assert len(sources) == native['protocol_sources'] and sha256(manifest).hexdigest() == native['manifest_sha256']
    assert sources[path] == change['after'] == sha256(source.read_bytes()).hexdigest()
    assert manifest.count(change['after'].encode()) == 1
    prior_manifest = manifest.replace(change['after'].encode(), change['before'].encode())
    registered = read(RELEASE/'registration/packages.json')['primary']
    assert sha256(prior_manifest).hexdigest() == registered['shell']['source_manifest_sha256']
    assert sha256((HERE/'device.py').read_bytes()).hexdigest() == native['device_driver_sha256']
    with tarfile.open(BASE / 'first-attempt.tar.gz', 'r:gz') as archive:
        client = archive.extractfile('client.py').read()
        original = json.loads(archive.extractfile('response-record.json').read())['record']['data']['response']
    assert native['model_client_sha256'] == sha256(client).hexdigest() and b'context=context,timeout=120' in client
    assert original['status'] == 'failed' and original['error']['code'] == 'client_disconnected'

    lease = read(HERE / 'lease.json')
    samples = [json.loads(row) for row in gzip.decompress((HERE / 'nvml.jsonl.gz').read_bytes()).splitlines()]
    verify_lease_samples(lease, samples)
    assert {pid for row in samples for pid in row['pids']} == {result['pid']} and not samples[-1]['pids']
    raw = raw_http(HERE / 'http.json.gz')
    control = raw_http(BASE / 'http.json.gz')
    assert not comments(control['live'])
    actual = comments(raw['live'])
    assert len(actual) >= 2 and set(actual) == {': keep-alive'} and not comments(raw['replay'])
    live = events(raw['live'])
    assert live == events(raw['replay'])
    assert [e['sequence_number'] for e in live] == list(range(len(live)))
    stored = json.loads(raw['saved'])
    assert stored == live[-1]['response'] and live[-1]['type'] == 'response.completed'
    assert stored['completed_at'] > stored['created_at']
    previous = json.loads(control['saved'])
    assert stored['id'] != previous['id'] and stored['text'] == previous['text'] == original['text']
    by_kind = {e['type']: e for e in stored['output']}
    assert len(by_kind) == len(stored['output']) == 4
    tool = by_kind['code_interpreter_call']
    program = by_kind['program']
    child_out = by_kind['program_output']
    assert child_out['call_id'] == program['call_id'] and tool['status'] == child_out['status'] == 'completed'
    part, = by_kind['message']['content']
    annotation, = part['annotations']
    added, = [e['annotation'] for e in live if e['type'] == 'response.output_text.annotation.added']
    assert added == annotation and tool['container_id'] == annotation['container_id']
    metadata = json.loads(raw['metadata'])
    assert annotation['type'] == 'container_file_citation' and annotation['file_id'] == metadata['id']
    assert metadata['path'] == '/mnt/data/result.mp4' and metadata['container_id'] == annotation['container_id']
    target = 'sandbox:' + metadata['path']
    assert part['text'][annotation['start_index']:annotation['end_index']] == target
    data = base64.b64decode(raw['download'], validate=True)
    assert raw['download'] == raw['download_again'] == control['download']
    expected = read(BASE / 'prepared.json')
    assert len(data) == metadata['bytes'] == expected['output_bytes'] and sha256(data).hexdigest() == expected['output_sha256']
    for value in (part['text'], child_out['result'], tool['outputs'][0]['logs']):
        assert json.loads(value) == {'bytes': len(data), 'artifact': target}
    rows = result['business']['requests']
    assert list(raw) == [row['name'] for row in rows] and [row['status'] for row in rows] == [200] * 7 + [404,404]
    for row in rows:
        value = raw[row['name']]
        body = base64.b64decode(value, validate=True) if row['name'].startswith('download') else value.encode()
        assert sha256(body).hexdigest() == row['sha256']
    assert json.loads(raw['foreign'])['error']['code'] == json.loads(raw['absent'])['error']['code']

    before = (HERE/'before.log').read_text()
    after = (HERE/'after.log').read_text()
    failures = {'http_session_empty_writes_preserve_idle_heartbeats', 'http_session_empty_terminal_write_cannot_finish'}
    assert set(re.findall(r'^\[FAIL\] (\S+)', before, re.M)) == failures
    assert '16 tests, 14 passed, 2 failed, 0 skipped' in before and '16 tests, 16 passed, 0 failed, 0 skipped' in after
    existing = (HERE/'http-response.log').read_text()
    summary = re.search(r'^(\d+) tests, (\d+) passed, 0 failed, 0 skipped$', existing, re.M)
    assert summary and summary[1] == summary[2] and int(summary[1]) > 0
    return len(actual), len(live), stored['completed_at']-stored['created_at'], int(summary[1])


if __name__ == '__main__':
    beats, frames, duration, regressions = check()
    print(f'Original 120 s client completed in {duration}s with {beats} live keepalives and {frames} durable events. '
          f'Both binary downloads, tenant controls, 16 session and {regressions} response contracts verified.')
