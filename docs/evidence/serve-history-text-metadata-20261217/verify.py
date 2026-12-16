"""Validate the captured native decisions, retained bytes and public wire contracts."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-durable-response-cancel-20261217'
sys.path.insert(0, str(HERE))
from cases import cases


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check(data):
    samples = list(cases())
    names = [case['case'] for case in samples]
    assert len(samples) == len(set(names)) == 26
    valid = {'valid', 'empty'}
    dynamic = {'utf16', 'utf8', 'url_zero', 'file_oversize', 'container_oversize'}
    routes = {'input_item', '/v1/responses', '/v1/responses/input_tokens', '/v1/responses/compact',
              '/v1/conversations', '/v1/conversations/{conversation_id}/items'}
    expected = []
    replay = []
    for case in samples:
        name = case['case']
        key = 'msg_' + name
        field = case['field']
        assert (not field) == (name in valid)
        assert data['schema'][name] == {r: name in valid | dynamic for r in routes}
        path = 'input[0].content[1].' + field if field else 'ok'
        message = 'invalid_request/400/' + path if field else 'ok'
        expected.append([name, path, message, message.replace('/input[', '/items[')])
        replay.append([key, 'read', path, '0' if field else '1'])
    assert data['admission']['before'] == [[n, 'ok', 'ok', 'ok'] for n in names]
    assert data['admission']['fixed'] == data['admission']['after'] == expected
    assert data['replay']['reference'] == [['msg_' + n, 'read', 'ok', '1'] for n in sorted(names)]
    assert data['replay']['fixed'] == sorted(replay)
    stored = data['storage']
    assert stored['before-output'] == stored['reference-library'] == stored['fixed-library']
    for group, accepted in [('before-output', names), ('fixed-output', valid)]:
        assert set(stored[group]) == {kind + '.msg_' + n for n in accepted for kind in ('item', 'conversation')}
        assert all(len(bytes.fromhex(pin)) == 32 for pin in stored[group].values())
    builds = data['build']
    baseline = json.loads((PRIOR / 'native.json').read_bytes())
    for profile in builds.values():
        assert profile['linked'] == builds['before']['linked']
        assert profile['linked']['libq4t_server.a'] == baseline['server']
        assert profile['source_manifest'] == baseline['source_manifest']
        assert len(bytes.fromhex(profile['binary'])) == 32
    assert len({v['binary'] for v in builds.values()}) == 4
    assert not builds['before']['changed']
    assert set(builds['after']['changed']) == {'src/server/responses_item_shape.cpp'}
    assert builds['reference']['changed'] == builds['after']['changed']
    paths = ['include/q4t/server/responses_item_shape.h', 'src/server/responses_input.cpp',
             'src/server/responses_item_shape.cpp']
    assert builds['fixed']['changed'] == {name: digest(ROOT / name) for name in paths}
    for name, pin in builds['fixed']['source'].items():
        directory = HERE if name in ('probe.cpp', 'replay.cpp') else ROOT / (
            'tests' if name.endswith('_test.cpp') else 'src/server')
        assert pin == digest(directory / name)
    log = data['tests']
    assert '679 matched, 0 differed, 3 HTTP-only' in log
    assert log.count('[PASS]') == 16 and log.endswith('16 tests, 16 passed, 0 failed, 0 skipped\n')
    for name, total in [('test_contract', 34), ('test_stored_history', 13), ('test_history_association', 22)]:
        text = data['python'][name]
        assert f'Ran {total} tests' in text and text.strip().endswith('OK')


def main():
    if not __debug__:
        raise RuntimeError('Verification needs assertions')
    path = HERE / 'results.json.gz'
    host = json.loads((HERE / 'thor.json').read_bytes())
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    assert digest(path) == host['artifacts_sha256'] and host['model_starts'] == host['gpu_probes'] == 0
    data = json.loads(gzip.decompress(path.read_bytes()))
    check(data)
    for area, key, old in [('admission', 'fixed', 'before'), ('replay', 'fixed', 'reference'),
                           ('storage', 'fixed-output', 'before-output'), ('build', 'fixed', 'after')]:
        changed = deepcopy(data)
        changed[area][key] = data[area][old]
        try:
            check(changed)
        except AssertionError:
            continue
        raise AssertionError('Undetected regression in ' + area)
    print('26 cases, 24 invalid, 52 legacy files unchanged, 16 native and 69 Python tests, 6 schemas')


if __name__ == '__main__':
    main()
