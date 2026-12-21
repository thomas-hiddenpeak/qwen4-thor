"""Rebuild both historical indexes and compare current SDK, recovery and error views."""
from collections import Counter
import csv
import io
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_audit import response_error_index as errors
from tools.serve_audit import sdk_recovery_matrix as sdk
from tools.serve_audit import single_attempt_guide as guide
from tools.serve_audit import stored_write_matrix as recovery


def rows(data):
    return list(csv.DictReader(io.StringIO(data)))


def verify():
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    assert HERE.name == recovery.CURRENT_TABLE == recovery.recorded.TABLE
    previous = HERE.parent/recovery.beta_delete.TABLE
    details = recovery.with_recorded_terminals()
    index = sdk.build(table=HERE.name)
    stats = errors.current(table=HERE.name)
    for name, value in [('matrix', details), ('sdk', index), ('errors', stats)]:
        assert value.encode() == (HERE/(name+'.csv')).read_bytes()
    assert details.encode().startswith((previous/'matrix.csv').read_bytes())
    assert sdk.build(table=previous.name).encode() == (previous/'sdk.csv').read_bytes()
    assert errors.current().encode() == (HERE.parent/errors.streams.TABLE/'errors.csv').read_bytes()
    assert len(rows(details)) == 7730
    new = rows(details)[7600:]
    assert len(set(tuple(row.values()) for row in new)) == 130
    assert Counter(r['outcome'] for r in new) == {
        '200/failed': 60, '200/incomplete': 60, '404/object_not_found': 10}
    proof = recovery.recorded.load(HERE.parent)
    for samples in proof.values():
        for entries in samples.values():
            for family in ('standard/', 'beta/'):
                for step in entries[family+'failed']:
                    assert step['result']['error'] == ['server_error', 'explicit_cancel', 'request cancelled']
                    assert step['result']['tokens'] == [100, 5, 105]
                for step in entries[family+'incomplete']:
                    assert step['result']['limit'] == 'max_output_tokens'
                    assert step['result']['tokens'] == [56, 1, 57]
    summary = sdk.summary(index)
    assert (summary['sdk_rows'], summary['beta_observations'], summary['single_attempt_only']) == (1434, 1964, 114)
    assert len(rows(stats)) == 84 and sum(int(r['recovery_observations']) for r in rows(stats)) == 3850
    advice = (HERE.parent/guide.COMPUTE_SELECTORS/'guide.csv').read_text()
    assert list(csv.DictReader(io.StringIO(advice))) == [
        {k: str(v) for k, v in row.items()} for row in guide.current()]
    assert 'Ran 106 tests' in (HERE/'tests.txt').read_text()
    print('130 read observations, 7730 recovery records, 1964 beta, 84 error rows, unchanged single-send advice')


if __name__ == '__main__':
    verify()
