"""Check both SDK captures and replay the pinned native inputs without a server."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(HERE)]
from variants import matrix
from tools.ci.client_handoff import FILES
from tools.serve_responses import stream_client as reader


def replay(row):
    rid = row['response']['id']
    cursor = reader.ResponseStreamCursor(rid, 1 if row['resume'] else None)
    args = dict(request=row['request'], response_id=rid, retrieval_include=row['get'])
    calls = ['GET' if row['get'] is not None else 'POST']

    def lookup(key):
        assert key == rid
        calls.append('GET')
        return row['response']

    try:
        if row['events'] is None:
            terminal = reader.read_response_resource(row['response'], **args)
        else:
            terminal = reader.read_response_terminal(
                row['events'], cursor=cursor, retrieve_stored=lookup if row['fallback'] else None, **args)
        assert terminal['id'] == rid and terminal['status'] == row['response']['status']
        decision = 'accepted'
    except reader.ResponseStreamProtocolError as exc:
        assert exc.response_id == rid
        decision = str(exc)
    return [decision, cursor.sequence_number, cursor.terminal, calls]


# The four SDKs for Python and both Node SDKs must make the same decision,
# commit the same cursor and issue the same reads on both distribution paths.
def read_log(name):
    return json.loads(gzip.decompress((HERE / name).read_bytes()))


def verify():
    pack = json.loads((HERE / 'readback.json').read_bytes())
    old = json.loads((HERE.parent / 'serve-compact-agent-readers-20261221/readback.json').read_bytes())
    assert pack['previous_archive_sha256'] == old['final_archive_sha256']
    assert pack['final_archive_sha256'] == 'ebe6f191b535346dd7421e98d4e5db85a1d4754b2f779dd0c5268bfbfca9e243'
    assert len(FILES) == 8 and pack['files'] == {
        path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in FILES}
    assert [p for p in FILES if pack['files'][p] != old['files'][p]] == pack['changed'] == [
        'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
    rows = matrix()
    assert len(rows) == 415 and sum(r['valid'] for r in rows.values()) == 68
    encoded = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    current = {name: replay(row) for name, row in rows.items()}
    for mode in ('old', 'review', 'new'):
        traces = read_log(mode + '.json.gz')
        if mode != 'review':
            assert traces == read_log(mode + '-source.json.gz')
        assert traces['matrix'] == hashlib.sha256(encoded).hexdigest()
        runs = traces['runs']
        assert set(runs) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                             'node-6.34.0', 'node-7.47.0'}
        for sdk, results in runs.items():
            assert rows.keys() == results.keys()
            if mode == 'new':
                assert current == results, sdk
            missed = rejected = 0
            for key, row in rows.items():
                decision, sequence, terminal, calls = results[key]
                was_missed = (mode == 'old' and '/' in key and not row['valid']
                              and not key.endswith('-null-owner')
                              and not key.endswith(('stream/answer-owner', 'resume/answer-owner')))
                false_reject = mode == 'old' and key.endswith('/deeper')
                if mode == 'review':
                    was_missed = (not row['valid'] and
                                  (key.startswith('minimal/') or key.endswith('/error')))
                    false_reject = key.endswith(('/deeper', '/deep'))
                missed += was_missed
                rejected += false_reject
                accepted = (row['valid'] and not false_reject) or was_missed
                assert decision and (decision == 'accepted') == accepted, (sdk, key, decision)
                # Reject a malformed event before making a recovery request.
                lookup = row['fallback'] and (mode == 'old' or ('/event-' not in key and not key.endswith('/over')))
                assert calls == ['GET'] * (1 + lookup), (sdk, key, calls)
                if row['events'] is None:
                    assert sequence is None and terminal is False
                elif row['fallback'] or not accepted:
                    assert sequence == 1 and terminal is False, (sdk, key, sequence)
                else:
                    assert sequence == 23 and terminal is True
            assert (missed, rejected) == {'old': (282, 4), 'review': (42, 8), 'new': (0, 0)}[mode]
    logs = read_log('tests.json.gz')
    assert 'Ran 406 tests' in logs['python'] and logs['python'].strip().endswith('OK')
    assert '# pass 395\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n' in logs['node']
    print('415 cases per SDK across six versions on both source and standalone, 801 reader tests')


if __name__ == '__main__':
    verify()
