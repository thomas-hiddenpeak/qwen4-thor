"""Verify retained Thor results against the earlier real SSEs without model or HTTP."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
from http_check import verify
from prepare import fixtures


def read(name):
    return json.loads((HERE / name).read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def builds():
    data = read('thor.json')
    assert data['arch'] == 'aarch64' and 'Thor' in data['model']
    assert not any(data[k] for k in ('models_started', 'device_publications', 'external_calls'))
    issued = read('../serve-guardian-readers-20261215/issued.json')['publication']
    assert data['registered_revision'] == issued['publication_revision'] == 788
    packages = read('../serve-guardian-readers-20261215/registration/packages.json')
    api = 'src/server/responses_api.cpp'
    old, new = data['change'][api]
    assert old != new and new == digest(ROOT / api)
    for role, entry in data['registered'].items():
        assert entry['engine'] == packages[role]['binary']
        assert entry['manifest'] == issued[role] and entry['api_sha256'] == old
    assert set(data['registered']) == {'primary', 'fallback'}
    lib = read('../serve-chat-media-planning-20261215/builds.json')['pdf']['libraries']
    compiled = data['builds']
    assert set(compiled) == {'baseline', 'fixed', 'extended', 'seed'}
    for label, meta in compiled.items():
        assert meta['libraries'] == lib and len(lib) == 14
        assert meta['production'] == issued['engine'] and meta['inputs'] == 1152
        assert meta['sources'] == data['registered']['primary']['source_manifest_sha256']
        assert meta['changed'] == [api]
        units = meta['tests']
        assert ('responses_api.cpp' in units) == (label in ('fixed', 'extended'))
        for name, value in units.items():
            directory = (HERE if name in ('entry.cpp', 'seed.cpp') else
                         ROOT / 'tests' if name.endswith('_test.cpp') else ROOT / 'src/server')
            assert digest(directory / name) == value, name
    assert data['initial_candidate']['tests']['responses_api.cpp'] != new
    assert len(data['leases']) == 2
    for record in data['leases']:
        assert record['status'] == 'COMPLETED' and record['child_returncode'] == 0
        assert record['compute_backend'] == 'nvml' and not record['performance_acceptance']
    inventory = read('inventory.json')
    assert inventory['inventory_current'] and not inventory['errors']


def host():
    runs = read('tests.json')

    def check(log, selected, failures):
        observed = {m[2]: m[1] for line in runs[log]
                    if (m := re.fullmatch(r'\[(PASS|FAIL)\] (\w+)', line))}
        names = set(runs[selected])
        assert set(observed) == names and len(names) == len(runs[selected])
        assert {key for key, result in observed.items() if result == 'FAIL'} == failures
        assert runs[log][-1] == (f'{len(names)} tests, {len(names) - len(failures)} passed, '
                                 f'{len(failures)} failed, 0 skipped')
        return names

    exceptions = {'responses_replay_preserves_reordered_terminal_object'}
    before = check('partial/baseline-final.log', 'partial/negative',
                   set(runs['partial/negative']) - exceptions)
    more = set(runs['baseline-extra.list'])
    check('progress.log', 'baseline-extra.list', more)
    check('baseline-final.log', 'baseline-extra.list', more)
    plain = check('fixed-final.log', 'final.list', set())
    traced = check('extended-final.log', 'more.list', set())
    assert len(before | more) == 12 and (before | more) <= plain
    assert len(plain) == 36 and len(traced) == 27 and plain.isdisjoint(traced)


def sdk():
    observations = read('readback.json')
    inputs, sources = fixtures(ROOT)
    assert sources == observations['source'] and len(sources) == 7
    cases = observations['cases']
    assert set(cases) == set(inputs) and len(cases) == 10
    for name, row in inputs.items():
        result, events = row['response'], row['events']
        assert cases[name] == dict(id=result['id'], count=len(events),
                                   kinds=[o['type'] for o in result['output']],
                                   status=result['status'], original=name in sources)
    before, after = read('baseline-http.json'), read('fixed-http.json')
    assert list(before) == ['python-3.55.1']
    assert after == observations['initial_fixed']
    assert set(after) == {'node-6.34.0', 'node-7.47.0', 'python-2.8.1',
                          'python-2.33.0', 'python-3.42.1', 'python-3.55.1'}
    original = before['python-3.55.1']
    verify(original, cases, False)
    for rows in after.values():
        verify(rows, cases, True)
        assert {name for name in original if original[name] != rows[name]} == {
            'argument-change/full', 'item-change/full', 'foreign-progress/suffix'}
        assert sum(r[0] == 200 for r in rows.values()) == 12
        assert rows['namespace-function/tenant'] == [404, 'object_not_found', None]
    for label, denied, invalid in [('baseline', 1, 0), ('fixed', 6, 18)]:
        logs = observations[label + '_server']
        assert sum('status=503 error=response_state_invalid' in s for s in logs) == invalid
        assert sum('status=404 error=object_not_found' in s for s in logs) == denied


if __name__ == '__main__':
    builds()
    host()
    sdk()
    print('Verified 11 prior failures, 63 Thor checks and 16 + 96 loopback SDK requests')
