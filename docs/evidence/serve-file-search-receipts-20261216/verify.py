"""Check both SDK captures and replay the pinned native inputs without a server."""
import gzip
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(HERE)]
from cases import cases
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
        assert terminal['id'] == rid and terminal['status'] == 'completed'
        decision = 'accepted'
    except reader.ResponseStreamProtocolError as exc:
        assert exc.response_id == rid
        decision = str(exc)
    return [decision, cursor.sequence_number, cursor.terminal, calls]


pack = json.loads((HERE / 'readback.json').read_bytes())
old = json.loads((HERE.parent / 'serve-http-framing-20261216/readback.json').read_bytes())
assert pack['previous_archive_sha256'] == old['final_archive_sha256']
assert pack['final_archive_sha256'] == '3120c7abba4dcea03490f0f230be049a29fa07fb60b5e8b7d64c8e4d5bf2449f'
assert len(FILES) == 8 and pack['files'] == {
    path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in FILES}
assert [path for path in FILES if pack['files'][path] != old['files'][path]] == pack['changed'] == [
    'tools/serve_responses/stream_client.mjs', 'tools/serve_responses/stream_client.py']
observations = json.loads(gzip.decompress((HERE / 'observations.json.gz').read_bytes()))
assert observations['base'] == '28eaf2ea000e8db721ca4a213d52e4da03e26656'
logs = observations['logs']
assert 'FAILED (failures=20)' in logs['before.py'] and '# fail 3\n' in logs['before.mjs']
assert 'Ran 176 tests' in logs['check-02.py'] and logs['check-02.py'].strip().endswith('OK')
assert '# pass 167\n# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n' in logs['check-02.mjs']
rows = cases()
assert len(rows) == 50 and sum(r['valid'] for r in rows.values()) == 12
encoded = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
assert hashlib.sha256(encoded).hexdigest() == observations['matrix']
current = {name: replay(row) for name, row in rows.items()}
runs = observations['runs']
assert set(runs) == {'old', 'new'}
for mode, sdks in runs.items():
    assert set(sdks) == {'python-2.8.1', 'python-2.33.0', 'python-3.42.1', 'python-3.55.1',
                         'node-6.34.0', 'node-7.47.0'}
    for sdk, results in sdks.items():
        assert rows.keys() == results.keys()
        if mode == 'new':
            assert current == results, sdk
        for key, row in rows.items():
            decision, sequence, terminal, calls = results[key]
            accepted = row['valid'] if mode == 'new' else key != 'unannounced'
            assert decision and (decision == 'accepted') == accepted, (sdk, key)
            assert calls == (['POST'] if row['get'] is None else ['GET']) * (1 + row['fallback'])
            if row['events'] is None:
                assert sequence is None and terminal is False
            elif row['fallback'] or not accepted:
                assert sequence == 1 and terminal is False
            else:
                assert sequence == row['events'][-1]['sequence_number'] and terminal is True
        methods = [method for *_, calls in results.values() for method in calls]
        assert methods.count('POST') == 30 and methods.count('GET') == 27
print('File search: 343 tests, six SDK pairs, 72 valid reads, 228 rejected, 222 new rejections')
