"""Verify frozen planner and HTTP mock observations without SDK or GPU imports."""
import gzip
import hashlib
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = HERE.parent / 'serve-responses-group-20261215'
sys.path.insert(0, str(ROOT))
from tools.serve_protocol.cases import cases


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def bindings():
    linked = read(BASE / 'primary-linked.json')
    candidate = read(HERE.parent / 'serve-response-reconcile-memory-20261216/native.json')
    build = read(HERE / 'build.json')
    assert build['driver'] == sha(HERE.parent / 'serve-chat-tool-presence-20261214/plan.cpp')
    assert linked['engine'] == candidate['prior']
    assert build['libraries'] == linked['libraries'] | {'libq4t_server.a': candidate['server']}
    assert (build['sources'], build['protocol']) == (candidate['source_manifest'], candidate['protocol'])
    baseline = read(HERE / 'readback.json')
    assert baseline['revision'] == 790 and not baseline['installed']
    assert baseline['live_requests'] == baseline['model_starts'] == 0
    for path, digest in baseline['files'].items():
        assert sha(ROOT / path) == digest
    old = baseline['sources_with_previous_hash']
    sources = read(ROOT / 'docs/serve-input-semantics-v1.json')['sources_sha256']
    assert len(old) == 5
    for path, digest in old.items():
        assert digest != sources[path] == sha(ROOT / path)
    registered = read(BASE / 'registration/packages.json')
    assert set(baseline['packages']) == {'primary', 'fallback'}
    installed = baseline['packages']['primary']['declarations']
    for role, package in baseline['packages'].items():
        assert package['manifest_sha256'] == registered[role]['manifest_sha256']
        assert package['declarations'] == installed
    for key, name in [('message', 'serve-message-profile-v3.schema.json'),
                      ('openapi', 'serve-openapi-bundle-v1.json')]:
        assert installed[key] != baseline['files']['docs/' + name]


def sdk_history(outcomes):
    requests = runpy.run_path(str(HERE / 'history.py'))['requests']()
    sdks = read(HERE / 'sdk.json.gz')
    assert set(sdks) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                         'node-6.34.0', 'node-7.47.0'}
    assert len(requests) == 179
    for rows in sdks.values():
        assert rows == {k: dict(body=b, extra=[]) for k, b in requests.items()}
    plans = read(HERE / 'native.json.gz')
    assert plans.keys() == requests.keys()
    assert plans['legacy/result-content'] == plans['legacy/result-empty'] != plans['legacy/base']
    assert plans['join/ordered'] == plans['parallel/base']
    assert 'arguments as received' in plans['join/opaque']['prompt']
    valid = {k: 'prompt' in v for k, v in plans.items()}
    assert sum(valid.values()) == 106
    for key, plan in plans.items():
        if valid[key]:
            assert len(plan) == 14 and plan['prompt']
        else:
            assert plan['error']['code'] == 'invalid_request'
            assert plan['error']['param'].startswith('messages[')
    misses = {'modern/omit-id', 'parallel/omit-id'}
    misses.update(mode + '/omit-result-tool_call_id' for mode in ('modern', 'custom', 'parallel'))
    misses.update('join/' + label for label in (
        'foreign', 'duplicate-result', 'duplicate-call', 'orphan', 'missing', 'late', 'extra',
        'legacy-wrong-name', 'legacy-orphan', 'legacy-late', 'legacy-missing', 'legacy-extra'))
    assert len(misses) == 17 and not any(valid[k] for k in misses)
    for kind in ('draft-', 'companion-'):
        for profile in ('chat', 'preflight', 'text', 'vision', 'messages'):
            name = kind + profile
            if profile == 'preflight':
                assert not any(outcomes['flat-preflight'][name].values())
            before = valid | dict.fromkeys(misses, True)
            assert outcomes['before'][name] == before
            draft = before | {'parallel/omit-id': False}
            assert outcomes['final'][name] == (draft if kind == 'draft-' else valid)


def argument_text(outcomes):
    fixtures = cases()
    requests = dict(runpy.run_path(str(HERE / 'arguments.py'))['arguments'](fixtures))
    lines = gzip.decompress((HERE / 'argument-plans.json.gz').read_bytes()).splitlines()
    plans = dict(zip(requests, map(json.loads, lines), strict=True))
    before, after = outcomes['arguments-before'], outcomes['arguments-after']
    valid = {k: 'prompt' in v for k, v in plans.items()}
    assert len(plans) == 45 and sum(valid.values()) == 28 and after['shape'] == valid
    assert sum(before['shape'].values()) == 44
    assert after['expected'] == {r['id']: r['expected'] for r in fixtures
                                  if r['id'].startswith('history-args-')}
    assert after['expected'] == {k: valid[k] for k in before['expected']}
    assert {k for k, v in before['expected'].items() if v != valid[k]} == {
        'history-args-472', 'history-args-473'}
    for suffix, text in [('array', '[]'), ('duplicate', '{"a":1,"a":2}')]:
        for mode in ('identified', 'legacy'):
            prompt = plans[mode + '/' + suffix]['prompt']
            assert 'arguments as received' in prompt and json.dumps(text) in prompt
        for mode in ('flat', 'nested'):
            assert not valid[mode + '/' + suffix]
    for tag, n in [('depth', 64), ('values', 65536), ('number', 16384)]:
        assert valid[f'limits/{tag}{n}'] and not valid[f'limits/{tag}{n+1}']


if __name__ == '__main__':
    bindings()
    results = read(HERE / 'outcomes.json.gz')
    sdk_history(results)
    argument_text(results)
    logs = read(HERE / 'tests.json.gz')
    assert 'generated contract drift:' in logs['baseline.log']
    assert 'FAILED (failures=14)' in logs['red.log'] and not logs['native.log']
    for filename, count in [('final.log', 11), ('policy-final.log', 27)]:
        assert f'Ran {count} tests' in logs[filename] and logs[filename].rstrip().endswith('OK')
    print('Chat history L1 passed: 1074 mock requests, 179 histories, 45 argument cases.')
