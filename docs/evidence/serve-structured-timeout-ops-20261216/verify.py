"""Replay the approved diagnostic fields without exposing the original log."""
from collections import Counter
import gzip
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from tools.serve_ops import diagnose, privacy


def read(path):
    return json.loads(path.read_bytes())


def verify():
    sample = json.loads(gzip.decompress((HERE / 'projection.json.gz').read_bytes()))
    old, new = (read(HERE / name) for name in ('before.json', 'after.json'))
    failure = read(HERE.parent / 'serve-responses-group-20261215' / 'first-attempt.json')
    key = 'capacity-01/fallback/light/model.log'
    assert set(sample) == set(new['files']) == set(old['files']) == {
        f'capacity-0{n}/{role}/{profile}/model.log' for n in [1, 2]
        for role in ['primary', 'fallback'] for profile in ['primary', 'light']}
    assert new['files'][key]['sha256'] == failure['files']['fallback/light/model.log']
    assert failure['http_status'] == 503 and failure['error'] == 'constraint_step_timeout'
    assert failure['step_limit_ms'] == 2000 and failure['worker_reaped']
    assert old['stages']['unknown'] == 66 and old['request_ends']['unknown'] == 5
    assert old['http_errors']['unknown'] == 15 and not old['end_input_wait_fields']
    assert old['findings_in'] == [] and new['findings_in'] == [key]
    sums = {k: Counter() for k in ('request_ends', 'http_errors', 'stages')}
    waits = 0
    for name, text in sample.items():
        recorded = new['files'][name]
        assert old['files'][name]['sha256'] == recorded['sha256']
        log = dict(privacy.project(text), state='available')
        assert not any(log[field] for field in ('omitted_lines', 'omitted_older_events',
                                                'unknown_fields', 'raw_log_included'))
        for line in text.splitlines():
            assert re.fullmatch(
                r'\[q4t\]\[(?:request|http)\](?: (?:event|stage|reason|outcome|error)=[a-z_]+'
                r'| status=[45][0-9]{2}| input_wait_ms=[0-9]+(?:\.[0-9]+)?)+', line)
        report = dict(probes={}, metrics=None, identity=dict(state='verified'), log=log)
        assert diagnose.findings(report) == recorded['findings']
        if name == key:
            finding, = recorded['findings']
            assert finding['code'] == 'structured_errors_in_log_tail'
            assert finding['severity'] == 'information'
            assert not finding['automatic_retry'] and not finding['automatic_restart']
            assert finding['evidence'] == dict(request_ends={'constraint_step_timeout': 1},
                                               http_errors={'constraint_step_timeout': 1},
                                               current_process_proven=False)
        else:
            assert recorded['findings'] == []
        rows = log['events']
        ends = [r for r in rows if r.get('event') == 'end']
        assert len(ends) == recorded['end_input_wait_fields']
        assert all('input_wait_ms' in r for r in ends)
        waits += len(ends)
        for group, counts in (
                ('request_ends', Counter(r['reason'] for r in ends)),
                ('http_errors', Counter(r['error'] for r in rows if r['kind'] == 'http')),
                ('stages', Counter(r['stage'] for r in rows if 'stage' in r))):
            assert dict(counts) == recorded[group]
            sums[group].update(counts)
    assert all(dict(value) == new[group] for group, value in sums.items())
    assert waits == new['end_input_wait_fields'] == 23
    assert new['request_ends'] == dict(completed=18, input_prepared=4, constraint_step_timeout=1)
    assert new['http_errors'] == dict(capacity_exhausted=6, object_not_found=11,
                                      operations_capacity_exhausted=3, constraint_step_timeout=1)
    assert new['stages']['structured_admission'] == 15 and new['stages']['storage'] == 51
    assert 'unknown' not in new['stages']
    print('Eight private log projections verified. One failed dispatch, two separate signals.')


if __name__ == '__main__':
    verify()
