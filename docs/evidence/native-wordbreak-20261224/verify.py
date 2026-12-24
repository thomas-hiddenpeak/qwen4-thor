"""Offline verification for #1505. No models, recordings, ICU or GPU access."""
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / name).read_bytes())


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def check_host():
    checks = read('checks.json')
    assert checks['source'] == 'a0bd6bbf5681a7d3f5adf460042a6db512d6941a'
    assert checks['registered'] == dict(revision=796, desired='STOPPED', unchanged=True,
        binary='fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')
    data = ROOT.parents[2] / 'src/audio/word_break_data.inc'
    assert checks['data'] == digest(data.read_bytes())
    assert checks['failed_thai']['differences'] == 2
    assert checks['failed_mark_count'] == 1353
    assert checks['first_host'][-1] == '19 tests, 9 passed, 10 failed, 0 skipped'
    assert sum('ASSETS is required' in line for line in checks['first_host']) == 10
    for test, count in [('q4t_aligner_postprocess_tests', 11), ('san', 11),
                        ('q4t_unicode_native_tests', 4), ('q4t_asr_tokenizer_tests', 19)]:
        lines = checks['host'][test]
        assert lines[-1] == f'{count} tests, {count} passed, 0 failed, 0 skipped'
        assert len(set(lines[:-1])) == len(lines) - 1 == count
        assert all(line.startswith('[PASS] ') for line in lines[:-1])
    assert checks['host']['san'] == checks['host']['q4t_aligner_postprocess_tests']
    inputs = dict(cjdict=315964, thaidict=26383, burmesedict=41120,
                  laodict=30550, khmerdict=81028)
    inputs.update({name+'-joined': 10000 for name in list(inputs)})
    inputs.update(unicode=1826, mixed=50000, forms=4112, punctuation=50000, pictographs=42444)
    inputs['kana-marks'] = 50000
    parity = checks['parity']
    assert inputs == {k: v['inputs'] for k, v in parity.items()}
    assert all(row['differences'] == 0 for row in parity.values())
    assert sum(v['words'] for v in parity.values()) == 2108535
    assert checks['no_build_python'] is True
    assert checks['strict'] == [f'-- Native {p} direct ELF dependency check passed'
                                for p in ('guardian', 'engine')]
    assert checks['rejected'] == 'Unexpected direct dependency in engine libicuuc.so.74'
    for deps in [checks['guardian']['needed'], *checks['host_needed'].values()]:
        assert deps and not any('icu' in lib for lib in deps)


def check_business():
    business = read('business.json')
    plan = business['plan']
    old, new = (business['runs'][key] for key in ('old', 'new'))
    assert old['binary'] == '7412b0dba39095285e97fa8fdc9e28d608327ea24c0da2cffd8d81f0e06f2de1'
    assert old['protocol'] != new['protocol'] and old['binary'] != new['binary']
    assert set(new['needed']) == {'libcudart.so.13', 'libcublasLt.so.13',
        'libstdc++.so.6', 'libm.so.6', 'libgcc_s.so.1', 'libc.so.6', 'ld-linux-aarch64.so.1'}
    assert set(old['needed']) == set(new['needed']) | {'libicuuc.so.74'}
    assert old['outputs'] == new['outputs']
    for key, run in [('old', old), ('new', new)]:
        assert run['binary'] == plan['binaries'][key]
        assert run['ready_after'] and run['closed'] and run['returncode'] == 0
        assert run['chat']['text'].strip() == '42'
        assert run['chat']['finish_reason'] == 'stop' and run['chat']['tokens'] > 0
        assert run['reservation'] == dict(status='PASS', allocated=1606, consumed=1606, freed=1606)
        assert run['quota'] == dict(charged_bytes=0, live_bytes=0, pending_bytes=0, unknown_bytes=0)
        points = ['capabilities', 'ja', 'ko', 'zh', 'chat']
        assert [(r['name'], r['http']) for r in run['calls']] == [(name, 200) for name in points]
        assert run['icu'] == dict.fromkeys(['ready', *points, 'final'], key == 'old')
        assert run['python'] == dict.fromkeys(run['icu'], False)
        for call in run['calls'][1:4]:
            out = run['outputs'][call['name']]
            assert out['body_sha256'] == call['sha256']
    for code, language, count in [('ja', 'Japanese', 10), ('ko', 'Korean', 11), ('zh', 'Chinese', 13)]:
        result = new['outputs'][code]
        assert result['language'] == language and len(result['words']) == count
        assert result['duration'] == plan['clips'][code]['duration_ms'] / 1000
        assert result['usage'] == dict(type='duration', seconds=result['duration'])
        assert result['exact_text_equal'] == (code == 'zh')
        assert result['target_content_equal'] == (code != 'ja')
        times = []
        for row in result['words']:
            assert re.fullmatch('[a-f0-9]{64}', row['sha256'])
            assert 0 <= row['start'] <= row['end'] <= result['duration']
            times.extend([row['start'], row['end']])
        assert times == sorted(times)
        if code == 'zh':
            oracle = plan['zh_oracle']
            assert [round(t * 1000) for t in times] == oracle['milliseconds']
            assert [w['sha256'] for w in result['words']] == [
                digest(word.encode()) for word in oracle['words']]
    review = read('review.json')
    assert sum(before != after for before, after in review['wb3c']) == 4
    assert review['first_use'] == [f'{c} cold=2 warm=3 first=3 again=3' for c in ('ー', 'ｰ')]
    initial = review['initial']
    assert initial['binary'] != new['binary'] and initial['protocol'] != new['protocol']
    assert initial['outputs'] == new['outputs'] and initial['chat'] == new['chat']
    assert initial['closed'] and initial['returncode'] == 0 and initial['ready_after']
    assert initial['quota'] == new['quota'] and initial['reservation'] == new['reservation']
    check_lease(read('lease.json'))
    check_lease(read('lease-final.json'))


def check_lease(lease):
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['released'] and lease['lease_inherited_by_child']
    assert lease['compute_backend'] == 'nvml' and not lease['performance_acceptance']
    worker = lease['nvml_session']
    assert worker['worker_returncode'] == 0 and worker['worker_reaped']
    assert worker['status'] == 'OK' and worker['queries'] == worker['completed_queries'] > 0


if __name__ == '__main__':
    check_host()
    check_business()
    print('PASS native alignment boundaries, direct ELF checks and paired Thor HTTP responses')
