"""Verify the Thor MCP continuation repro and fix at the reviewed commit."""
from hashlib import sha256
from pathlib import Path
import gzip
import json
import re

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def read(path):
    data = path.read_bytes()
    return json.loads(gzip.decompress(data) if path.suffix == '.gz' else data)


def digest(data):
    return sha256(data).hexdigest()


def verify():
    host = read(HERE / 'host.json.gz')
    device = read(HERE / 'device.json')
    assert device == {k: host[k] for k in ('arch', 'model')}
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    name = 'responses_mcp_video_history_accepts_only_prepared_frames'
    expected = re.findall(r'"(responses_\w+)"', (HERE / 'entry.cpp').read_text())
    assert len(set(expected)) == len(expected) == 6 and name in expected
    for label in ('setup', 'first', 'units'):
        log = host[label]
        assert sorted(re.findall(r'^\[PASS\] (\w+)$', log, re.M)) == sorted(
            k for k in expected if label == 'units' or k != name)
        if label == 'units':
            assert '6 tests, 6 passed, 0 failed, 0 skipped' in log
            assert '[FAIL]' not in log
        else:
            assert '6 tests, 5 passed, 1 failed, 0 skipped' in log
            assert log.count('invalid_request: unresolved Responses content type') == 2
            assert 'CHECK failed: media_ready && plan_ready' in log and '[FAIL] ' + name in log
    assert not host['audit']['errors'] and host['audit']['mutation_checks'] == 41
    for key, source in host['drivers'].items():
        compile(source, key, 'exec')
    previous = HERE.parent / 'serve-tool-video-20261220' / 'fields'
    first, final = [read(p / 'native.json') for p in (previous, HERE)]
    assert (first['engine'], first['server'], first['protocol']) == (
        final['prior'], final['prior_server'], final['prior_protocol'])
    manifests = []
    for folder, pin in [(previous, first), (HERE, final)]:
        raw = gzip.decompress((folder / 'sources.json.gz').read_bytes())
        assert digest(raw) == pin['source_manifest']
        manifests.append(json.loads(raw))
        assert len(manifests[-1]) == pin['sources'] == 1157
    before, after = manifests
    key = 'src/server/responses_mcp_preparation.cpp'
    assert before.keys() == after.keys()
    assert {k: [v, after[k]] for k, v in before.items() if v != after[k]} == final['changed'] == {
        key: [before[key], digest((ROOT / key).read_bytes())]}
    assert 'CMakeFiles/q4t_server.dir/' + key + '.o' in final['objects']
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert final['retained'] == {**first['retained'], 'libq4t_server.a': final['server'],
                                 main: final['objects'][main]}
    test = 'tests/server_responses_mcp_state_test.cpp'
    text = (ROOT / test).read_text()
    start = text.index('Q4T_TEST(' + name + ')')
    end = text.index('Q4T_TEST(responses_mcp_state_catalog_rejects_forgery_scope_and_model)')
    setup = (text[:start] + host['setup_test'] + text[end:]).encode()
    for label, pin in [('setup', first), ('first', first), ('units', final)]:
        link = host['setup_link'] if label == 'setup' else read(HERE / (label + '-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        assert all(link['linked'][k] == pin['retained'][k] == v for k, v in pin['libraries'].items())
        assert set(link['inputs']) == {test, 'entry.cpp', 'src/server/file_video.cpp',
                                      'tests/server_responses_tool_discovery_test.cpp'}
        for key, value in link['inputs'].items():
            raw = setup if key == test and label == 'setup' else ((ROOT if '/' in key else HERE) / key).read_bytes()
            assert digest(raw) == value
    print('PASS Thor MCP video history, two preflight rejections reproduced, 6/6 fixed')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    verify()
