"""Offline check of the writer and native read evidence. No model or sockets."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
PRIOR = HERE.parent / 'serve-response-replay-integrity-20261215'
sys.path.insert(0, str(HERE))
from check import records
from prepare import fixtures
from http_check import verify


def read(name):
    return json.loads((HERE / name).read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def builds():
    data = read('thor.json')
    assert data['arch'] == 'aarch64' and 'Thor' in data['model']
    assert not any(data[k] for k in ('models_started', 'device_publications', 'external_calls'))
    previous = read(PRIOR / 'thor.json')
    assert data['registered_revision'] == previous['registered_revision'] == 788
    assert data['registered'] == previous['registered']
    api = 'src/server/responses_api.cpp'
    old, new = data['change'][api]
    assert old == previous['change'][api][1] != new and new == digest(ROOT / api)
    assert all(v['api_sha256'] not in (old, new) for v in data['registered'].values())
    assert data['seed'] == previous['builds']['seed']['program']
    reference = previous['builds']['fixed']
    assert set(data['builds']) == {'before', 'after', 'testbase', 'testfinal', 'extended'}
    for key, result in data['builds'].items():
        for field in ('production', 'sources', 'protocol', 'inputs', 'changed', 'libraries'):
            assert result[field] == reference[field], (key, field)
        current = new if key in ('after', 'testfinal', 'extended') else old
        units = result['tests']
        assert units['responses_api.cpp'] == current
        for name, value in units.items():
            if name == 'responses_api.cpp':
                continue
            folder = (HERE if name == 'driver.cpp' else PRIOR if name == 'entry.cpp'
                      else ROOT / 'tests' if name.endswith('_test.cpp') else ROOT / 'src/server')
            if key == 'testbase' and name == 'server_responses_api_test.cpp':
                # Reconstruct the exact writer fixture before clang-format.
                current = '  for (auto fragment :\n       {R"({"stdout":"A","stderr":"C"})", R"({"stdout":"B"})"}) {\n'
                original = '  for (auto fragment : {R"({"stdout":"A","stderr":"C"})",\n                        R"({"stdout":"B"})"}) {\n'
                assert current.split() == original.split()
                text = (folder / name).read_text()
                assert text.count(current) == 1
                assert sha256(text.replace(current, original).encode()).hexdigest() == value
                continue
            assert digest(folder / name) == value, name
    lease = data['lease']
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and not lease['performance_acceptance']
    inventory = read('inventory.json')
    assert inventory['inventory_current'] and not inventory['errors']


def host():
    runs = read('tests.json')
    failed = {'responses_replay_' + name for name in (
        'managed_function_pairs_are_atomic', 'checks_mcp_approval_link',
        'checks_mcp_arguments_before_receipt', 'cannot_swap_code_interpreter_container',
        'cannot_swap_interpreter_code', 'cannot_switch_command_index',
        'checks_shell_output_channels')}
    for log, selected, count, expected in (
            ('testbase.log', 'new.list', 11, failed),
            ('main.log', 'all.list', 47, set()),
            ('combination.log', 'more.list', 27, set())):
        observed = [m.groups() for line in runs[log]
                    if (m := re.fullmatch(r'\[(PASS|FAIL)\] (\w+)', line))]
        assert len(observed) == len(set(runs[selected])) == count
        assert {name for state, name in observed} == set(runs[selected])
        assert {name for state, name in observed if state == 'FAIL'} == expected
        assert runs[log][-1] == (f'{count} tests, {count - len(expected)} passed, '
                                f'{len(expected)} failed, 0 skipped')
    assert set(runs['new.list']) <= set(runs['all.list'])
    assert not set(runs['all.list']).intersection(runs['more.list'])


def native():
    before, after = read('before.json'), read('after.json')
    originals = set()
    identities = set()
    independent = changes = frames = 0
    corpus = list(records())
    assert {k for k, *_ in corpus} == before.keys() == after.keys()
    assert len(corpus) == len(before) == 47
    for key, row, source in corpus:
        good = 'original' in source
        if good:
            originals.add(key)
            identities.add(source['original'])
            independent += source['resource'] != 'terminal'
            frames += len(row['events'])
            assert before[key] == after[key], key
        else:
            assert source['source'] in originals
        for report in (before, after):
            result = report[key]
            assert all(result[k] == v for k, v in source.items())
            assert result['count'] == len(row['events'])
            assert result['get'] == 200 and result['foreign'] == 404
            allowed = good or (report is before and key != 'python-hidden')
            for mode in ('full', 'include', 'last', 'empty'):
                assert result[mode] == (200 if allowed else 503), (key, mode)
            for mode in ('full_wire', 'include_wire'):
                assert (mode in result) == allowed
                if allowed:
                    assert re.fullmatch('[0-9a-f]{64}', result[mode])
        changes += int(not good and before[key] != after[key])
    assert (len(originals), len(identities), independent, frames, changes) == (18, 16, 8, 1125, 28)
    assert {n for n in originals if after[n]['full_wire'] != after[n]['include_wire']} == {
        'python-initial', 'python-replay', 'python-resume', 'compaction', 'probability'}


def sdk():
    _, cases = fixtures()
    results = read('testfinal-http.json')
    assert set(results) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                            'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    expected = {name + '/full' for name, case in cases.items() if case['original']}
    expected.update({'mcp-native-tunnel/tenant', 'mcp-native-tunnel/suffix', 'shell-replay/suffix'})
    for name in ('mcp-arguments', 'python-code', 'shell-result'):
        expected.add(name + '/json')
        expected.add(name + ('/suffix' if name == 'python-code' else '/full'))
    for rows in results.values():
        assert set(rows) == expected
        verify(rows, cases)
    log = read('tests.json')['testfinal-server.log']
    assert sum('status=503 error=response_state_invalid' in line for line in log) == 18
    assert sum('status=404 error=object_not_found' in line for line in log) == 6


if __name__ == '__main__':
    builds()
    host()
    native()
    sdk()
    print('Thor 74/74, 18 original captures, 29 rejected conflicts, 6 SDKs x 15 reads')
