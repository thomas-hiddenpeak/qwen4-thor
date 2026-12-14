"""Verify native history equivalence, client projection and the task source upgrade."""
from hashlib import sha256
import gzip
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from variants import requests, histories, fixtures, combined
from compare import digest, encode, read
from tools.project_tasks import engine, migration, store

OLD = HERE.parent/'serve-legacy-strict-20261214'
ROLE = HERE.parent/'serve-inference-contract-release-20261214/registration'


def identity():
    before = read(OLD/'protocol.json.gz')
    now = read(HERE/'protocol.json.gz')
    plan = read(HERE/'planner.json')
    build = read(HERE/'native-build.json')
    assert set(before) == set(now) and len(now) == build['native_inputs'] == 1152
    assert build['changed'] == {k:[before[k],v] for k,v in now.items() if v != before[k]}
    assert list(build['changed']) == ['src/server/legacy_tools.cpp']
    assert all(digest(ROOT/k) == v for k,v in now.items())
    assert plan['driver'] == digest(HERE/'canonical.cpp')
    assert plan['production'] == build['candidate']
    assert build['prior'] == read(OLD/'planner.json')['production']
    assert build['previous_archive'] == read(OLD/'native-build.json')['lib']
    assert plan['libraries']['libq4t_server.a'] == build['lib']
    assert sha256(gzip.decompress((HERE/'protocol.json.gz').read_bytes())).hexdigest() == plan['sources']
    text = ''.join(f'{k}:{now[k]}\n' for k in sorted(now))
    assert sha256(text.encode()).hexdigest() == plan['protocol'] == build['protocol']
    assert set(build['recompiled']) == {'legacy_tools.cpp'} | {
        p.name for p in (ROOT/'src/server').glob('*.cpp')
        if '#include "q4t/server/chat_protocol_identity.h"' in p.read_text()}
    tests = (HERE/'final-tests.log').read_text()
    assert '[PASS] legacy_tools_empty_modern_history_matches_omitted_calls' in tests
    assert '15 tests, 15 passed, 0 failed, 0 skipped' in tests


def contracts():
    rows = read(HERE/'observed.json.gz')
    old = read(HERE/'previous.json.gz')
    cases = combined()
    assert rows.keys() == cases.keys() and len(rows) == 158
    assert {k:v['request'] for k,v in old.items()} == histories()
    assert sum(r['reused'] for r in old.values()) == 14
    assert len(requests()) == 112 and sum(old[k]['official'] for k in requests()) == 72
    for k in requests():
        assert old[k]['native'] == old[k.split('/')[0]+'/()']['native']
        assert old[k]['schema'] and old[k]['bundle'] and 'error' not in old[k]['native']
    semantic = {'legacy-history-missing':'messages[0].function_call',
                'legacy-history-orphan':'messages[0].role',
                'legacy-history-wrong-name':'messages[1].name',
                'legacy/wrong-name':'messages[2].name'}
    assert sum(v['reused'] for v in rows.values()) == 116
    assert sum('error' not in v['native'] for v in rows.values()) == 128
    for k,row in rows.items():
        n = row['native']
        valid = 'error' not in n
        body = cases[k]
        assert row['reused'] == (k in old and not any(
            m.get('function_call') is not None for m in body['messages']))
        schema = row['schemas']
        for check in ['chat','vision','bundle','preflight','profile']:
            assert schema[check] is (valid or k in semantic), (k, check)
        if k in semantic:
            assert n['error']['param'] == semantic[k]
        if k in old:
            prior = old[k]['native']
            if k == 'legacy/empty':
                assert old[k]['official'] and not old[k]['schema'] and not old[k]['bundle']
                assert prior['error']['param'] == 'messages[1].tool_calls'
                assert not schema['primary'] and not schema['fallback']
                assert n == rows['legacy/()']['native']
            elif k == 'legacy/wrong-result':
                assert n['error']['param'] == 'messages[2].content'
            elif k != 'legacy/wrong-name':
                assert {p:v for p,v in n.items() if p!='normalized'} == prior, k
        if not valid:
            assert n['error']['code'] == 'invalid_request'
    for k, spec in fixtures().items():
        assert spec['expected'] == ('error' not in rows[k]['native']), k
        if spec['shape_expected'] is not None:
            assert spec['shape_expected'] == rows[k]['schemas']['chat'], k
    for name in ['function','custom','invalid','string','zero','child']:
        assert rows['legacy/'+name]['native']['error']['param'] == 'messages[1].tool_calls'
    for name in ['answer','migrate','both']:
        ref = rows['real/'+name]
        changed = rows['real/'+name+'-empty']
        assert changed['previous_native']['error']['param'] == 'messages[1].tool_calls'
        assert not changed['schemas']['primary'] and not changed['schemas']['fallback']
        assert ref['schemas']['primary'] == ref['schemas']['fallback'] == (name != 'answer')
        assert ref['native'] == changed['native']
        assert {k:v for k,v in ref['native'].items() if k!='normalized'} == ref['previous_native']
        msgs = ref['native']['normalized']['messages']
        assert len(msgs[1]['tool_calls']) == 1
        assert msgs[1]['tool_calls'][0]['id'] == msgs[2]['tool_call_id'] == 'q4t_legacy_1'
    print('PASS 112 nested omission/null cases, 158 total, 42 affected native plans, 3 business histories')


