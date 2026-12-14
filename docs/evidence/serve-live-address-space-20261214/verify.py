"""Verify revision identities, real worker observations and allocation contracts."""
from pathlib import Path
import json
import sys
import tempfile
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ISSUED = HERE.parent / 'serve-inference-contract-release-20261214'


def read(path):
    return json.loads((HERE / path).read_bytes())


def verify():
    thor = read('thor.json')
    original = read('baseline.json')
    assert 'Thor' in thor['model'] and thor['arch'] == 'aarch64'
    assert read(ISSUED / 'issued.json')['publication']['publication_revision'] == thor['revision'] == 782
    issued = read(ISSUED / 'registration/packages.json')
    ceiling = {'q4t-live-sip': 256, 'q4t-live-webrtc': 512, 'q4t-sip-media': 512}
    for role in ('primary', 'fallback'):
        package = thor['registered'][role]
        for key in ('manifest', 'engine_manifest'):
            assert package[key] == issued[role][key + '_sha256']
        assert package['workers'] == original['binaries']
    assert set(original['binaries']) == set(ceiling)
    assert len(original['workers']) == 3
    assert {w['role'] for w in original['workers']} == set(ceiling)
    assert all(w['last_limits'] == ['unlimited'] * 2 and w['exit'] == 0 for w in original['workers'])
    current = read('candidate.json')['binaries']
    first = read('standalone-first.json')
    assert first['events'][-1] == 'TimeoutError: timed out'
    assert first['before_fix']['q4t-live-webrtc'] != current['q4t-live-webrtc']
    assert all(current[key] != original['binaries'][key] for key in ceiling)
    for case, arena in (('candidate', '2'), ('standalone', None)):
        data = read(case + '.json')
        assert data['binaries'] == current and data['arenas'] == arena
        logs = (HERE / (case + '.log')).read_text()
        assert logs.strip().endswith('OK') and 'Ran 10 tests' in logs and data['sip_tests'] == 10
        assert 'test_call_answer_ack_secure_audio_and_carrier_hangup' in logs
        workers = data['workers']
        assert len(workers) == len({w['pid'] for w in workers}) == 21
        for w in workers:
            budget = ceiling[w['role']]
            assert w['last_limits'] == [str(budget << 20)] * 2
            assert w['samples'] and 0 < w['VmHWM'] <= w['VmPeak'] <= budget * 1024
            if w['exit'] < 0:
                assert w['fixture_kill'] and w['exit'] == -9
        for role, exits in {'q4t-live-webrtc': [0]*3, 'q4t-live-sip': [0],
                            'q4t-sip-media': [-9] + [0]*7 + [1]*9}.items():
            assert sorted(w['exit'] for w in workers if w['role'] == role) == exits
        assert [row['codec'] for row in data['rtc']] == ['OPUS', 'PCMU', 'PCMA']
        for exchange in data['rtc']:
            assert min(exchange['inbound_samples'], exchange['outbound_samples']) >= 12000
            assert min(exchange['amplitudes']) > 3000 and exchange['data_messages'] == 2
            assert exchange['audio_after_data_channel_close'] and exchange['loopback_ice_candidates'] > 0
    calls = read('dial.json')
    assert current['q4t-live-sip'] == calls['sha256']
    for row, limits in zip(calls['observations'], [(256, 256), (64, 96), (64, 256)], strict=True):
        assert row['hello'] == 'DIAL/2' and row['exit'] == 1
        assert row['observed'] == {'as': [n << 20 for n in limits], 'core': [0, 0]}
    work = ROOT/'build'
    work.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as temp:
        binary = Path(temp)/'test'
        subprocess.run(['g++', '-std=c++23', '-O2', '-Wall', '-Wextra', '-Werror',
                        '-I', ROOT/'src/service', ROOT/'tests/live_worker_limits_test.cpp',
                        '-o', binary], check=True, timeout=45)
        result = subprocess.check_output([binary], timeout=10)
        assert result == (HERE/'limits.log').read_bytes() and result.count(b'PASS ') == 6
    print('Live worker limits verified on 42 call workers, three outbound handshakes and six kernel cases.')


if __name__ == '__main__':
    verify()
