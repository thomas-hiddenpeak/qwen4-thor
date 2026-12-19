"""Verify the Thor program result repro and fix at the reviewed commit."""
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


def review():
    folder = HERE / 'program-result'
    host = read(folder / 'host.json.gz')
    assert read(folder/'device.json') == read(HERE/'device.json') == {k:host[k] for k in ('arch','model')}
    assert 'Program image error field: input[2].output[1]' in host['first']
    name = 'responses_program_api_media_is_prepared_reviewed_and_replayable'
    assert '[FAIL] ' + name in host['first'] and '[PASS] ' + name in host['units']
    assert '8 tests, 7 passed, 1 failed, 0 skipped' in host['first']
    assert '8 tests, 8 passed, 0 failed, 0 skipped' in host['units']
    assert not host['audit']['errors'] and host['audit']['mutation_checks'] == 41
    for key, source in host['drivers'].items():
        compile(source, key, 'exec')
    old = read(HERE/'native.json')
    new = read(folder/'native.json')
    assert (new['prior'], new['prior_server'], new['prior_protocol']) == (
        old['engine'], old['server'], old['protocol'])
    before, after = [read(p/'sources.json.gz') for p in (HERE,folder)]
    assert set(before) == set(after) and digest(gzip.decompress(
        (folder/'sources.json.gz').read_bytes())) == new['source_manifest']
    assert {k:[v,after[k]] for k,v in before.items() if v!=after[k]} == new['changed']
    assert set(new['changed']) == {'include/q4t/server/responses_input.h',
                                   'src/server/responses_execution.cpp', 'src/server/responses_input.cpp'}
    for k in new['changed']:
        assert digest((ROOT/k).read_bytes()) == after[k]
        if k.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+k+'.o' in new['objects']
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert new['retained'] == {**old['retained'], 'libq4t_server.a':new['server'],main:new['objects'][main]}
    test = 'tests/server_responses_program_execution_test.cpp'
    for label, pin in [('first', old), ('units', new)]:
        link = read(folder / (label + '-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        assert all(link['linked'][k] == pin['retained'][k] == v for k,v in pin['libraries'].items())
        assert set(link['inputs']) == {test, 'entry.cpp'}
        assert link['inputs']['entry.cpp'] == digest((folder/'entry.cpp').read_bytes())
        raw = host['intermediate'].encode() if label == 'first' else (ROOT/test).read_bytes()
        assert link['inputs'][test] == digest(raw)
    return host['prior']


def verify():
    host = read(HERE / 'host.json.gz')
    device = read(HERE / 'device.json')
    assert device == {k: host[k] for k in ('arch', 'model')}
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    name = 'responses_program_api_resume_errors_address_submitted_results'
    media = 'responses_program_api_video_child_result_reaches_program_once'
    expected = re.findall(r'"(responses_\w+)"', (HERE / 'entry.cpp').read_text())
    assert len(set(expected)) == len(expected) == 7 and name in expected
    assert sorted(re.findall(r'"(responses_\w+)"', host['first_entry'])) == sorted(expected + [media])
    first_log = host['first']
    assert '8 tests, 6 passed, 2 failed, 0 skipped' in first_log
    assert '[FAIL] '+name in first_log and '[FAIL] '+media in first_log
    assert '400 invalid_request input[0].output[1]: Value is outside the item enum' in first_log
    for source in ('previous', 'conversation'):
        for method in ('create', 'count'):
            for error in ('invalid_tool_output input[3].output','invalid_program_state input[3]'):
                assert f'{source} {method} {error}' in first_log.splitlines()
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', first_log, re.M)) == sorted(set(expected) - {name})
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', host['units'], re.M)) == sorted(expected)
    assert '7 tests, 7 passed, 0 failed, 0 skipped' in host['units']
    assert not host['audit']['errors'] and host['audit']['mutation_checks'] == 41
    for key, source in host['drivers'].items():
        compile(source, key, 'exec')
    previous = HERE.parent / 'serve-mcp-video-20261220'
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
    key = 'src/server/responses_execution.cpp'
    assert before.keys() == after.keys()
    assert {k: [v, after[k]] for k, v in before.items() if v != after[k]} == final['changed'] == {
        key: [before[key], read(HERE/"program-result/native.json")["changed"][key][0]]}
    assert 'CMakeFiles/q4t_server.dir/' + key + '.o' in final['objects']
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert final['retained'] == {**first['retained'], 'libq4t_server.a': final['server'],
                                 main: final['objects'][main]}
    test = 'tests/server_responses_program_execution_test.cpp'
    text = review()
    start = text.index('Q4T_TEST(responses_program_api_stored_resume_sse_and_final_answer)')
    first_test = (text[:start] + host['case918'] + text[start:]).encode()
    for label, pin in [('first', first), ('units', final)]:
        link = read(HERE / (label + '-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        assert all(link['linked'][k] == pin['retained'][k] == v for k, v in pin['libraries'].items())
        assert set(link['inputs']) == {test, 'entry.cpp'}
        for key, value in link['inputs'].items():
            if label == 'first':
                raw = first_test if key == test else host['first_entry'].encode()
            else:
                raw = text.encode() if key == test else (HERE/key).read_bytes()
            assert digest(raw) == value
    print('PASS 8 program error positions, 7 Thor regressions and 8 review checks. Video result repro retained for #918.')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    verify()
