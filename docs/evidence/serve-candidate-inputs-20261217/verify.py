"""Check the frozen CPU planner, route decisions and in-memory SDK exchanges."""
from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
from matrix import fixtures
from sdk import check as check_sdk, requests
from wire import aliases, bind, compare
from tools.serve_protocol import cases

CHAT = set("""prediction-empty prediction-text prediction-parts prediction-one-empty prediction-null
    prediction-legacy-limit prediction-notools ordinary-parts ordinary-null bias-null bias-empty bias-range
    bias-leading bias-max bias-long choice-default choice-same-different choice-mixed choice-named choice-subset
    choice-subset-empty choice-subset-ignored choice-unicode-auto choice-unicode-none choice-unicode-ignored
    choice-max-name choice-long-advisory choice-long-disabled choice-disabled choice-auto selection-legacy-good
    selection-legacy-null selection-modern-null selection-advisory""".split())
COMPLETION = set("""bias-null bias-empty bias-range bias-leading bias-max bias-long candidates-default
    candidates-nulls candidates-default-over-20 candidates-null-over-20 candidates-equal-stream
    candidates-stream-all candidates-stream-null candidates-valid-20 candidates-flat candidates-empty
    candidates-tokens128 candidates-strings128 candidates-selection128""".split())
MISSED = set("""choice-ignore-duplicate choice-duplicate choice-mixed-duplicate choice-named-custom
    choice-unknown choice-type choice-custom-type choice-subset-none choice-subset-unknown choice-subset-type
    choice-subset-duplicate selection-legacy selection-legacy-none selection-different selection-names-duplicate""".split())


def read(name):
    return json.loads(gzip.decompress((HERE/name).read_bytes()))


def check_routes(data):
    originals = dict(fixtures())
    before, after = data['before'], data['after']
    assert originals.keys() == before.keys() == after.keys() and len(after) == 207
    routes = dict(chat={'chat','vision','bundle','openapi'}, preflight={'bundle','openapi'},
                  completion={'completion','bundle','openapi'})
    checks = accepted = wrong = 0
    for name, item in originals.items():
        kind, label = name.split('-',1)
        row, old = after[name], before[name]
        assert old['sha'] == row['sha'] == sha256(item['raw'].encode()).hexdigest()
        assert old['native'] == row['native']
        ok = label in (COMPLETION if kind == 'completion' else CHAT)
        assert row['native']['accepted'] is ok
        if not ok:
            assert row['native']['response']['error']['code']
        accepted += ok
        assert old['paths'].keys() == row['paths'].keys() == routes[kind]
        checks += len(row['paths'])
        assert all((value is None) == ok for value in row['paths'].values())
        prior = [path is None for path in old['paths'].values()]
        assert len(set(prior)) == 1 and (not ok or all(prior))
        wrong += ok != prior[0]
    assert (checks, accepted, wrong) == (621, 87, 76)
    for key in ('receipt-before', 'receipt-after'):
        assert set(data[key]) == {name for name in originals if name.startswith('chat-')}
        assert len(data[key]) == 82
        for name, values in data[key].items():
            label = name.removeprefix('chat-')
            ok = label in CHAT or (key == 'receipt-before' and label in MISSED)
            assert values == dict(bundle=ok, openapi=ok, preflight=False)


def exchanges(data):
    prior = data['after']
    versions = deepcopy(data['sdk-verified'])
    rows = requests(prior)
    check_sdk(versions, rows)
    assert len(rows) == 14
    native = data['sdk-native']
    extra, clients = bind(versions, prior)
    assert extra == native['inputs'] and clients == native['clients']
    assert len(extra) == 33 and extra.keys() == native['results'].keys()
    wrong = compare(versions, prior, native['results'], clients)
    nodes = {k for k in versions if k.startswith('node-')}
    assert set(wrong) == {(key, name, 'logit_bias["1"]', 'logit_bias["01"]')
                          for key in nodes for name in aliases}
    assert set(data['sdk-corrections']) == nodes
    for key, entry in versions.items():
        if key in nodes:
            assert entry == data['sdk'][key]
            fixed = data['sdk-corrections'][key]
            assert fixed['version'] == key and fixed['cases'].keys() == set(aliases)
            for name, case in fixed['cases'].items():
                assert case == dict(entry['cases'][name], param='logit_bias["01"]')
            entry['cases'].update(fixed['cases'])
        else:
            assert not data['sdk'][key] and len(entry['missing']) == 3
    assert bind(versions, prior) == (extra, clients)
    assert not compare(versions, prior, native['results'], clients)


