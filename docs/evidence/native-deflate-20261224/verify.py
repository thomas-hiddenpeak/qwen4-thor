"""Offline checks on the paired worker, comparison and device records."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(name):
    return json.loads((HERE / name).read_bytes())


def digest(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def check_run(lease, run, passed):
    assert lease['compute_backend'] == 'nvml' and lease['released']
    assert lease['lease_inherited_by_child'] and not lease['performance_acceptance']
    expected = ('COMPLETED', 0) if passed else ('COMMAND_FAILED', 1)
    assert (lease['status'], lease['child_returncode']) == expected
    monitor = lease['nvml_session']
    assert monitor['status'] == 'OK' and monitor['completed_queries'] > 0
    assert monitor['worker_reaped'] and monitor['worker_returncode'] == 0
    assert run['returncode'] == 0 and run['closed']
    assert all(not v for v in run['quota'].values())
    for key in ('icu', 'python', 'libz'):
        assert run[key] and not any(run[key].values())
    if passed:
        assert run['ready_after'] and all(r['http'] == 200 for r in run['calls'])
        assert run['webp']['answer'] == {'appearance': 'multicolor'}
        assert run['webp']['done'] and run['webp']['matches_stored']
        assert run['webp']['finish'] == 'stop'
        assert run['chat']['text'] == '42' and run['chat']['finish_reason'] == 'stop'
    else:
        assert run['calls'][-1]['http'] == 400
        assert run['error']['code'] == 'invalid_request'
        assert '--allow-media' in run['error']['message']


def main():
    checks = read('checks.json')
    source = digest('src/io/deflate.cpp') + ':' + digest('include/q4t/io/deflate.h')
    assert hashlib.sha256(source.encode()).hexdigest() == checks['identity']
    assert digest('tests/fixtures/file_images/webp/lossless.webp') == checks['fixture']
    assert checks['gcc'] == checks['sanitized'] == [
        'cases=480 diff=0',
        'zlib=1.3 cases=6000 bytes=102427434 blocks=1602,1523,2875 differences=0']
    assert checks['host'][-1] == '19 tests, 19 passed, 0 failed, 0 skipped'
    assert len({s for s in checks['host'] if s.startswith('[PASS] ')}) == 19
    for name in ('engine', 'guardian'):
        assert f'-- Native {name} direct ELF dependency check passed' in checks['strict']
    registration = checks['registration']
    assert registration['unchanged'] and registration['state'] == 'STOPPED'
    assert registration['revision'] == 796
    assert registration['sha256'] == (
        'fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')

    attempts = read('attempts.json')
    assert attempts['window'][-1] == 'cases=480 diff=15'
    first, second = attempts['missing_media'], attempts['media_correction']
    check_run(first['lease'], first['business'], False)
    check_run(second['lease'], second['business'], True)
    run = read('business.json')
    check_run(read('lease.json'), run, True)
    assert run['binary'] == checks['engine'] != first['business']['binary']
    assert first['business']['binary'] == second['business']['binary']
    assert [c['name'] for c in run['calls']] == [
        'capabilities', 'zh', 'webp', 'stored', 'chat']
    assert run['webp']['sha256'] == checks['clients']
    assert run['webp'] == second['business']['webp']
    assert run['compression'] == first['business']['compression']
    ratio = run['compression']
    assert (ratio['bytes'], ratio['compressed']) == (42, 53)
    assert ratio['actual'] == ratio['reference_ratio'] == 42 / 53
    print('PASS native encoder, byte parity, worker tests, Thor and stopped registration')


if __name__ == '__main__':
    main()
