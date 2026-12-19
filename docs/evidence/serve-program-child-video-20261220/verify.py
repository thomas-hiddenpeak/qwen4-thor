"""Verify the Thor program video result repro and fix at the reviewed commit."""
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


def limit():
    parent = HERE / 'mixed'
    folder = HERE / 'limit'
    host = read(folder / 'host.json.gz')
    assert read(folder/'device.json') == read(HERE/'device.json') == {k:host[k] for k in ('arch','model')}
    expected = re.findall(r'"(responses_\w+)"', (HERE/'entry.cpp').read_text())
    assert (folder/'entry.cpp').read_bytes() == (HERE/'entry.cpp').read_bytes()
    assert '413 file_input_capacity_exceeded : Combined files' in host['first']
    assert '400 invalid_program_state input: Program history exceeds working set' in host['first']
    assert set(re.findall(r'^\[FAIL\] (\w+)$', host['first'], re.M)) == {
        'responses_program_api_video_child_result_reaches_program_once',
        'responses_program_api_stored_resume_sse_and_final_answer'}
    assert '10 tests, 8 passed, 2 failed, 0 skipped' in host['first']
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', host['units'], re.M)) == sorted(expected)
    assert '10 tests, 10 passed, 0 failed, 0 skipped' in host['units']
    assert not host['audit']['errors'] and host['audit']['mutation_checks'] == 41
    for key, source in host['drivers'].items():
        compile(source, key, 'exec')
    old = read(parent/'native.json')
    new = read(folder/'native.json')
    assert (new['prior'], new['prior_server'], new['prior_protocol']) == (
        old['engine'], old['server'], old['protocol'])
    before, after = [read(p/'sources.json.gz') for p in (parent,folder)]
    assert set(before) == set(after) and digest(gzip.decompress(
        (folder/'sources.json.gz').read_bytes())) == new['source_manifest']
    assert {k:[v,after[k]] for k,v in before.items() if v!=after[k]} == new['changed']
    assert set(new['changed']) == {'src/server/responses_execution_files.cpp',
                                   'src/server/responses_program.cpp'}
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


