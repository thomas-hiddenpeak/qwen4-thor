"""Compare the extracted readers to previously qualified stream and cursor results."""
from collections import Counter
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from qualify import ASSISTANTS, BUNDLE, CASES, MEMBERS, READERS, ROOT, RUNS, SOURCE, read, sha


def verify():
    row = read(HERE / 'qualified.json')
    assert row['source'] == SOURCE and row['sha256'] == BUNDLE and row['bytes'] == 58421
    assert row['members'] == {k: sha(ROOT / k) for k in MEMBERS}
    assert row['rejected_modified_copy'] and row['model_loads'] == 0
    assert row['typescript'] == 'Version 5.9.3'
    actors = read(ASSISTANTS / 'after.json')
    assert row['responses']['readers'] == actors['source']['readers']
    for name, pin in row['responses']['readers'].items():
        assert row['members'][str(READERS / name)] == pin
    sdks = set(actors['sdks'])
    assert sdks == set(row['assistants']) == set(row['responses']['results'])
    assert len(sdks) == 6 and len(RUNS) == 6 and len(CASES) == 5
    calls = Counter()
    for sdk in sdks:
        data = row['assistants'][sdk]
        original = actors['sdks'][sdk]['result']
        assert data['version'] == original['version'] == sdk.split('-', 1)[1]
        assert data['cases'] == {k: original['cases'][k] for k in RUNS}
        for case in data['cases'].values():
            assert case['messages'] in (1, 'rejected')
            calls['assistants', case['messages'] == 1] += case['requests']
        answers = row['responses']['results'][sdk]
        assert len(answers) == 10
        for label, (_, reference, good, bad) in CASES.items():
            record = read(reference)
            results = record.get('current', record)['results'][sdk]
            for key, expected in ((good, True), (bad, False)):
                answer = answers[label + '/' + key]
                assert answer == results[key] and answer[0] is expected
                calls['responses', expected] += 1
    assert calls == {(group, valid): 30 for group in ('responses', 'assistants')
                     for valid in (True, False)}


if __name__ == '__main__':
    verify()
    print('Matched all 120 standalone cases, including cursors, with their qualified sources.')
