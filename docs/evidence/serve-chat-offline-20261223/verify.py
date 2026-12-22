"""Check offline Chat decisions and exact restoration paths. No SDKs or files outside this record."""
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PY = ('2.8.1', '2.33.0', '3.42.1', '3.55.1')
NODES = ('6.34.0', '7.47.0')
STATES = ('final', 'identity', 'damaged', 'tip', 'unfinished', 'tool', 'initial')


def result_for(fixed, actor, state, option, form):
    if not fixed and option == 'omit' and actor != 'node':
        return 'required', False
    if state == 'final':
        return 792, False
    if state == 'tool' or (state == 'tip' and fixed):
        return 'lookup_unresolved', False
    if state in ('damaged', 'identity'):
        return 'lookup_invalid', False
    if fixed:
        return 'lookup_no_proof', False
    if state == 'tip':
        return 792, True
    if state == 'initial' and actor == 'sync' and form == 'json':
        return 'configuration', False
    return 'lookup_invalid', state in ('legacy', 'unfinished')


def verify(name):
    fixed = name == 'after'
    runs = json.loads(gzip.decompress((HERE / (name + '.json.gz')).read_bytes()))
    assert runs.keys() == {'python-' + py for py in PY}
    count = changes = recoveries = 0
    for i, py in enumerate(PY):
        actors = {'async': py}
        if i == 0:
            actors['sync'] = 'stdlib'
        if i < 2:
            actors['node'] = NODES[i]
        group = runs['python-' + py]
        assert len(group) == len(actors) * 3
        for actor, version in actors.items():
            for form in ('plain', 'json', 'legacy'):
                row = group[actor + '/' + form]
                legacy = form == 'legacy'
                assert row['requests'] == ['tool-lookup' if legacy else 'tool-first',
                                           'answer-first', 'answer-lookup']
                assert row['reads'] == 1 and type(row['reads']) is int
                assert row['recovered'] == dict(result=792, sent=[], version=version)
                recoveries += 1
                states = ('legacy',) if legacy else STATES
                assert len(row['cases']) == 2 * len(states)
                for state in states:
                    for option in ('null', 'omit'):
                        item = row['cases'][state + '/' + option]
                        decision, changed = result_for(fixed, actor, state, option, form)
                        want = dict(result=decision, changed=changed, sent=[], version=version)
                        assert json.dumps(item, sort_keys=True) == json.dumps(want, sort_keys=True)
                        count += 1
                        changes += changed
    assert (count, changes, recoveries) == (210, 0 if fixed else 45, 21)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions')
    for phase in ('before', 'after'):
        verify(phase)
    print('210 pairs, offline writes 45 to 0, 21 explicit original-key recoveries')