def review_tests():
    d = read('tests.json.gz')
    probe = json.loads((HERE/'probe-build.json').read_bytes())
    server = json.loads((HERE.parent/'serve-dense-json-admission-20261217/native.json').read_bytes())
    assert probe['inputs'] == server['sources'] == 1156
    assert probe['source_manifest'] == server['source_manifest']
    assert probe['linked']['libq4t_server.a'] == server['server']
    assert probe['test_sources'] == {
        'probe.cpp': sha256((ROOT/'tools/serve_protocol/contract_probe.cpp').read_bytes()).hexdigest()}
    selection = (HERE/'selection.txt').read_bytes()
    first, retry = (d['focused'][key] for key in ('scoped','recheck'))
    assert first['result']['selection']['sha256'] == sha256(selection).hexdigest()
    assert first['result']['probe_sha256'] == probe['sha256'] == retry['result']['probe_sha256']
    assert retry['result']['prior_result']['sha256'] == first['sha256']
    assert retry['result']['prior_result']['unchanged_native_passes_reused'] == 79
    assert len(first['cases']) == 81 and [row['id'] for row in first['cases']] == selection.decode().splitlines()
    assert [row['id'] for row in first['result']['failures']] == ['stop-cache','none-stop']
    assert not first['result']['passed'] and retry['result']['passed'] and retry['result']['cases'] == 2
    current = {c['id']: c for c in cases.cases()}
    retried = {c['id']: c for c in retry['comparisons']}
    assert set(retried) == {'stop-cache', 'none-stop'}
    assert retry['cases'] == [current[key] for key in retried]
    strengthened = 0
    for prior, result in zip(first['cases'], first['comparisons'], strict=True):
        key = result['id']
        now = current[key]
        assert prior['id'] == key and prior['fixture'] == now['fixture']
        assert result['passed'] == (key not in retried)
        if key in retried:
            assert not prior['expected'] and now['expected'] and retried[key]['passed']
            assert retried[key]['native'] == result['native']
        elif prior != now:
            assert prior['shape_expected'] is None and prior == dict(now, shape_expected=None)
            assert now['shape_expected'] is False
            strengthened += 1
        assert result['native']['accepted'] == now['expected']
        assert now['shape_expected'] is None or result['shape_accepted'] == now['shape_expected']
    assert strengthened == 12
    assert d['first_sdk'].count('TypeError: Missing required arguments') == 4
    assert not d['generation'] and not d['control_retry_exit']
    assert {name for name, code in d['exits'].items() if code} == {'test_candidate_inputs.py'}
    assert 'FAILED (failures=1)' in d['logs']['test_candidate_inputs.py']
    assert 'Lists differ: []' in d['logs']['test_candidate_inputs.py']
    def suite(log, n):
        assert f'Ran {n} test' in log and log.strip().endswith('OK')
    for key, n in [('tools.ci.test_check_change',31),('test_history_association.py',22),
                   ('test_chat_audio.py',9), ('test_file_inputs.py',4),
                   ('test_stored_history.py',14), ('test_stop_combinations.py',2)]:
        suite(d['logs'][key], n)
    suite(d['control_retry'],10)
    final = d['independent']
    assert all(item['status'] == 0 for item in final.values())
    suite(final['storage']['lines'],4)
    suite(final['control']['lines'],1)
    assert final['lookup']['lines'].strip() == '82 0 []'


if __name__ == '__main__':
    observations = read('observations.json.gz')
    check_routes(observations)
    exchanges(observations)
    review_tests()
    print('PASS 207 native cases, 621 checks, 246 receipt checks, 84 SDK errors, 81 selected fixtures, 96 tests')