def review():
    reviewed_test = limit().encode()
    folder = HERE / 'mixed'
    host = read(folder / 'host.json.gz')
    assert read(folder/'device.json') == read(HERE/'device.json') == {k:host[k] for k in ('arch','model')}
    one = 'responses_program_api_video_result_binds_the_next_child'
    two = 'responses_program_api_video_child_result_reaches_program_once'
    assert '[FAIL] ' + one in host['first'] and '[PASS] ' + two in host['first']
    assert '10 tests, 9 passed, 1 failed, 0 skipped' in host['first']
    for step in ['first', 'second']:
        assert '503 input_snapshot_binding_invalid' in host[step]
    assert set(re.findall(r'^\[FAIL\] (\w+)$', host['second'], re.M)) == {one, two}
    assert host['second'].count('413 file_input_capacity_exceeded /output/1:') == 2
    assert 'oversize prepare=200 count=200 freeze=200 restore=400' in host['second']
    assert '400 invalid_program_state input[0]: Program media exceeds working set' in host['second']
    assert '10 tests, 8 passed, 2 failed, 0 skipped' in host['second']
    assert '10 tests, 10 passed, 0 failed, 0 skipped' in host['units']
    assert (folder/'entry.cpp').read_bytes() == (HERE/'entry.cpp').read_bytes()
    expected = re.findall(r'"(responses_\w+)"', (folder/'entry.cpp').read_text())
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', host['units'], re.M)) == sorted(expected)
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
    final = read(HERE/'limit/native.json')['changed']
    assert set(new['changed']) == {'include/q4t/server/responses_program.h',
                                   'src/server/responses_execution_files.cpp',
                                   'src/server/responses_program.cpp'}
    for k in new['changed']:
        actual = final[k][0] if k in final else digest((ROOT/k).read_bytes())
        assert actual == after[k]
        if k.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+k+'.o' in new['objects']
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert new['retained'] == {**old['retained'], 'libq4t_server.a':new['server'],main:new['objects'][main]}
    test = 'tests/server_responses_program_execution_test.cpp'
    for label, pin in [('first', old), ('second', old), ('units', new)]:
        link = read(folder / (label + '-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        assert all(link['linked'][k] == pin['retained'][k] == v for k,v in pin['libraries'].items())
        assert set(link['inputs']) == {test, 'entry.cpp'}
        assert link['inputs']['entry.cpp'] == digest((folder/'entry.cpp').read_bytes())
        raw = {'first': host['intermediate'].encode(), 'second': host['second_test'].encode(),
               'units': reviewed_test}[label]
        assert link['inputs'][test] == digest(raw)
    return host['prior']


def verify():
    prior = review().encode()
    host = read(HERE / 'host.json.gz')
    device = read(HERE / 'device.json')
    assert device == {k: host[k] for k in ('arch', 'model')}
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    failures = {'responses_program_api_video_child_result_reaches_program_once',
                'responses_program_api_video_result_binds_the_next_child'}
    expected = re.findall(r'"(responses_\w+)"', (HERE / 'entry.cpp').read_text())
    assert len(set(expected)) == len(expected) == 10 and failures.issubset(expected)
    first_log = host['first']
    assert '10 tests, 8 passed, 2 failed, 0 skipped' in first_log
    assert sorted(re.findall(r'^\[FAIL\] (\w+)$', first_log, re.M)) == sorted(failures)
    assert first_log.count('400 invalid_request input[0].output[1]: Value is outside the item enum') == 3
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', first_log, re.M)) == sorted(set(expected)-failures)
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', host['units'], re.M)) == sorted(expected)
    assert '10 tests, 10 passed, 0 failed, 0 skipped' in host['units']
    assert not host['audit']['errors'] and host['audit']['mutation_checks'] == 41
    for key, source in host['drivers'].items():
        compile(source, key, 'exec')
    previous = HERE.parent / 'serve-program-input-20261220' / 'program-result'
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
    assert before.keys() == after.keys()
    assert {k:[v,after[k]] for k,v in before.items() if v!=after[k]} == final['changed']
    assert set(final['changed']) == {
        'include/q4t/server/responses_program.h',
        'src/server/responses_execution.cpp','src/server/responses_input.cpp',
        'src/server/responses_program.cpp','src/server/responses_program_execution.cpp'}
    for key in final['changed']:
        follow = read(HERE/'mixed/native.json')['changed']
        actual = follow[key][0] if key in follow else digest((ROOT/key).read_bytes())
        assert actual == after[key]
        if key.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+key+'.o' in final['objects']
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert final['retained'] == {**first['retained'], 'libq4t_server.a': final['server'],
                                 main: final['objects'][main]}
    test = 'tests/server_responses_program_execution_test.cpp'
    first_test = host['first_test'].encode()
    for label, pin in [('first', first), ('units', final)]:
        link = read(HERE / (label + '-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        assert all(link['linked'][k] == pin['retained'][k] == v for k, v in pin['libraries'].items())
        assert set(link['inputs']) == {test, 'entry.cpp'}
        for key, value in link['inputs'].items():
            if label == 'first':
                raw = first_test if key == test else (HERE/'entry.cpp').read_bytes()
            else:
                raw = prior if key == test else (HERE/key).read_bytes()
            assert digest(raw) == value
    extra = read(HERE/'stateless.json.gz')
    compile(extra['driver'], 'extra.py', 'exec')
    assert extra['link']['engine'] == final['engine']
    assert extra['link']['inputs'] == {k:digest(v.encode()) for k,v in extra['tests'].items()}
    assert '400 invalid_program_state input[4]: Program child identity was changed' in extra['log']
    assert '[FAIL] responses_program_api_stateless_video_result_binds_child' in extra['log']
    print('Known failure saved for #920, stateless inline video child')
    print('PASS program video results, count, mixed files, branch identity, reopen and queue, 10/10 Thor including cross-item replay and history limits')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    verify()
