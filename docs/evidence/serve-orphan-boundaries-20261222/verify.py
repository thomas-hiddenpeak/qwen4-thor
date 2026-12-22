"""Check the two deadline failures and both controls without creating processes."""
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent


def labels(events):
    names, times = zip(*events)
    assert all(type(t) in (float, int) and math.isfinite(t) and t >= 0 for t in times)
    assert times == tuple(sorted(times))
    return list(names)


def check(record, phase):
    assert record['phase'] == phase
    if phase == 'identity-1':
        assert record['groups_drained'] == 1 and record['old_descendant_absent_at_second_identity'] is None
        assert labels(record['events']) == ['identity-1-unavailable', 'begin-clean-1', 'end-clean-1', 'finished']
        detail = record['assertion']
        assert labels(detail['timeline_ms']) == ['clean-1', 'drained-1']
        assert detail == dict(state='FAILED', attempts=1, restarts=0, cleanup=True, error='identity-1 unavailable',
                              memory=None, parents_seen=0, descendant_recorded=False, visible_at_restart=None,
                              stop_written=False, rc=1, timeline_ms=detail['timeline_ms'])
        return
    assert record['groups_drained'] == 2
    assert record['old_descendant_absent_at_second_identity'] is True
    actual = record['events']
    events = ['identity-1', 'begin-clean-1', 'end-clean-1']
    hold = ['hold', 'resume']
    if phase == 'identity-2':
        events.append('identity-2-unavailable')
    else:
        events.extend(['identity-2', 'registered'])
        events.extend(hold if phase == 'registration' else ['stop-written'])
    if phase == 'stop':
        events.extend(hold)
    events.extend(['begin-clean-2', 'second-scan'])
    if phase == 'cleanup':
        events.extend([*hold, 'failed-clean-2', 'begin-clean-2'])
    events.extend(['end-clean-2', 'finished'])
    assert labels(actual) == events
    if phase in ('registration', 'stop', 'cleanup'):
        times = dict(actual)
        assert times['resume'] - times['hold'] >= (700 if phase == 'cleanup' else 100)
    detail = record['assertion']
    if phase in ('control', 'stop'):
        assert detail is None
        return

    assert detail['state'] == 'FAILED' and detail['cleanup'] is True
    assert (detail['rc'], detail['attempts'], detail['restarts']) == (1, 2, 1)
    assert detail['descendant_recorded'] is True and detail['memory'] is None
    trace = ['observed-1', 'kill-requested', 'clean-1', 'drained-1']
    if phase in ('registration', 'identity-2'):
        assert detail['error'] == ('startup deadline exceeded' if phase == 'registration' else 'identity-2 unavailable')
        assert detail['parents_seen'] == 1 and detail['visible_at_restart'] is None
        assert detail['stop_written'] is False
    else:
        assert detail['error'] == 'managed process groups did not stop: backend'
        assert detail['parents_seen'] == 2 and detail['visible_at_restart'] is False
        assert detail['stop_written'] is True
        trace.extend(['observed-2', 'stop-written', 'clean-2', 'failed-2'])
    assert labels(detail['timeline_ms']) == trace + ['clean-2', 'drained-2']


rows = (HERE / 'timing.jsonl').read_text().splitlines()
for line, phase in zip(rows, ('control', 'registration', 'stop', 'cleanup', 'identity-1', 'identity-2'), strict=True):
    check(json.loads(line), phase)
print('2 controls, 2 deadline and 2 identity failures, 11 drained groups. Original CI cause unknown.')
