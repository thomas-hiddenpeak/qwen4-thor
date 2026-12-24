"""Offline receipt validation for the native internationalized label checks."""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(name):
    return json.loads((HERE / name).read_bytes())


def host():
    x = read('checks.json')
    assert x['source'] == '4813570c651246aef030bd826ed5106af45ef159'
    table = HERE.parents[2] / 'src/server/schema_idna_data.inc'
    assert hashlib.sha256(table.read_bytes()).hexdigest() == x['data']
    assert x['properties'] == ('points 1114112 counts Counter({0: 979940, '
                               '1: 134145, 2: 27}) diff 0 []')
    assert x['registered'] == dict(revision=796, desired='STOPPED', unchanged=True,
        binary='fb2ae6433a9b6b8cbdcf433fcf7324c938545f81e251fe84e309b98c23b9ed74')
    for key, size, valid, changed, first in [
            ('scalar', 1111936, 132013, 623, 622), ('context', 142323, 11346, 0, 0),
            ('wire', 100000, 13901, 14, 247)]:
        row = x['final'][key]
        assert len(row['sha256']) == 64
        assert row['n'] == size and row['valid'] == valid
        assert row['vs_legacy'] == changed and row['legacy_exception'] == 0
        assert x['original'][key]['vs_python'] == first and row['vs_python'] == 0
    assert x['mixed_case']['vs_python'] == 2366
    assert x['sanitized_timeout'] == 100
    runs = list(x['sanitized'].values())
    assert len(runs) == 12 and sum(r['n'] for r in runs) == 1354259
    assert sum(r['valid'] for r in runs) == 157260 and all(r['vs_python'] == 0 for r in runs)
    assert x['host'][-1] == '51 tests, 51 passed, 0 failed, 0 skipped'
    assert len({s for s in x['host'] if s.startswith('[PASS] ')}) == 51
    assert '[PASS] schema_worker_rejects_proven_empty_required_response_only' in x['host']
    assert '[PASS] schema_grammar_empty_optional_field_and_required_reference' in x['host']
    assert len(set(x['python'])) == 4
    for suite, errors in [('clients-before', 634), ('clients-after', 0), ('node', 0)]:
        cases = [s.split() for s in x['clients'][suite] if ' 872 ' in s]
        assert len(cases) == 4 and all(int(row[3]) == errors for row in cases)
    assert set(x['links']) == {
        f'-- Native {role} direct ELF dependency check passed' for role in ['guardian', 'engine']}
    assert x['no_idn_loader'] and not x['build_python']


def business(run, lease, passed):
    assert lease['released'] and lease['lease_inherited_by_child']
    assert lease['compute_backend'] == 'nvml' and not lease['performance_acceptance']
    assert lease['status'] == ('COMPLETED' if passed else 'COMMAND_FAILED')
    assert lease['child_returncode'] == (0 if passed else 1)
    worker = lease['nvml_session']
    assert worker['status'] == 'OK' and worker['worker_reaped'] and not worker['worker_returncode']
    assert worker['queries'] == worker['completed_queries'] > 0
    assert run['service_pass'] == passed and run['exit_code'] == 0
    assert run['state'] == run['desired'] == 'STOPPED'
    assert run['stop_durable'] and run['cleanup_confirmed']
    assert run['roles_exited'] and run['port_closed']
    assert run['generations'] == dict(controller=1, model=1)
    assert run['quota'] == dict(charged_bytes=0, live_bytes=0, pending_bytes=0, unknown_bytes=0)
    startup = run['reservation']
    assert startup['status'] == 'PASS'
    assert startup['allocated'] == startup['freed'] == startup['consumed'] > 0
    codes = {r['name']: r['code'] for r in run['requests']}
    expected = dict(ready=200, config=200, cjk=200, email=200, invalid=400 if passed else 502)
    if passed:
        expected['plain'] = 200
    assert codes == expected
    for row in run['answers']:
        assert row['finish'] == 'stop' and row['tokens'] > 0
    assert len(run['answers']) == 2 + int(passed)
    assert [json.loads(a['text']) for a in run['answers'][:2]] == [
        {'value': 'xn--8g0n.example'}, {'value': 'a@xn--bcher-kva.example'}]
    good = ['grammar_compile', 'prefill', 'decode']
    assert run['stages']['0'] == run['stages']['1'] == good
    assert run['stages']['2'] == (['grammar_compile'] if passed else good)


def reader_package():
    proof = read('readback.json')
    previous = HERE.parent / 'serve-response-local-target-reader-20261223'
    old = json.loads((previous / 'readback.json').read_bytes())
    assert proof['previous_archive_sha256'] == old['final_archive_sha256']
    assert proof['final_archive_sha256'] != proof['previous_archive_sha256']
    assert proof['installed'] is False and proof['cross_archive_rejections'] == 2
    assert proof['files'].keys() == old['files'].keys()
    assert len(proof['files']) == 8
    changed = sorted(p for p, h in proof['files'].items() if old['files'][p] != h)
    assert changed == proof['changed'] == ['tools/examples/chat_client.py',
                                          'tools/serve_responses/stream_client.py']
    clients = read('checks.json')['clients']
    assert proof['python'] == clients['clients-after']
    assert proof['node'] == clients['node']


if __name__ == '__main__':
    host()
    reader_package()
    initial = read('first.json')
    after = read('business.json')
    before = initial['business']
    business(before, initial['lease'], False)
    business(after, read('lease.json'), True)
    assert before['binary'] != after['binary']
    assert before['answers'] == after['answers'][:2]
    for name in ['cjk', 'email', 'invalid']:
        assert before['input_sha256'][name] == after['input_sha256'][name]
    assert before['error']['code'] == 'structured_output_incomplete'
    assert after['error']['code'] == 'constraint_compile_failed'
    assert after['error']['type'] == 'invalid_request_error'
    assert after['answers'][2]['text'] == '42'
    print('PASS native IDNA data, parity, client checks, grammar rejection and Thor cleanup')
