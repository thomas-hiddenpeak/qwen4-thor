"""Compare metered offline pages and actual restored messages without any network."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
AUDIO = HERE.parent / 'serve-chat-audio-contract-20261217'
PRIOR = HERE.parent / 'serve-chat-audio-transcript-20261223'
sys.path.insert(0, str(AUDIO))
from matrix import wave, clip

SWAPS = [('eight', 'tool'), ('eight', 'voice'), ('eight', 'wrong-tool'),
         ('nine', 'eight'), ('wrong-tool', 'eight'), ('wrong-format', 'eight')]


def fixtures():
    source = json.loads(gzip.decompress((HERE.parent / 'serve-chat-mixed-history-20261212/http.json.gz').read_bytes()))
    cid = source[3]['path'].split('/')[4]
    recorded = [json.loads(row['body']) for row in source[3:5]]
    assert [len(page['data']) for page in recorded] == [2, 4]
    assert recorded[1]['data'][2]['content'] == '{"revision":762}'
    for key in ('recorded', 'bytes-0', 'bytes-1'):
        yield key, [cid, recorded, None]
    base = deepcopy(recorded)
    for page in base:
        row = page['data'][0]
        parts = [clip(wave(64)) for _ in range(4)]
        row.update(content=None, content_parts=parts, original_content_parts=deepcopy(parts))
    cases = {k: deepcopy(base) for k in ('eight', 'nine', 'wrong-tool', 'wrong-format', 'tool', 'voice')}
    for field in ('original_content_parts', 'content_parts'):
        cases['nine'][1]['data'][0][field].append(clip(wave(64)))
        cases['voice'][1]['data'][0][field][0] = clip(wave(66))
        cases['wrong-format'][1]['data'][0][field][0]['input_audio']['format'] = 'mp3'
    cases['wrong-tool'][1]['data'][2]['tool_call_id'] = 'other'
    cases['tool'][1]['data'][2]['content'] = '{"revision":763}'
    for key, pages in cases.items():
        yield key, [cid, pages, None]
    for first, later in SWAPS:
        yield first + '/' + later, [cid, cases[first], cases[later][1]['data']]


def collect(root):
    payload = json.dumps(dict(fixtures())).encode()
    def run(cmd):
        return json.loads(subprocess.check_output(cmd, cwd=root, input=payload, timeout=45))
    return {'python': run([sys.executable, '-IB', HERE / 'probe.py']),
            'node': run(['node', HERE / 'probe.mjs'])}


def check(row, old):
    native = json.loads(gzip.decompress((AUDIO / 'observations.json.gz').read_bytes()))['after']
    for key, status in [('split-eight', '200'), ('split-nine', '400'),
                        ('aggregate-26214400', '200'), ('aggregate-26214401', '413')]:
        assert native[key]['native'].split()[0] == status
    assert ((32 << 20) // 4) * 3 < 25 << 20
    plain = ['{"revision":762}', None]
    valid = dict(recorded=plain, eight=[plain[0], wave(64)], tool=['{"revision":763}', wave(64)],
                 voice=[plain[0], wave(66)])
    valid['bytes-0'] = plain
    assert set(row) == {'python', 'node'}
    for mode in row:
        checks = row[mode]
        assert set(checks) == set(dict(fixtures())) and len(checks) == 15
        for key, result in checks.items():
            first, _, later = key.partition('/')
            target = later if later and old else first
            reads = (3 if mode == 'python' else 2) if old else 1
            expected = [valid.get(target, 'invalid'), reads if later else 0]
            assert result == expected, (mode, key, result, expected)
    print('previous' if old else 'current', '30 checks,', 12 if old else 0, 'mismatches')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Assertions are required')
    current = json.loads((HERE / 'readback.json').read_bytes())
    previous = json.loads((PRIOR / 'readback.json').read_bytes())
    assert current['previous_archive_sha256'] == previous['final_archive_sha256']
    assert current['files'].keys() == previous['files'].keys() and len(current['files']) == 8
    assert {k for k, v in current['files'].items() if previous['files'][k] != v} == {
        'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs'}
    for i, record in enumerate(('before.json', 'after.json')):
        check(json.loads((HERE / record).read_bytes()), not i)
