"""Verify the captured SDK and storage exchange offline, without any installed SDK."""
from copy import deepcopy
import gzip
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from tools.evalscope.nvml_process_query import verify_lease_samples
from tools.serve_audit.creation_recovery_matrix import bound_record, sdk_index

ROOT = '/receipt/v1/uploads'
QUERY = 'q4t_replay_only=true'
SPEC = dict(filename='cancel.txt', purpose='user_data', mime_type='text/plain', bytes=3)
VERSIONS = sdk_index(HERE.parent)
BUILD = bound_record(HERE.parent, 'serve-file-recovery-20261217', 'build.json.gz')


def read(file):
    body = (HERE / file).read_bytes()
    return json.loads(gzip.decompress(body) if file.endswith('.gz') else body)


def call(event, path, key, status=200, lookup=False):
    expected = dict(path=path, method='POST', key=key, query=QUERY if lookup else '',
                    body=SPEC if path == ROOT else None, status=status, retry='0')
    if path.endswith('/cancel'):
        assert event == dict(expected, dropped=True)
        return
    assert event == dict(expected, result=event['result'])
    return event['result']


def error(body, code):
    assert set(body) == {'error'} and set(body['error']) == {'message', 'type', 'param', 'code'}
    assert body['error']['type'] == 'conflict_error' and body['error']['code'] == code
    assert body['error']['param'] is None


def verify(data):
    lease = read('lease.json')
    verify_lease_samples(lease, data['queries'])
    assert all(r['pids'] == [] for r in data['queries']) and lease['lease_inherited_by_child']
    events = data['events']
    assert events[0]['event'] == 'lease_acquired' and events[-1]['event'] == 'lease_released'
    assert events[-1]['status'] == 'COMPLETED'
    assert 0 < events[-1]['monotonic'] - events[0]['monotonic'] < 180
    watched = [e for e in events if e['event'] in ('preflight', 'monitor')]
    assert {e['event'] for e in watched} == {'preflight', 'monitor'}
    assert all(not e['conflicts'] and not e['unreadable_processes'] for e in watched)
    result = data['result']
    assert result['backend'] == BUILD['links']['host']['binary']
    assert result['ingress'] == BUILD['ingress']['binary']
    assert result['model_starts'] == 0 and result['protected'] == 13 and result['unchanged'] is True
    assert result['spec'] == SPEC
    first, reopened = result['first'], result['reopened']
    assert len({s[f] for s in (first, reopened) for f in ('pid', 'entry')}) == 4
    for stage, count in ((first, 58), (reopened, 38)):
        assert stage['peer_closed'] is True and stage['ports_free'] is True
        assert stage['backend_exit'] == stage['entry_exit'] == 0
        assert stage['files'] == dict(object='list', data=[], has_more=False, first_id='', last_id='')
        assert stage['admissions'] == count and sorted(stage['clients']) == VERSIONS
    seen = set()
    for tag in VERSIONS:
        start = first['clients'][tag]
        after = reopened['clients'][tag]
        assert start['tag'] == after['tag'] == tag
        uid = start['id']
        assert re.fullmatch(r'upload_[0-9a-f]{32}', uid) and uid == after['id']
        assert after['lanes'] == ['data']*5
        assert start['lanes'] == after['lanes'] + ['control']*2 + ['data']*2
        create, part, cancel, lookup = start['events']
        current, retired = after['events']
        path = ROOT + '/' + uid
        original = call(create, ROOT, tag+'-create')
        timestamp = original['created_at']
        assert type(timestamp) is int and timestamp > 0
        assert original == dict(id=uid, object='upload', status='pending', bytes=3,
                                filename='cancel.txt', purpose='user_data',
                                created_at=timestamp, expires_at=timestamp+3600)
        info = call(part, path+'/parts', tag+'-part')
        assert info['object'] == 'upload.part' and info['upload_id'] == uid
        assert re.fullmatch(r'part_[0-9a-f]{32}', info['id'])
        assert not seen.intersection([uid, info['id']])
        seen.update([uid, info['id']])
        call(cancel, path+'/cancel', None)
        for event in (lookup, current):
            assert call(event, ROOT, tag+'-create', lookup=True) == dict(original, status='cancelled')
        error(call(retired, path+'/parts', tag+'-part', 409, True), 'upload_not_pending')
    foreign, missing = reopened['denied']
    assert foreign['foreign'] is True and foreign['key'] == 'python-3.55.1-create'
    assert missing['foreign'] is False and missing['key'] == 'absent'
    assert foreign['reply'] == missing['reply']
    assert foreign['status'] == missing['status'] == 409
    error(foreign['reply'], 'stored_write_outcome_unknown')


def negatives(original):
    start = ('result', 'first', 'clients', 'python-3.55.1', 'events')
    after = ('result', 'reopened', 'clients', 'node-6.34.0', 'events')
    changes = [
        (start+(2, 'retry'), '1'), (start+(2, 'dropped'), False),
        (start+(1, 'result', 'upload_id'), 'other'), (start+(3, 'query'), ''),
        (start+(3, 'body', 'bytes'), 4), (start+(3, 'key'), 'different'),
        (after+(0, 'result', 'id'), 'other'), (after+(0, 'result', 'status'), 'pending'),
        (after+(1, 'status'), 200), (('result', 'reopened', 'files', 'data'), [{'id': 'bad'}]),
        (('result', 'reopened', 'denied', 0, 'foreign'), False),
        (('result', 'first', 'admissions'), 60), (('result', 'unchanged'), False),
        (('queries', 0, 'pids'), [1]),
    ]
    for route, value in changes:
        altered = deepcopy(original)
        cursor = altered
        for field in route[:-1]:
            cursor = cursor[field]
        cursor[route[-1]] = value
        try:
            verify(altered)
        except (AssertionError, ValueError):
            continue
        raise AssertionError(route)
    return len(changes)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Assertions required')
    failed = read('first.json.gz')
    assert failed['lease']['status'] == 'COMMAND_FAILED'
    assert 'AssertionError' in failed['fault'] and len(failed['trace']['events']) == 4
    data = read('observation.json.gz')
    verify(data)
    print('Upload cancellation: 6 SDKs, 36 SDK requests, 2 stores,', negatives(data), 'negative cases')
