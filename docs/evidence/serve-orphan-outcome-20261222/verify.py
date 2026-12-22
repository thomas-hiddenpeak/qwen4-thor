"""Check recorded fixture results without launching any child processes."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
prior = json.loads((HERE/'prior.json').read_bytes())
assert set(prior) == {'92db0d1386ff8565aa48441471013620a18abb22', '2986c47960a566123eafa58e22d86f4fff97d457'}
for rows in prior.values():
    assert rows == [dict(state='STOPPED', error=None, attempts=2, restarts=1,
                         cleanup_confirmed=True)] * 4

observed = json.loads((HERE/'outcomes.json').read_bytes())
expected = {
    'visible': (2, True, False, True, 'descendant visible at replacement'),
    'identity': (1, None, False, True, 'replacement identity unavailable'),
    'stop': (2, False, False, True, 'stop request write failed'),
    'confirmation': (2, False, True, False, 'cleanup confirmation unavailable'),
}
assert set(observed) == {'none', *expected}
assert observed['none'] == dict(outcome='pass', groups_drained=2)
for case, (parents, visible, stop, cleanup, error) in expected.items():
    row = observed[case]
    assert row['outcome'] == 'assertion' and row['groups_drained'] == 2
    detail = row['details']
    assert (detail['rc'], detail['attempts'], detail['restarts']) == (1, 2, 1)
    assert detail['state'] == 'FAILED' and detail['descendant_recorded'] is True
    assert detail['parents_seen'] == parents and detail['memory'] is None
    assert detail['visible_at_restart'] is visible and detail['stop_written'] is stop
    assert detail['cleanup'] is cleanup and detail['error'].endswith(error)
    assert len(detail['error']) <= 160 and '/' not in detail['error']
print('8 prior observations, 1 clean exit, 4 distinct failures with the same return pair')
