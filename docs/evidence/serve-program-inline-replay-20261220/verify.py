"""Verify the Thor program inline replay and original rejection at the reviewed commit."""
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


def size():
    parent = HERE / 'review'
    folder = HERE / 'size'
    host = read(folder / 'host.json.gz')
    assert read(folder/'device.json') == read(HERE/'device.json') == {k:host[k] for k in ('arch','model')}
    assert '131073 prepare=200 count=200 run=200 published=1' in host['first']
    assert '[FAIL] responses_program_api_stateless_video_result_binds_child' in host['first']
    assert '13 tests, 12 passed, 1 failed, 0 skipped' in host['first']
    assert (folder/'entry.cpp').read_bytes() == (parent/'entry.cpp').read_bytes()
    expected = re.findall(r'"(responses_\w+)"', (folder/'entry.cpp').read_text())
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', host['units'], re.M)) == sorted(expected)
    assert '13 tests, 13 passed, 0 failed, 0 skipped' in host['units']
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
    assert set(new['changed']) == {'src/server/program_vm.h', 'src/server/program_vm.cpp',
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


def review(main_base):
    tested = size().encode()
    last = read(HERE/'size/native.json')['changed']
    folder = HERE / 'review'
    host = read(folder / 'host.json.gz')
    assert read(folder/'device.json') == read(HERE/'device.json') == {k:host[k] for k in ('arch','model')}
    expected = re.findall(r'"(responses_\w+)"', (folder/'entry.cpp').read_text())
    assert len(set(expected)) == len(expected) == 13
    assert 'mixed png 200 200' in host['base'] and 'mixed webm 400 400' in host['base']
    assert 'budget over=0 200 200' in host['base'] and 'budget over=1 400 400' in host['base']
    assert '2 tests, 1 passed, 1 failed, 0 skipped' in host['base']
    assert 'mixed png 400 400' in host['first'] and 'mixed webm 400 400' in host['first']
    assert 'budget over=0 400 400' in host['first'] and 'catch replay 200 published=1' in host['first']
    assert '13 tests, 10 passed, 3 failed, 0 skipped' in host['first']
    assert '13 tests, 12 passed, 1 failed, 0 skipped' in host['parts']
    assert '(video ? "3/true" : "1/true")' in host['parts']
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', host['units'], re.M)) == sorted(expected)
    assert '13 tests, 13 passed, 0 failed, 0 skipped' in host['units']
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
    assert set(new['changed']) == {
        'include/q4t/server/file_expansion.h', 'include/q4t/server/responses_program.h',
        'src/server/file_expansion.cpp', 'src/server/program_vm.cpp',
        'src/server/responses_execution.cpp', 'src/server/responses_program.cpp'}
    for k in new['changed']:
        actual = last[k][0] if k in last else digest((ROOT/k).read_bytes())
        assert actual == after[k]
        if k.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+k+'.o' in new['objects']
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert new['retained'] == {**old['retained'], 'libq4t_server.a':new['server'],main:new['objects'][main]}
    test = 'tests/server_responses_program_execution_test.cpp'
    for label, pin in [('base', main_base), ('first', old), ('parts', new), ('units', new)]:
        link = read(folder / (label + '-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        assert all(link['linked'][k] == pin['retained'][k] == v for k,v in pin['libraries'].items())
        entry = 'main-entry.cpp' if label == 'base' else 'entry.cpp'
        assert set(link['inputs']) == {test, entry}
        assert link['inputs'][entry] == digest((folder/entry).read_bytes())
        raw = host['intermediate'].encode() if label != 'units' else tested
        if label == 'parts':
            raw = host['parts_test'].encode()
        assert link['inputs'][test] == digest(raw)
    return host['prior']


def verify():
    host = read(HERE / 'host.json.gz')
    device = read(HERE / 'device.json')
    assert device == {k: host[k] for k in ('arch', 'model')}
    assert device['arch'] == 'aarch64' and 'Thor' in device['model']
    failure = 'responses_program_api_stateless_video_result_binds_child'
    expected = re.findall(r'"(responses_\w+)"', (HERE / 'entry.cpp').read_text())
    assert len(set(expected)) == len(expected) == 11 and failure in expected
    # First harness mistake retained for comparison. The count route
    # does not accept the create-only store flag.
    assert '400 invalid_request store: unsupported field: store' in host['count_store']
    assert host['first'].count('400 invalid_program_state input[4]: Program child identity was changed') == 2
    assert 'CHECK failed: rejected(changed, 400,' in host['arguments']
    for stage in ['first', 'count_store', 'arguments']:
        assert '11 tests, 10 passed, 1 failed, 0 skipped' in host[stage]
        assert re.findall(r'^\[FAIL\] (\w+)$', host[stage], re.M) == [failure]
    assert sorted(re.findall(r'^\[PASS\] (\w+)$', host['units'], re.M)) == sorted(expected)
    assert '11 tests, 11 passed, 0 failed, 0 skipped' in host['units']
    assert not host['audit']['errors'] and host['audit']['mutation_checks'] == 41
    for key, source in host['drivers'].items():
        compile(source, key, 'exec')
    previous = HERE.parent / 'serve-program-child-video-20261220' / 'limit'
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
        'include/q4t/server/file_expansion.h', 'include/q4t/server/file_source.h',
        'include/q4t/server/responses_program.h', 'src/server/file_expansion.cpp',
        'src/server/file_source.cpp', 'src/server/responses_execution.cpp',
        'src/server/responses_program.cpp'}
    prior = review(first).encode()
    updated = read(HERE/'review/native.json')['changed']
    for key in final['changed']:
        actual = updated[key][0] if key in updated else digest((ROOT/key).read_bytes())
        assert actual == after[key]
        if key.endswith('.cpp'):
            assert 'CMakeFiles/q4t_server.dir/'+key+'.o' in final['objects']
    main = 'CMakeFiles/q4t.dir/src/main.cpp.o'
    assert final['retained'] == {**first['retained'], 'libq4t_server.a': final['server'],
                                 main: final['objects'][main]}
    test = 'tests/server_responses_program_execution_test.cpp'
    for label, pin in [('count-store', first), ('first', first), ('arguments', final), ('units', final)]:
        link = read(HERE / (label + '-link.json'))
        assert (link['manifest'], link['engine']) == (pin['source_manifest'], pin['engine'])
        assert all(link['linked'][k] == pin['retained'][k] == v for k, v in pin['libraries'].items())
        assert set(link['inputs']) == {test, 'entry.cpp'}
        for key, value in link['inputs'].items():
            if label != 'units' and key == test:
                raw = host[label.replace('-', '_') + '_test'].encode()
            else:
                raw = prior if key == test else (HERE/key).read_bytes()
            assert digest(raw) == value
    print('PASS stateless program result, inline files, count, generation, rejection and stored controls, 11/11 and 13/13 Thor with new uploads, joint limits and caught mismatch including 128 KiB boundary')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    verify()
