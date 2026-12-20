"""Check terminal decisions, control paths, SDK coverage and rollback evidence."""
import gzip
from itertools import product
import json
from pathlib import Path

root = Path(__file__).parent


def load(name):
    return json.loads((root/(name+'.json')).read_bytes())


def decisions(kind):
    return ['lookup_refused' if kind == 'refusal' else 'lookup_no_call'] * 2


statuses = ('refusal', 'cancelled', 'failed', 'incomplete')
entries = dict(create=['call-create'], lookup=['call-create', 'call-lookup'],
               poll=['call-create', 'call-get'], manual=[])
before, after = load('before'), load('after')
assert len(before) == len(after) == 16
assert {(r['entry'], r['terminal']) for r in after} == set(product(entries, statuses))
for old, new in zip(before, after):
    entry, kind = new['entry'], new['terminal']
    assert (old['entry'], old['terminal']) == (entry, kind)
    assert old['outcomes'] == ['lookup_invalid', 'tool dispatched'] and old['reads'] == 1
    assert 'claim' in old['files'] and (entry == 'manual' or 'final' in old['files'])
    assert new['outcomes'] == decisions(kind) and new['reads'] == 0
    assert new['requests'] == entries[entry]
    assert set(new['files']) == {'call-end', 'intent', 'result'} | ({'call-id'} if entry == 'poll' else set())

roll = load('rollback')
assert roll['base'] == '5c6f9c49b9de9a0655780d3abdd9c9386bd1faff25b786cb2b9c129e869f50ba'
for key in ('manual', 'automatic'):
    assert roll[key] == [['deny', 'lookup_refused', [] if key == 'manual' else ['call-create'], 0],
                         ['old-check', 'lookup_unresolved', [], 0], ['check', 'lookup_refused', [], 0]]
assert roll['pending'] == [['old-pending', 'pending', ['call-create'], 0],
                           ['resume', 'proof', ['call-get', 'answer-create'], 1],
                           ['old-proof', 'proof', [], 0]]

prior, current = load('projections-before'), load('projections-after')
mutations = ('omitted', 'null', 'object', 'number', 'text', 'invalid', 'missing', 'typeless',
             'unknown', 'bad_message', 'bad_reasoning', 'incomplete', 'failed')
assert len(prior) == len(current) == 26
assert {(r['manual'], r['mutation']) for r in current} == set(product((True, False), mutations))
for old, new in zip(prior, current):
    assert (old['manual'], old['mutation']) == (new['manual'], new['mutation'])
    assert old['results'] == ['lookup_no_call'] * 2 and old['reads'] == 0
    assert old['initial'] == ['call-end', 'intent', 'result']
    assert new['initial'] == ['intent'] and new['reads'] == 1
    assert new['results'] == ['lookup_invalid', 'ok']

logs = json.loads(gzip.decompress((root/'contracts.json.gz').read_bytes()))
assert logs['initial.log'].count('NameError:') == 2 and 'FAILED (errors=2)' in logs['initial.log']
assert 'Ran 102 tests in' in logs['py.log'] and logs['py.log'].endswith('OK\n')
assert 'test_torn_first_turn_decision_and_missing_halves' in logs['py.log']
assert 'pass 25\n' in logs['js.log'] and 'fail 0\n' in logs['js.log']
flags = (False, True)
for version in ('2.8.1', '2.33.0', '3.42.1', '3.55.1'):
    sdk = logs['python-'+version+'.json']
    assert sdk['version'] == version and len(sdk['cases']) == 32
    assert {(r['asynchronous'], r['beta'], r['terminal'], r['poll']) for r in sdk['cases']} == set(
        product(flags, flags, statuses, flags))
    for row in sdk['cases']:
        assert row['outcomes'] == decisions(row['terminal']) and row['reads'] == 0
        assert row['methods'] == (['POST', 'GET'] if row['poll'] else ['POST'])
for version in ('6.34.0', '7.47.0'):
    log = logs['node-'+version+'.tap']
    assert 'pass 6\n' in log and 'fail 0\n' in log and 'skipped 0\n' in log
    assert log.count('missing first terminal output') == 2
    assert log.count('first terminal without a call') == log.count('pending ID, typed answer') == 2
print('Verified 16 original failures and corrections, 26 invalid projections, 128 Python SDK cases, two Node versions and three handoffs')
