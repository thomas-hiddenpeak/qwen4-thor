"""Reconcile the published SDK, error and single-attempt views offline."""
from collections import Counter
import csv
import io
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.serve_audit import loss_read_rows as lost
from tools.serve_audit import response_error_index as errors
from tools.serve_audit import sdk_recovery_matrix as sdk
from tools.serve_audit import single_attempt_guide as guide
from tools.serve_audit import stored_write_matrix as recovery


def rows(raw):
    return list(csv.DictReader(io.StringIO(raw)))


def verify():
    if not __debug__:
        raise SystemExit('Enable Python assertions')
    assert HERE.name == lost.TABLE
    previous = HERE.parent/recovery.recorded.TABLE
    _, plans = lost.load(HERE.parent)
    for stage in (lost.CANCEL, lost.OTHER):
        samples = runpy.run_path(str(HERE.parent/stage/'cases.py'))['fixtures']()
        assert lost.fingerprint(plans[stage]) == lost.fingerprint(lost.plan(stage, samples))
    for path in (previous, HERE):
        detail, index = sdk.snapshot(table=path.name)
        stats = errors.current(table=path.name)
        for name, value in [('matrix', detail), ('sdk', index), ('errors', stats)]:
            assert value.encode() == (path/(name+'.csv')).read_bytes()
    assert detail.encode().startswith((previous/'matrix.csv').read_bytes())
    new = rows(detail)[7730:]
    assert len(new) == len(set(tuple(row.values()) for row in new)) == 1420
    assert all(r['method'] == 'GET' and r['source'] == 'offline_variant' and
               r['http_attempts'] == '1' and r['retry_counts'] == '0' and r['evidence'] == HERE.name for r in new)
    assert Counter(r['operation'].rsplit('_', 1)[0] for r in new) == {
        'cancel_status': 860, 'delete_visibility': 150, 'search_activity': 410}
    summary = sdk.summary(index)
    assert [summary[k] for k in ('sdk_rows', 'observations', 'with_observations',
                                 'beta_observations', 'single_attempt_only')] == [1434, 9150, 882, 2114, 114]
    assert len(rows(stats)) == 84 and sum(int(r['recovery_observations']) for r in rows(stats)) == 4000
    advice = (HERE.parent/guide.COMPUTE_SELECTORS/'guide.csv').read_text()
    assert len(rows(advice)) == 120
    assert rows(advice) == [{k: str(v) for k, v in row.items()} for row in guide.current()]
    assert 'Ran 114 tests' in (HERE/'tests.txt').read_text() and (HERE/'tests.txt').read_text().endswith('OK\n')
    print('1420 reads after loss, 9150 records, 2114 beta, 4000 Responses, 120 unchanged write recommendations')


if __name__ == '__main__':
    verify()
