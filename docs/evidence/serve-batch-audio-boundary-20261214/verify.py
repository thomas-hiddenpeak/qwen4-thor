"""Read the native Batch observations and their original input and answer."""
import base64
import gzip
import hashlib
import io
import json
from pathlib import Path
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def load(path):
    return json.loads(path.read_bytes())


def main():
    host = load(HERE / 'host.json')
    assert host['arch'] == 'aarch64' and 'Thor' in host['model'] and host['device_models_started'] == 0
    assert host['compared']['registered']['server_lib'] != host['compared']['main']['server_lib']
    prior = HERE.parent / 'serve-chat-audio-http-20261118'
    batch = load(prior / 'batch-terminal.json')
    answer = load(prior / 'batch-result.wire')
    assert batch['status'] == 'completed' and batch['endpoint'] == '/v1/chat/completions'
    assert batch['request_counts'] == dict(total=1, completed=1, failed=0)
    assert answer['response']['status_code'] == 200
    assert answer['response']['body']['choices'][0]['message']['content'] == '交易'
    transcript = load(HERE.parent / 'serve-asr-http-20261117/service-http-05/zh-quality.json')
    assert transcript['exact'] and '交易' in transcript['text']
    capture = HERE.parent / 'serve-chat-audio-cache-20261214/http.json.gz'
    row = json.loads(gzip.decompress(capture.read_bytes()))['write']
    audio = row['request']['messages'][0]['content'][1]['input_audio']
    ref = audio['data']
    assert ref['repo_file'] == 'tests/fixtures/asr/asr_zh.wav'
    original = (ROOT / ref['repo_file']).read_bytes()
    assert hashlib.sha256(original).hexdigest() == ref['sha256']
    audio['data'] = base64.b64encode(original).decode()
    raw = json.dumps(row['request'], ensure_ascii=False, separators=(',', ':')).encode()
    assert hashlib.sha256(raw).hexdigest() == row['request_sha256']
    cases = ('batch_chat_audio_preserves_originals_and_reserves_without_transcribing',
             'batch_audio_boundary_round_trip_after_source_pdf_erasure')
    before = (HERE / 'registered.txt').read_text()
    after = (HERE / 'main.txt').read_text()
    assert all('[FAIL] ' + name in before and '[PASS] ' + name in after for name in cases)
    assert before.count('Expected breakpoint on a cacheable content part') == 2
    assert 'original_part=2 effective_part=4 ttl=43200 input_exact=0 prompt_budget=12288 preparation_output=1024 output=32' in after
    assert '2 tests, 2 passed, 0 failed, 0 skipped' in after
    with tarfile.open(fileobj=io.BytesIO((HERE / 'native-source.tar.gz').read_bytes()), mode='r:gz') as archive:
        source = archive.extractfile('probe.cpp').read().decode()
    tracked = (ROOT / 'tests/server_batch_preparation_test.cpp').read_text()
    start = tracked.index('Q4T_TEST(' + cases[0] + ')')
    assert tracked[start:tracked.index('\n}', start) + 2] in source
    print('PASS: both native Batch cases, original recording and saved Batch answer')


if __name__ == '__main__':
    main()
