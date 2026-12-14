"""Verify native inputs, negative cases, both interrupted attempts and the completed TLS run."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
import business
import contract
from contract import digest, read, OLD
from replay import replay
from tools.evalscope.nvml_process_query import verify_lease_samples

ISSUED = HERE.parent/'serve-inference-contract-release-20261214'
BASE = HERE.parent/'serve-history-alias-projection-20261214'


def identity(sources):
    return sha256(''.join(f'{k}:{sources[k]}\n' for k in sorted(sources)).encode()).hexdigest()


def sources():
    current = read(HERE/'protocol.json.gz')
    earlier = read(BASE/'protocols.json.gz')
    packages = read(ISSUED/'registration/packages.json')
    legacy = 'src/server/legacy_tools.cpp'
    previous = earlier['candidate']
    planner = read(HERE/'planner.json')
    build = read(HERE/'native-build.json')
    old = read(OLD/'source.json')
    assert digest(OLD/'plan.cpp') == planner['driver'] == old['driver']
    assert planner['production'] == build['candidate']
    assert old['production'] == build['prior']
    assert old['protocol'] == build['prior_protocol'] == identity(previous)
    assert identity(current) == planner['protocol'] == build['protocol']
    assert sha256(gzip.decompress((HERE/'protocol.json.gz').read_bytes())).hexdigest() == planner['sources']
    assert current.keys() == previous.keys() and build['native_inputs'] == len(current) == 1152
    assert all(digest(ROOT/path) == h for path, h in current.items())
    changed = {k: [previous[k], h] for k, h in current.items() if h != previous[k]}
    assert changed == build['changed'] and set(changed) == {legacy}
    assert set(build['recompiled']) == {'legacy_tools.cpp'} | {
        file.name for file in (ROOT/'src/server').glob('*.cpp')
        if '#include "q4t/server/chat_protocol_identity.h"' in file.read_text()}
    assert planner['libraries']['libq4t_server.a'] == build['lib']
    assert old['libraries']['libq4t_server.a'] == build['previous_archive']
    assert planner['libraries'] == {**old['libraries'], 'libq4t_server.a':build['lib']}
    for role in ('primary', 'fallback'):
        assert identity(earlier[role]) == packages[role]['protocol']
        assert earlier[role][legacy] == previous[legacy] != current[legacy]
        assert old['published'][role] != digest(ROOT/'docs/serve-openapi-bundle-v1.json')
    assert 'Missing chat template fixtures' in (HERE/'missing-template.log').read_text()
    assert build['candidate'] in (HERE/'build.log').read_text()
    assert 'warning:' not in (HERE/'build.log').read_text()
    names = []
    for file, n in [('final-tests.log',13), ('extra-tests.log',1)]:
        log = (HERE/file).read_text()
        assert f'{n} tests, {n} passed, 0 failed, 0 skipped' in log
        names.extend(re.findall(r'^\[PASS\] (legacy_\w+)$',log,re.M))
    assert len(names) == len(set(names)) == 14
    assert set(names) == set(re.findall(r'Q4T_TEST\((legacy_\w+)\)', (ROOT/'tests/server_legacy_tools_test.cpp').read_text()))
    return build


def device(build):
    pub = read(ISSUED/'issued.json')['publication']
    prior = read(BASE/'device.json')
    model = 'qwen3.8-flash-next'
    failed = []
    for name in ('first-', 'second-', ''):
        result = read(HERE/(name+'device.json'))
        recorded = read(HERE/(name+'http.json.gz'))
        lease = read(HERE/(name+'lease.json'))
        assert result['engine'] == build['candidate'] != pub['engine']
        assert result['manifest'] == pub['primary'] and result['registered_engine'] == pub['engine']
        assert result['registered_revision'] == pub['publication_revision'] == 782
        assert result['protocol'] == build['protocol'] and result['ports_free'] and result['model_exit'] == 0
        assert result['starts'] == 1 and result['protected_unchanged'] and len(result['protected']) == 13
        assert result['protected'] == prior['protected'] and 0 < result['lease_seconds'] < 600
        assert lease['lease_inherited_by_child'] and lease['compute_backend'] == 'nvml'
        samples = recorded['samples']
        assert not samples[0]['pids'] and not samples[-1]['pids']
        assert {pid for sample in samples for pid in sample['pids']} == {result['pid']}
        assert len(recorded['exchanges']) == 5
        if name:
            assert lease['status'] == 'COMMAND_FAILED' and lease['child_returncode'] == 1
            assert lease['nvml_session']['worker_reaped'] and result['status'] == 'INCOMPLETE'
            reason = 'AttributeError' if name == 'first-' else "KeyError: 'correct'"
            assert reason in (HERE/(name+'failure.log')).read_text()
            data = replay(name,model)
            assert len(data['errors']) == 3 and data['pending'][-1]['role'] == 'function'
            failed.append([e['request_sha256'] for e in recorded['exchanges']])
            continue
        verify_lease_samples(lease,samples)
        assert failed[0] == failed[1]
        assert not set(failed[0]).intersection(e['request_sha256'] for e in recorded['exchanges'])
        assert result['status'] == 'PASS' and len(samples) == 49
        assert tuple(e['name'] for e in recorded['exchanges']) == business.LIVE
        report = replay('',model)
        assert report == result['business'] and report['correct'] and report['answer'] == '2560'
        for version in ('6.34.0','7.47.0'):
            sdk = read(HERE/('sdk-'+version[0]+'.json'))
            assert sdk['version'] == version
            assert sdk['summary'] == dict(json=[business.PATHS[0]], stream=[business.PATHS[0]],
                migrate=report['paths'], answer=report['answer'], both=report['citations'])
    print('PASS 14 native checks, two interrupted drivers preserved, five new TLS requests, '
          'one successful lease, Python and two Node SDK versions. No registration change.')


if __name__ == '__main__':
    contract.verify(read(HERE/'observed.json.gz'))
    device(sources())
