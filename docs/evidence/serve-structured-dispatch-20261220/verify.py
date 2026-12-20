"""Check every SDK observation, safe cursor, and the selected client files."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import runpy

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CASES = runpy.run_path(str(HERE/'cases.py'))
PHASE = HERE.parent/'serve-structured-phase-20261219'


def main():
    assert __debug__
    old = json.loads((HERE.parent/'serve-compact-replay-20261220/readback.json').read_bytes())
    new = json.loads((HERE/'readback.json').read_bytes())
    assert old['final_archive_sha256'] == new['previous_archive_sha256']
    assert new['files'].keys() == old['files'].keys() and len(old['files']) == 8
    changed = sorted(k for k, pin in old['files'].items() if new['files'][k] != pin)
    assert changed == new['changed'] == ['tools/serve_responses/stream_client.'+ext for ext in ('mjs','py')]
    for key, pin in new['files'].items():
        assert sha256((ROOT/key).read_bytes()).hexdigest() == pin, key
    actual = json.loads(gzip.decompress((HERE/'observations.json.gz').read_bytes()))
    assert actual['phases'] == json.loads(gzip.decompress((PHASE/'observation.json.gz').read_bytes()))['new']
    assert sum(len(m) for tag in actual['phases'].values() for m in tag.values()) == 1270
    tests = json.loads((HERE/'unit.json').read_bytes())
    assert 'Ran 282 tests' in tests['python'] and tests['python'].endswith('OK\n')
    assert '# pass 276\n# fail 0' in tests['node']
    assert 'No output supplied on this projection' in tests['review_projection']
    assert 'FAILED (errors=3)' in tests['first_python'] and '# fail 1' in tests['first_node']
    cases = CASES['cases']()
    assert len(cases) == 640 and sum(c['beta'] for c in cases.values()) == 320
    assert sum(c['mode'].startswith('key-') for c in cases.values()) == 208
    changes, resumed = Counter(), 0
    for version, field in [('old','before'),('new','expected')]:
        assert set(actual[version]) == set(CASES['BASE']['TAGS'])
        totals = Counter()
        for tag, runs in actual[version].items():
            assert set(runs) == ({'node'} if tag.startswith('node-') else {'sync','asynchronous'})
            for mode, results in runs.items():
                assert results.keys() == cases.keys()
                for key, case in cases.items():
                    kind = case['mode']
                    state = case[field]
                    if version == 'old' and tag.startswith('node-') and key.startswith('sibling/null/'):
                        if (kind == 'lookup' or (kind in ('get','key-json') and
                                                (tag == 'node-6.34.0' or not case['beta']))):
                            state = 'sdk-error'
                    calls = [True, False] if kind == 'lookup' else [kind not in ('get', 'key-json')]
                    done = kind in ('stream', 'numeric') and state != 'rejected'
                    position = case['after'] if kind in ('get','numeric','key-json','key-stream') else 1
                    if version == 'old' and kind == 'lookup' and key.startswith('review/seal-'):
                        # The old reader acknowledged the entire compaction
                        # prefix before seeing the four function events.
                        position = case['last'] - 5
                    if version == 'old' and kind == 'lookup' and key.startswith('review/empty-approval/'):
                        position = 3  # Both approval events were already acknowledged.
                    # Reject a conflicting event before a GET if the stream
                    # itself proves the conflict. Do not advance the prefix.
                    if version == 'new' and kind == 'lookup' and key.startswith((
                            'review/progress/', 'review/owner/', 'review/seal-empty/', 'review/seal-id/',
                            'review/seal-duplicate/', 'review/seal-orphan/', 'sibling/seal/',
                            'sibling/changed/', 'sibling/lost/')):
                        calls = [True]
                    if version == 'new' and kind in ('stream','lookup') and key.startswith('review/progress/'):
                        position = 0
                    expected = [calls, state, done, case['last'] if done else position]
                    if version == 'new':
                        prior = actual['old'][tag][mode][key][1]
                        if state != prior:
                            changes[(prior, state)] += 1
                        if 'repair' in case:
                            assert state == 'rejected' and position == 1
                            expected.append([[True], True, 6])
                            resumed += 1
                    assert results[key] == expected, (version, tag, mode, key, results[key], expected)
                    totals[state] += 1
        assert totals == (Counter(both=1440, plain=160, tool=4350, answer=120, rejected=320, **{'sdk-error':10})
                          if version=='old' else Counter(both=240, plain=160, tool=1800, rejected=4200))
    assert changes == {('both','rejected'):1200, ('tool','rejected'):2550, ('answer','rejected'):120, ('sdk-error','rejected'):10}
    assert resumed == 80
    print('Dispatch: 6400 paired SDK cases, 3870 unsafe yields and 10 SDK errors fixed, 80 resumes, 1270 regressions.')


if __name__ == '__main__':
    main()
