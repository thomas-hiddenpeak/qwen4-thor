"""Rebuild the three joined tables and check the documented recovery queries."""
from collections import Counter
import csv
import io
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[2]))
from tools.serve_audit import response_error_index as errors
from tools.serve_audit import response_recovery_rows as streams
from tools.serve_audit import sdk_recovery_matrix as sdk
from tools.serve_audit import stored_write_matrix as recovery


def rows(text):
    return list(csv.DictReader(io.StringIO(text)))


def verify():
    detail = recovery.with_response_streams()
    catalogue = sdk.build(table=streams.TABLE)
    index = errors.current()
    for name, data in (('matrix', detail), ('sdk', catalogue), ('errors', index)):
        assert data.encode() == (here / (name + '.csv')).read_bytes(), name
    assert detail.encode().startswith((errors.HISTORY / 'matrix.csv').read_bytes())
    original = rows((errors.HISTORY / 'sdk.csv').read_text())
    assert sdk.build().encode() == (errors.HISTORY / 'sdk.csv').read_bytes()
    assert len(original) == len(rows(catalogue)) == 1434
    changed = [(new['method'], new['target'], new['sdk'])
               for old, new in zip(original, rows(catalogue), strict=True) if old != new]
    assert len(changed) == 24 and set(changed) == {
        (method, target + suffix, tag) for tag in errors.SDK for suffix in ('', '?beta=true')
        for method, target in (('GET', streams.DETAIL), ('POST', streams.ROUTE))}
    report = sdk.summary(catalogue)
    assert [report[key] for key in ('observations', 'beta_observations', 'with_observations',
                                    'single_attempt_only')] == [7264, 1882, 846, 120]
    assert len(rows(index)) == 84 and sum(int(r['recovery_observations']) for r in rows(index)) == 3708
    assert Counter(r['outcome'] for r in rows(detail)[4884:]) == {
        '200/stream_error': 480, '200/stream_protocol': 1220, '200/disconnected': 60,
        '200/failed': 60, '200/incomplete': 20, '200/completed': 60, '200/verified': 480}
    for suffix in ('', '?beta=true'):
        for method, target, count, operation in (('GET', streams.DETAIL, 15, 'project_get'),
                                                ('POST', streams.ROUTE, 9, 'project_lookup')):
            for tag in errors.SDK:
                query = dict(method=method, path=target + suffix, sdk=tag)
                info, = rows(sdk.select(index, **query))
                affected = rows(recovery.select(detail, **query, operation=operation + '_async'))
                assert len(affected) == count
                assert all(r['evidence'] == streams.PROJECT and r['outcome'] == '200/verified'
                           for r in affected)
                counts = sum(int(x.partition('=')[2]) for x in info['verified_reopen_after'].split())
                assert counts == count * (2 if tag.startswith('python') else 1)
    print('7,264 recovery observations, 1,882 beta, 24 changed SDK rows, 84 error rows, 480 verified reopens')


if __name__ == '__main__':
    verify()
