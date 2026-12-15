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
import citations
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
    baseline = read(HERE.parent / 'serve-response-replay-builtins-20261215/thor.json')
    assert old == baseline['change'][api][1] != new and new == digest(ROOT / api)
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
            assert digest(folder / name) == value, name
    lease = data['lease']
    assert lease['status'] == 'COMPLETED' and lease['child_returncode'] == 0
    assert lease['compute_backend'] == 'nvml' and not lease['performance_acceptance']
    inventory = read('inventory.json')
    assert inventory['inventory_current'] and not inventory['errors']


def host():
    runs = read('tests.json')
    failed = {name for name in runs['new.list'] if '_preserves_' not in name}
    assert len(failed) == 8
    for log, selected, count, expected in (
            ('testbase.log', 'new.list', 12, failed),
            ('main.log', 'all.list', 59, set()),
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
    assert len(corpus) == len(before) == 61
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
            allowed = good or report is before
            for mode in ('full', 'include', 'last', 'empty'):
                assert result[mode] == (200 if allowed else 503), (key, mode)
            for mode in ('full_wire', 'include_wire'):
                assert (mode in result) == allowed
                if allowed:
                    assert re.fullmatch('[0-9a-f]{64}', result[mode])
        changes += int(not good and before[key] != after[key])
    assert (len(originals), len(identities), independent, frames, changes) == (18, 16, 8, 1125, 43)
    assert {n for n in originals if after[n]['full_wire'] != after[n]['include_wire']} == {
        'python-initial', 'python-replay', 'python-resume', 'compaction', 'probability'}


def boundaries():
    before = read('citations-before.json')
    after = read('citations-after.json')
    assert before['visible'] == after['visible']
    for name, row, source in citations.pairs():
        for report in (before, after):
            result = report[name]
            assert all(result[k] == v for k, v in source.items())
            assert result['count'] == len(row['events'])
            assert result['get'] == 200 and result['foreign'] == 404
            allowed = name == 'visible' or report is before
            for mode in ('full', 'include', 'last', 'empty'):
                assert result[mode] == (200 if allowed else 503)
            for key in ('full_wire', 'include_wire'):
                assert (key in result) == allowed


def sdk():
    _, cases = fixtures()
    original, supplement = read('testfinal-http.json'), read('supplement-http.json')
    runs = read('fixtures.json')
    assert set(original) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1',
                             'python-3.55.1', 'node-6.34.0', 'node-7.47.0'}
    missing = {name for name, rows in original.items() if rows == {'failure': 1}}
    assert missing == {'python-3.42.1', 'python-3.55.1'} == set(supplement)
    assert 'ConnectionRefusedError' in runs['first_error']
    assert set(runs['sdk_errors']) == {'testfinal-'+n+'-fail.log' for n in missing}
    assert 'NameError' in runs['supplement_error']
    for name, bundle in runs['leases'].items():
        code = int(name != 'citations')
        status = 'COMMAND_FAILED' if code else 'COMPLETED'
        assert bundle['result']['child_returncode'] == code
        assert bundle['result']['compute_backend'] == 'nvml'
        assert bundle['release']['event'] == 'lease_released'
        assert bundle['result']['status'] == bundle['release']['status'] == status
    assert runs['leases']['citations']['result'] == read('thor.json')['lease']
    for name, expected in runs['citations'].items():
        assert digest(HERE / name) == expected
    expected = {name + '/full' for name, case in cases.items() if case['original']}
    expected.update({'audio-replay/tenant', 'audio-replay/suffix', 'summary/suffix'})
    for name, case in cases.items():
        if not case['original']:
            expected.add(name + '/json')
            suffix = name in ('text-delta', 'pcm-missing', 'web-source')
            expected.add(name + ('/suffix' if suffix else '/full'))
    for rows in (original | supplement).values():
        assert set(rows) == expected
        verify(rows, cases)
    extra = read('citations-http.json')
    assert set(extra) == set(original)
    for rows in extra.values():
        assert set(rows) == {'visible/full', 'early/json', 'early/suffix', 'visible/tenant'}
        verify(rows, citations.cases())
    # The first fixture ran out of connections while two clients were reading.
    # Unreported partial reads do not count as validated SDK transactions.
    logs = read('tests.json')
    for label, expected in [('testfinal', (25, 4)), ('supplement', (12, 2)),
                            ('citations', (6, 6))]:
        log = logs[label + '-server.log']
        assert (sum('status=503 error=response_state_invalid' in v for v in log),
                sum('status=404 error=object_not_found' in v for v in log)) == expected


if __name__ == '__main__':
    builds()
    host()
    native()
    boundaries()
    sdk()
    print('Thor 86/86, 18 intact captures, 43 conflicts, UTF-8 boundary pair, 6 SDKs x 26 reads')