def clients():
    data = read(HERE/'clients.json.gz')
    released = read(ROLE/'packaged-readers.json')['clients']
    all_cases = combined()
    for mode, path in [('py','tools/examples/chat_client.py'), ('js','tools/examples/js/chat_client.mjs')]:
        prev = data['primary-'+mode]
        assert prev == data['fallback-'+mode] and prev['reader'] == released[path]
        before = prev['projection']
        after = data['current-'+mode]
        assert after['reader'] == digest(ROOT/path)
        assert before.keys() == after['projection'].keys() and len(before) == 14
        changes = set()
        for key, messages in before.items():
            assert messages == all_cases[key]['messages']
            recorded = after['projection'][key]
            if messages != recorded:
                changes.add(key)
                changed = json.loads(encode(messages))
                assert changed[1]['function_call'] and changed[1].pop('tool_calls') == []
                assert recorded == changed
        assert changes == {'legacy/empty','real/answer-empty','real/migrate-empty','real/both-empty'}
        if mode == 'py':
            raw = subprocess.check_output([sys.executable, '-IB', HERE/'project.py', ROOT/'tools/examples'],
                                          input=encode(before).encode(), timeout=20)
            assert json.loads(raw) == after
    assert 'pass 1' in (HERE/'node6.log').read_text()
    assert (HERE/'client.log').read_text().strip().endswith('OK')
    print('PASS 14 history projections with Python and Node readers')


def tasks():
    device = read(HERE/'thor.json')
    assert device['gpu_starts'] == device['candidate_http_tests'] == 0
    prior, = [r for r in read(ROOT/migration.REGISTRY)['releases'] if r.get('source_commit') == device['prior']]
    upgrade = read(HERE/'upgrade.json')
    assert prior['archive_sha256'] == upgrade['archive_sha256'] == digest(HERE/'source-history.tar.gz')
    assert prior['evidence'] == str((HERE/'source-history.tar.gz').relative_to(ROOT))
    assert upgrade['commit'] == device['prior']
    assert store.digest(prior['runtime_sources']) == upgrade['source_digest']
    assert upgrade['source_digest'] == read(HERE.parent/'serve-chat-choice-recovery-20261214/upgrade.json')['reader_digest']
    now = engine.sources()
    assert store.digest(now) == upgrade['reader_digest']
    assert sorted(k for k in now if prior['runtime_sources'][k]!=now[k]) == upgrade['affected'] == [
        'tools/examples/chat_client.py', 'tools/examples/tool_recovery.py', migration.REGISTRY]
    check = upgrade['checked']
    assert check['verified_snapshot'] and check['altered_source'] == 'runtime_unsupported'
    assert check['repeated_tool_reads'] == 0 and check['explicit_known_result_model_calls'] == 1
    assert {v['before'] for v in check['tasks'].values()} == {
        'COMPLETED', 'TOOLS_PENDING', 'REQUEST_UNKNOWN', 'TOOL_UNKNOWN'}
    assert all(v['before'] == v['after'] for v in check['tasks'].values())
    print('PASS four explicit historical source upgrades on Thor')


if __name__ == '__main__':
    identity()
    contracts()
    clients()
    tasks()
