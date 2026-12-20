"""Verify raw Thor planning/storage outcomes and exact client decisions offline."""
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cases import examples, ROOT

PARENT = HERE.parent/'serve-container-expiry-20261220'
PRIOR = HERE.parent/'serve-reference-message-lookup-20261220'
VERSIONS = {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
            'node-6.34.0', 'node-7.47.0'}
ABOVE = {'above', 'long-above'}
BAD_MEDIA = {'raw-webp', 'raw-webp-object', 'near-under', 'under-plus'}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def unpack(name, directory=HERE):
    return gzip.decompress((directory/(name+'.json.gz')).read_bytes())


def builds():
    before = json.loads(unpack('native', PARENT))
    after = json.loads(unpack('native'))
    for key in ('engine', 'server', 'protocol'):
        assert before[key] == after['prior' if key == 'engine' else 'prior_'+key] != after[key]
    source = 'src/server/media_admission.cpp'
    assert set(after['changed']) == {source}
    old, new = after['changed'][source]
    raw = unpack('sources')
    assert sha256(raw).hexdigest() == after['source_manifest']
    assert len(json.loads(raw)) == after['sources'] == before['sources'] == 1157
    assert digest(ROOT/source) == new == json.loads(raw)[source] != old
    assert raw.replace(new.encode(), old.encode()) == unpack('sources', PARENT)
    assert len(after['objects']) == 9
    assert 'CMakeFiles/q4t_server.dir/'+source+'.o' in after['objects']
    main, server = 'CMakeFiles/q4t.dir/src/main.cpp.o', 'libq4t_server.a'
    assert after['retained'] == before['retained'] | {
        main: after['objects'][main], server: after['server']}
    paths = {'entry.cpp': HERE.parent/'serve-file-recovery-20261217/entry.cpp',
             'probe.cpp': HERE.parent/'serve-chat-video-contract-20261216/probe.cpp',
             'history.cpp': HERE/'history.cpp'}
    inputs = {name: digest(path) for name, path in paths.items()}
    binaries = set()
    for tag in ('before', 'original', 'after', 'host', 'units'):
        build = before if tag in ('before', 'original') else after
        log = load(HERE/(tag+'-link.json'))
        assert (log['manifest'], log['engine']) == (build['source_manifest'], build['engine'])
        assert len(log['linked']) == 14 and log['linked'][server] == build['server']
        assert all(build['retained'][k] == v for k, v in log['linked'].items())
        if tag == 'units':
            assert {'tests/server_media_admission_test.cpp',
                    'tests/server_video_detail_test.cpp', 'entry.cpp'} <= log['inputs'].keys()
        else:
            expected = 'history.cpp' if tag in ('host', 'original') else 'probe.cpp'
            assert log['inputs'] == {expected: inputs[expected]}
        for name, value in log['inputs'].items():
            assert digest(paths.get(name, ROOT/name)) == value
        binaries.add(log['binary'])
    assert len(binaries) == 5
    tests = (HERE/'required.txt').read_text().splitlines()
    assert len(tests) == len(set(tests)) == 21
    assert 'media_video_timestamps_check_original_upper_bound' in tests
    assert (HERE/'results.txt').read_text().splitlines() == [
        *('[PASS] '+test for test in tests), '21 tests, 21 passed, 0 failed, 0 skipped']


def native(cases, valid):
    log = json.loads(unpack('device'))
    host = load(HERE/'host.json')
    assert host['arch'] == 'aarch64' and 'Thor' in host['model']
    assert host.items() <= log.items()
    for tag in ('old', 'new'):
        saved = valid | ABOVE if tag == 'old' else valid
        data = log[tag]
        assert data['store'].keys() == cases.keys()
        assert data['planning'].keys() == {k for k in cases if not k.startswith('still-')}
        assert data['read'] == {k: data['store'][k] for k in saved}
        for name, row in cases.items():
            actual = json.loads(data['store'][name], parse_float=Decimal)
            if name in saved:
                expected = json.loads(row['page'], parse_float=Decimal)
                expected['data'][0]['name'] = None
                assert actual == expected, (tag, name)
            else:
                assert actual['error'] and actual['param'].startswith('messages[0].content[0]')
                bad_time = {'under-plus', 'under-minus', 'near-under', 'round-dup'} | ABOVE
                if name in bad_time:
                    index = 1 if name in ABOVE | {'round-dup'} else 0
                    assert actual['param'].endswith(f'.video_timestamps[{index}]')
                if name in ('raw-webp', 'raw-webp-object', 'uri-webp', 'uri-webp-object'):
                    index = 0 if name.endswith('object') else 1
                    assert actual['param'].endswith(f'.video_frames[{index}]')
            if name in data['planning']:
                prepared = json.loads(data['planning'][name])
                if name in saved:
                    assert prepared == {'media': 1}
                else:
                    assert prepared['error']['param'] == actual['param']
    for key in cases.keys() - ABOVE:
        assert log['old']['store'][key] == log['new']['store'][key]


def readers(cases, valid):
    old, new = (load(stage/'readback.json') for stage in (PRIOR, HERE))
    assert old['final_archive_sha256'] == new['previous_archive_sha256'] != new['final_archive_sha256']
    assert len(new['files']) == 8 and old['files'].keys() == new['files'].keys()
    assert sorted(k for k in old['files'] if old['files'][k] != new['files'][k]) == new['changed'] == [
        'tools/examples/chat_client.py', 'tools/examples/js/chat_client.mjs']
    for key, value in new['files'].items():
        assert digest(ROOT/key) == value
    log = json.loads(unpack('results'))
    for tag in ('old', 'new'):
        result = log[tag]
        assert result.keys() == VERSIONS | {'contracts', 'validator'}
        assert result['validator'] == (
            'f908ce7521346f9eaae2c7e5a59d81d35bb5b563ce3a7350b5ca977b823edef9' if tag == 'old'
            else digest(ROOT/'tools/serve_protocol/check_contract.py'))
        assert result['contracts'].keys() == {'chat', 'preflight', 'vision', 'stored', 'python'}
        allowed = valid | BAD_MEDIA if tag == 'old' else valid
        for table in result['contracts'].values():
            assert table == {k: k in allowed for k in cases}
        for name in VERSIONS:
            sdk = result[name]
            expected = allowed
            if tag == 'old' and name.startswith('node-'):
                expected = allowed | ABOVE | {'under-minus'}
            assert sdk['gets'] == len(cases) and name.endswith('-'+sdk['version'])
            assert sdk['accepted'] == {k: k in expected for k in cases}


if __name__ == '__main__':
    cases = examples()
    valid = {k for k, v in cases.items() if v['valid']}
    assert len(cases) == 56 and len(valid) == 27
    builds()
    native(cases, valid)
    readers(cases, valid)
    print('Chat media: 56 cases, 21 native tests, 29 old and 27 new pages reopened, 672 SDK reads')
