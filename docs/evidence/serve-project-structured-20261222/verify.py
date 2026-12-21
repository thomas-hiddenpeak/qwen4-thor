"""Reconcile the Thor traces offline without processes, service access or SDKs."""
import gzip
from runpy import run_path
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSIONS = ('2.8.1', '2.33.0', '3.42.1', '3.55.1')
DRIFT = ('user', 'safety_identifier', 'service_tier', 'top_p', 'truncation',
         'prompt_cache_key', 'prompt_cache_retention', 'prompt_cache_options')
FROZEN = (*DRIFT, 'failed', 'incomplete', 'same', 'equivalent')


def load(name):
    raw = (HERE/name).read_bytes()
    return json.loads(gzip.decompress(raw) if name.endswith('.gz') else raw)


def verify(name, fixed):
    runs = load(name)
    assert runs.keys() == {'python-'+v for v in VERSIONS}
    count = blocked = recovered = 0
    for i, py in enumerate(VERSIONS):
        node = ('6.34.0', '7.47.0')[i % 2]
        group = runs['python-'+py]
        assert len(group) == 4
        for beta in (False, True):
            structured = bool(i // 2) != beta
            revision = 794 if structured else 792
            for asynchronous in (False, True):
                node_first = bool(i % 2) != asynchronous
                mode = ('sync', 'async')[asynchronous]
                key = '/'.join(('node-'+mode if node_first else mode+'-node',
                                'beta' if beta else 'ordinary', 'json' if structured else 'text'))
                first, second = (node, py) if node_first else (py, node)
                cases = group[key]
                assert set(cases) == set(FROZEN)
                for kind, steps in cases.items():
                    version = 'responses-release-v6' if fixed else 'responses-release-v5'
                    start = dict(methods=['call', 'answer'], version=first, reads=[32, 16],
                                 format=version, history=True, final=False,
                                 result='lookup_remote')
                    success = dict(methods=['get'], version=second, reads=[], format=version,
                                   history=True, final=True, result=revision)
                    refusal = dict(success, final=False, result='lookup_invalid')
                    if kind in ('failed', 'incomplete'):
                        expected = [start, refusal]
                    elif kind in DRIFT and fixed:
                        expected = [start, refusal, success]
                        blocked += 1
                        recovered += 1
                    else:
                        expected = [start, success]
                    assert json.dumps(steps, sort_keys=True) == json.dumps(expected, sort_keys=True), (py, key, kind)
                    count += 1
    assert count == 192 and blocked == recovered == (128 if fixed else 0)


def check():
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    assert load('device.json') == dict(arch='aarch64', model='NVIDIA Jetson AGX Thor Developer Kit')
    verify('before.json.gz', False)
    verify('after.json.gz', True)
    versions = load('versions.json')
    assert versions['writers'] == [
        '6378cfb678ca754d4b7d749a974858c9033cdf105a72648aab5a8acac058f49c',
        '6c101691972878c28d2c8cdb8d2460f434cbbb4d2786c86a9fc0eccd92bacc92']
    assert versions['responses'] == [
        dict(writer='responses-release-v6' if reverse else 'responses-release-v' + v,
             completed=done, accepted=not reverse, original_records_unchanged=True,
             sends=[] if reverse or done else ['answer-get'])
        for v in ('4', '5') for reverse in (False, True) for done in (False, True)]
    assert versions['chat'] == {
        label: [dict(done=done, structured=structured,
                     sends=[] if done or label == 'old-baseline' else ['answer-lookup'],
                     result='unrelated stream event record' if label == 'old-baseline' else 'ok')
                for done in (False, True) for structured in (False, True)]
        for label in ('old-baseline', 'old-new', 'baseline-new', 'new-baseline')}
    tests = (HERE/'tests.txt').read_text()
    assert 'Ran 143 tests' in tests and tests.strip().endswith('OK')
    readers = run_path(str(HERE/'readers.py'))
    readers['verify'](load('readers.json.gz'), readers['contract']['fixtures']())
    print('192 host handoffs per version, 128 conflicts blocked then recovered, 24 version checks')


if __name__ == '__main__':
    check()
